"""远程附件的目标地址策略与固定 IP 的流式下载。"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
from collections.abc import AsyncIterator, Iterable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import aiohttp
import httpx
from yarl import URL

from Undefined.skills.http_config import build_httpx_client_kwargs


# 与 HTTPX 默认值一致；手动处理跳转，逐跳执行目标策略。
_MAX_REDIRECTS = 20
_STREAM_CHUNK_SIZE = 64 * 1024
_Origin = tuple[str, str, int | None]


class UnsafeAttachmentURL(ValueError):
    """远程附件指向不被允许的地址。"""


def _parse_url(value: str) -> httpx.URL:
    try:
        if any(ord(char) < 33 or ord(char) == 127 for char in value):
            raise ValueError("URL 含空白或控制字符")
        url = httpx.URL(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or "%" in url.host
            or "\\" in value
        ):
            raise ValueError("需要不含凭据的 HTTP(S) URL")
    except (httpx.InvalidURL, ValueError) as exc:
        raise UnsafeAttachmentURL("远程附件 URL 格式不受支持") from exc
    return url


def _origin(url: httpx.URL) -> _Origin:
    return url.scheme, url.raw_host.decode("ascii").rstrip("."), url.port


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.is_site_local:
            return False
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


async def resolve_host_addresses(host: str, port: int) -> tuple[str, ...]:
    """异步解析全部 A/AAAA 结果；连接时使用返回的 IP，避免再次解析域名。"""
    results = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    return tuple(dict.fromkeys(str(result[4][0]) for result in results))


DEFAULT_FAKE_IP_PATTERNS = ("198.18.10.*",)
_DOH_TIMEOUT = 5.0
_DOH_MAX_BODY_BYTES = 32 * 1024
_DOH_CONTENT_TYPE = "application/dns-json"
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_IPv4Pattern = tuple[int | None, ...]


def _dns_name(name: str) -> str:
    canonical = name.removesuffix(".").lower()
    labels = canonical.split(".")
    if (
        len(canonical) > 253
        or len(labels) < 2
        or labels[-1].isdecimal()
        or not all(_DNS_LABEL.fullmatch(label) for label in labels)
    ):
        raise ValueError("需要完整的 DNS 域名")
    return canonical


def _parse_fake_ip_pattern(value: str) -> _IPv4Pattern:
    octets = value.split(".")
    if len(octets) != 4:
        raise ValueError("附件 Fake-IP 模式需要四段 IPv4 八位组")
    try:
        # IPv4Address 会拒绝前导零、非 ASCII 数字以及大于 255 的八位组。
        packed = ipaddress.IPv4Address(value.replace("*", "0")).packed
        if any("*" in part and part != "*" for part in octets):
            raise ValueError
    except ValueError as exc:
        raise ValueError("附件 Fake-IP 模式只支持 0–255 或整段 *") from exc
    return tuple(None if part == "*" else octet for part, octet in zip(octets, packed))


def _parse_doh_answers(body: bytearray, host: str, query_type: int) -> tuple[str, ...]:
    payload = json.loads(body)
    if (
        not isinstance(payload, dict)
        or type(payload.get("Status")) is not int
        or payload["Status"] != 0
        or payload.get("TC", False) is not False
    ):
        raise ValueError("DoH 解析失败或响应被截断")
    questions = payload.get("Question")
    if (
        not isinstance(questions, list)
        or len(questions) != 1
        or not isinstance(question := questions[0], dict)
        or not isinstance(name := question.get("name"), str)
        or _dns_name(name) != host
        or type(question.get("type")) is not int
        or question["type"] != query_type
    ):
        raise ValueError("DoH 响应与查询不匹配")

    records = payload.get("Answer", [])
    if not isinstance(records, list):
        raise ValueError("DoH Answer 格式无效")
    aliases: dict[str, str] = {}
    addresses: dict[str, list[str]] = {}
    for record in records:
        if not isinstance(record, dict) or type(record.get("type")) is not int:
            raise ValueError("DoH 记录格式无效")
        record_type = record["type"]
        if record_type not in {1, 5, 28}:
            continue
        name, data = record.get("name"), record.get("data")
        if not isinstance(name, str) or not isinstance(data, str):
            raise ValueError("DoH 记录格式无效")
        owner = _dns_name(name)
        if record_type == 5:
            target = _dns_name(data)
            if aliases.setdefault(owner, target) != target:
                raise ValueError("DoH 响应包含冲突的 CNAME")
        else:
            address = ipaddress.ip_address(data)
            if (
                record_type != query_type
                or address.version != (4 if query_type == 1 else 6)
                or "%" in data
            ):
                raise ValueError("DoH 地址类型与查询不匹配")
            addresses.setdefault(owner, []).append(str(address))

    visited: set[str] = set()
    while host in aliases:
        if host in visited or host in addresses:
            raise ValueError("DoH 响应包含无效的 CNAME 链")
        visited.add(host)
        host = aliases[host]
    if addresses.keys() - {host} or aliases.keys() - visited:
        raise ValueError("DoH 响应包含与查询无关的地址或别名")
    return tuple(addresses.get(host, ()))


@dataclass(frozen=True)
class FakeIPResolution:
    """识别本地 DNS 返回的 Fake-IP，通过明确配置的 HTTPS 解析器获取公网地址。"""

    patterns: tuple[_IPv4Pattern, ...]
    doh_url: httpx.URL | None = None
    doh_ip: str = ""

    @classmethod
    def create(
        cls,
        patterns: Iterable[str] = DEFAULT_FAKE_IP_PATTERNS,
        doh_url: str = "",
        doh_ip: str = "",
    ) -> FakeIPResolution:
        settings = cls(tuple(_parse_fake_ip_pattern(value) for value in patterns))
        if not doh_url and not doh_ip:
            return settings
        try:
            if not doh_url or not doh_ip or len(doh_url) > 8192:
                raise ValueError
            url = _parse_url(doh_url)
            if url.scheme != "https" or "?" in doh_url or "#" in doh_url:
                raise ValueError
            address = ipaddress.ip_address(doh_ip)
            if (
                "%" in doh_ip
                or not _is_public(str(address))
                or settings.matches(str(address))
                or (
                    isinstance(address, ipaddress.IPv6Address)
                    and address.ipv4_mapped is not None
                )
            ):
                raise ValueError
            try:
                url_ip = ipaddress.ip_address(url.host)
            except ValueError:
                _dns_name(url.raw_host.decode("ascii"))
            else:
                if url_ip != address:
                    raise ValueError
        except ValueError as exc:
            raise ValueError(
                "附件 DoH 需要不含查询或片段的 HTTPS URL，以及与端点对应的固定公网 IP"
            ) from exc
        return cls(settings.patterns, url, str(address))

    @classmethod
    def from_config(cls, config: Any) -> FakeIPResolution:
        return cls.create(
            getattr(
                config,
                "attachment_remote_download_fake_ip_patterns",
                DEFAULT_FAKE_IP_PATTERNS,
            ),
            getattr(config, "attachment_remote_download_doh_url", ""),
            getattr(config, "attachment_remote_download_doh_ip", ""),
        )

    def matches(self, address: str) -> bool:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address):
            mapped = ip.ipv4_mapped
            if mapped is None:
                return False
            ip = mapped
        return any(
            all(
                expected is None or value == expected
                for expected, value in zip(pattern, ip.packed)
            )
            for pattern in self.patterns
        )

    async def resolve(self, host: str) -> tuple[str, ...]:
        url = self.doh_url
        if url is None:
            raise UnsafeAttachmentURL("附件域名解析到 Fake-IP，但未配置 DoH")
        try:
            host = _dns_name(host)
            addresses: list[str] = []
            async with (
                asyncio.timeout(_DOH_TIMEOUT),
                httpx.AsyncClient(
                    trust_env=False, follow_redirects=False, timeout=_DOH_TIMEOUT
                ) as client,
            ):
                for query_type in (1, 28):
                    async with client.stream(
                        "GET",
                        url.copy_with(host=self.doh_ip),
                        params={"name": host + ".", "type": str(query_type)},
                        headers={
                            "Host": url.netloc.decode("ascii"),
                            "Accept": _DOH_CONTENT_TYPE,
                            "Accept-Encoding": "identity",
                        },
                        extensions={"sni_hostname": url.raw_host.decode("ascii")},
                    ) as response:
                        response.raise_for_status()
                        content_type = response.headers.get("content-type", "")
                        if (
                            content_type.partition(";")[0].strip().lower()
                            != _DOH_CONTENT_TYPE
                            or response.headers.get(
                                "content-encoding", "identity"
                            ).lower()
                            != "identity"
                        ):
                            raise ValueError("DoH 响应的内容类型或编码不受支持")
                        body = bytearray()
                        async for chunk in response.aiter_raw():
                            if len(body) + len(chunk) > _DOH_MAX_BODY_BYTES:
                                raise ValueError("DoH 响应超过长度上限")
                            body.extend(chunk)
                        addresses.extend(_parse_doh_answers(body, host, query_type))
            if not addresses or any(
                self.matches(address) or not _is_public(address)
                for address in addresses
            ):
                raise ValueError("DoH 响应含非公网地址、Fake-IP 或没有可用地址")
        except (httpx.HTTPError, TimeoutError, ValueError, RecursionError) as exc:
            raise UnsafeAttachmentURL("无法通过 DoH 获取附件域名的公网地址") from exc
        return tuple(dict.fromkeys(addresses))


DEFAULT_FAKE_IP_RESOLUTION = FakeIPResolution.create()


@dataclass(frozen=True)
class RemoteURLPolicy:
    """只允许公网目标；受信任内网服务按精确 origin 显式放行。"""

    allowed_origins: frozenset[_Origin] = frozenset()
    max_url_length: int = 8192
    fake_ip: FakeIPResolution = DEFAULT_FAKE_IP_RESOLUTION

    @classmethod
    def create(
        cls,
        origins: Iterable[str],
        max_url_length: int,
        *,
        fake_ip: FakeIPResolution = DEFAULT_FAKE_IP_RESOLUTION,
    ) -> RemoteURLPolicy:
        allowed: set[_Origin] = set()
        for value in origins:
            url = _parse_url(value)
            if url.path != "/" or url.query or url.fragment or "*" in url.host:
                raise ValueError(
                    "附件内网例外必须是精确的 HTTP(S) origin，不支持路径或通配符"
                )
            allowed.add(_origin(url))
        return cls(frozenset(allowed), max_url_length, fake_ip)

    def validate(self, value: str) -> httpx.URL:
        if self.max_url_length > 0 and len(value) > self.max_url_length:
            raise UnsafeAttachmentURL("远程附件 URL 超过长度上限")
        url = _parse_url(value)
        try:
            address = str(ipaddress.ip_address(url.host))
        except ValueError:
            return url
        if self.fake_ip.matches(address):
            raise UnsafeAttachmentURL("远程附件不能直接访问 Fake-IP")
        if _origin(url) not in self.allowed_origins and not _is_public(address):
            raise UnsafeAttachmentURL("远程附件不允许访问非公网地址")
        return url

    async def resolve(self, value: str) -> tuple[httpx.URL, tuple[str, ...]]:
        url = self.validate(value)
        addresses: tuple[str, ...]
        allow_private = _origin(url) in self.allowed_origins
        try:
            addresses = (str(ipaddress.ip_address(url.host)),)
        except ValueError:
            host = url.raw_host.decode("ascii")
            addresses = await resolve_host_addresses(
                host, url.port or (443 if url.scheme == "https" else 80)
            )
            if any(self.fake_ip.matches(address) for address in addresses):
                if not allow_private and any(
                    not self.fake_ip.matches(address) and not _is_public(address)
                    for address in addresses
                ):
                    raise UnsafeAttachmentURL("远程附件域名也解析到非公网地址")
                addresses = await self.fake_ip.resolve(host)
                allow_private = False
        if not addresses or any(
            self.fake_ip.matches(address)
            or (not allow_private and not _is_public(address))
            for address in addresses
        ):
            raise UnsafeAttachmentURL("远程附件域名解析到非公网地址或没有可用地址")
        return url, addresses


class _ProxyResponseStream(httpx.AsyncByteStream):
    def __init__(self, response: aiohttp.ClientResponse) -> None:
        self._response = response

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._response.content.iter_chunked(_STREAM_CHUNK_SIZE):
            yield chunk


@asynccontextmanager
async def _open_pinned_response(
    url: httpx.URL,
    addresses: tuple[str, ...],
    *,
    timeout: httpx.Timeout,
    client: httpx.AsyncClient | None,
    proxy_config: Any | None,
) -> AsyncIterator[httpx.Response]:
    kwargs = (
        build_httpx_client_kwargs(
            str(url),
            proxy_scope="attachments",
            timeout=timeout,
            follow_redirects=False,
            config=proxy_config,
        )
        if client is None
        else {}
    )
    proxy = str(kwargs.get("proxy") or "")
    for index, address in enumerate(addresses):
        request = httpx.Request(
            "GET",
            url.copy_with(host=address),
            headers={
                "Host": url.netloc.decode("ascii"),
                "Connection": "close",
                "Accept-Encoding": "identity",
            },
            extensions={
                "sni_hostname": url.raw_host.decode("ascii"),
                "timeout": timeout.as_dict(),
            },
        )
        async with AsyncExitStack() as stack:
            try:
                if client is None and proxy.startswith(("http://", "https://")):
                    # HTTPX/httpcore 的 HTTP CONNECT 路径不支持 sni_hostname。
                    # aiohttp 可分别指定代理连接目标 IP 与目标证书/SNI 主机名。
                    session = await stack.enter_async_context(
                        aiohttp.ClientSession(
                            cookie_jar=aiohttp.DummyCookieJar(),
                            trust_env=False,
                            auto_decompress=False,
                        )
                    )
                    raw = await stack.enter_async_context(
                        session.get(
                            URL(str(request.url), encoded=True),
                            proxy=proxy,
                            headers=dict(request.headers),
                            allow_redirects=False,
                            server_hostname=url.raw_host.decode("ascii"),
                            timeout=aiohttp.ClientTimeout(
                                total=None,
                                sock_connect=timeout.connect,
                                sock_read=timeout.read,
                            ),
                        )
                    )
                    response = httpx.Response(
                        raw.status,
                        headers=raw.raw_headers,
                        stream=_ProxyResponseStream(raw),
                        request=request,
                    )
                else:
                    if client is not None:
                        active_client = client
                    else:
                        active_client = await stack.enter_async_context(
                            httpx.AsyncClient(**kwargs)
                        )
                    response = await active_client.send(
                        request, stream=True, auth=None, follow_redirects=False
                    )
                stack.push_async_callback(response.aclose)
            except (
                httpx.ConnectError,
                httpx.ConnectTimeout,
                aiohttp.ClientConnectorError,
            ):
                if index == len(addresses) - 1:
                    raise
                continue
            yield response
            return


@asynccontextmanager
async def stream_remote_url(
    value: str,
    *,
    policy: RemoteURLPolicy,
    timeout: httpx.Timeout,
    client: httpx.AsyncClient | None = None,
    proxy_config: Any | None = None,
) -> AsyncIterator[httpx.Response]:
    current = value
    for redirects in range(_MAX_REDIRECTS + 1):
        url, addresses = await policy.resolve(current)
        async with _open_pinned_response(
            url, addresses, timeout=timeout, client=client, proxy_config=proxy_config
        ) as response:
            if response.has_redirect_location:
                if redirects == _MAX_REDIRECTS:
                    raise httpx.TooManyRedirects(
                        "远程附件重定向次数超过上限", request=response.request
                    )
                # 相对跳转按原始域名解析，不能按固定 IP 后的 wire URL 解析。
                current = str(url.join(response.headers["location"]))
                continue
            yield response
            return
