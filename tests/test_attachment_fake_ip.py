from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from PIL import Image

from Undefined.ai.client.setup import ClientSetupMixin
from Undefined.ai.multimodal.analyzer import MultimodalAnalyzer, _strict_image
import Undefined.ai.multimodal as multimodal_pkg
from Undefined.config.models import VisionModelConfig
from Undefined.attachments import remote
from Undefined.attachments.registry import AttachmentRegistry
from Undefined.attachments.remote import (
    FakeIPResolution,
    RemoteURLPolicy,
    UnsafeAttachmentURL,
)
from Undefined.config.hot_reload import _ATTACHMENT_KEYS
from Undefined.config.loader import Config


class _Body(httpx.AsyncByteStream):
    def __init__(self, content: bytes) -> None:
        self.content = content

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.content


def _resolver() -> FakeIPResolution:
    return FakeIPResolution.create(
        doh_url="https://resolver.example/dns-query", doh_ip="1.1.1.1"
    )


def _mock_doh(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
) -> None:
    real_client = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        assert "proxy" not in kwargs
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)


def _doh_response(
    request: httpx.Request, answer: list[dict[str, Any]]
) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"Content-Type": "application/dns-json"},
        stream=_Body(
            json.dumps(
                {
                    "Status": 0,
                    "Question": [
                        {
                            "name": request.url.params["name"],
                            "type": int(request.url.params["type"]),
                        }
                    ],
                    "Answer": answer,
                }
            ).encode()
        ),
    )


@pytest.mark.parametrize(
    "value",
    [
        "198.18.10/24",
        "198.18.1*.0",
        "198.018.10.*",
        "198.18.256.*",
        "198.18.10.＊",
        "198.18.10.*.0",
        "198.18. 10.*",
        "198.18.10.０",
        "198.18.10.",
        "*",
    ],
)
def test_fake_ip_requires_whole_ipv4_octets(value: str) -> None:
    with pytest.raises(ValueError, match="Fake-IP"):
        FakeIPResolution.create([value])


def test_fake_ip_matches_only_configured_octets() -> None:
    custom = FakeIPResolution.create(["198.*.42.*", "198.18.3.4"])
    assert custom.matches("198.18.42.5")
    assert custom.matches("::ffff:198.18.3.4")
    assert not custom.matches("198.18.3.5")
    assert not custom.matches("2001:4860::1")
    assert not FakeIPResolution.create([]).matches("198.18.10.2")


@pytest.mark.parametrize(
    ("url", "ip"),
    [
        ("http://resolver.example/dns-query", "1.1.1.1"),
        ("https://resolver.example/dns-query", ""),
        ("", "1.1.1.1"),
        ("https://resolver.example/dns-query", "10.0.0.1"),
        ("https://resolver.example/dns-query", "198.18.10.2"),
        ("https://resolver.example/dns-query", "::ffff:1.1.1.1"),
        ("https://resolver.example/dns-query", "resolver.example"),
        ("https://user@resolver.example/dns-query", "1.1.1.1"),
        ("https://resolver.example/dns-query?name=other.example", "1.1.1.1"),
        ("https://resolver.example/dns-query#", "1.1.1.1"),
        ("https://8.8.8.8/dns-query", "1.1.1.1"),
    ],
)
def test_fake_ip_doh_requires_https_and_pinned_public_address(
    url: str, ip: str
) -> None:
    with pytest.raises(ValueError, match="DoH"):
        FakeIPResolution.create(doh_url=url, doh_ip=ip)


@pytest.mark.asyncio
async def test_fake_ip_doh_resolves_and_pins_attachment_and_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local_dns: list[tuple[str, int]] = []
    doh_types: list[str] = []

    async def resolve(host: str, port: int) -> tuple[str, ...]:
        local_dns.append((host, port))
        return ("198.18.10.20",)

    def doh(request: httpx.Request) -> httpx.Response:
        query_type = request.url.params["type"]
        doh_types.append(query_type)
        assert request.url.host == "1.1.1.1"
        assert request.headers["Host"] == "resolver.example"
        assert request.extensions["sni_hostname"] == "resolver.example"
        assert request.url.params["name"] == "media.example."
        assert request.headers["Accept"] == "application/dns-json"
        return _doh_response(
            request,
            [
                {"name": "media.example.", "type": 5, "data": "cdn.example."},
                {
                    "name": "cdn.example.",
                    "type": int(query_type),
                    "data": (
                        "93.184.216.34" if query_type == "1" else "2606:4700::1111"
                    ),
                },
            ],
        )

    def media(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.216.34"
        assert request.headers["Host"] == "media.example:8443"
        assert request.extensions["sni_hostname"] == "media.example"
        assert request.url.path == "/image"
        return httpx.Response(200, content=b"image")

    monkeypatch.setattr(remote, "resolve_host_addresses", resolve)
    async with httpx.AsyncClient(transport=httpx.MockTransport(media)) as client:
        _mock_doh(monkeypatch, doh)
        async with remote.stream_remote_url(
            "https://media.example:8443/image",
            policy=RemoteURLPolicy.create([], 8192, fake_ip=_resolver()),
            timeout=httpx.Timeout(10),
            client=client,
        ) as response:
            assert await response.aread() == b"image"
    assert local_dns == [("media.example", 8443)]
    assert doh_types == ["1", "28"]


@pytest.mark.asyncio
async def test_fake_ip_without_doh_does_not_create_url_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def resolve(host: str, port: int) -> tuple[str, ...]:
        return ("198.18.10.88",)

    def no_request(request: httpx.Request) -> httpx.Response:
        pytest.fail("Unresolved Fake-IP must not produce an HTTP request")

    monkeypatch.setattr(remote, "resolve_host_addresses", resolve)
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_request)) as client:
        _mock_doh(monkeypatch, no_request)
        registry = AttachmentRegistry(
            http_client=client,
            registry_path=tmp_path / "registry.json",
            cache_dir=tmp_path,
        )
        with pytest.raises(UnsafeAttachmentURL, match="未配置 DoH"):
            await registry.register_remote_url(
                "group:1", "https://media.example/image", kind="image"
            )
        assert not (tmp_path / "registry.json").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    [
        "private",
        "fake",
        "wrong_type",
        "unrelated",
        "redirect",
        "compressed",
        "large",
        "malformed",
        "timeout",
        "empty",
    ],
)
async def test_fake_ip_doh_rejects_unusable_replies(
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr(remote, "_DOH_TIMEOUT", 0.05)

    async def doh(request: httpx.Request) -> httpx.Response:
        if kind == "timeout":
            await asyncio.sleep(2)
        if kind == "redirect":
            return httpx.Response(
                302, headers={"Location": "https://other.example/dns-query"}
            )
        if kind in {"large", "malformed", "compressed"}:
            return httpx.Response(
                200,
                headers={
                    "Content-Type": "application/dns-json",
                    "Content-Encoding": "gzip" if kind == "compressed" else "identity",
                },
                stream=_Body(
                    b"[" * (remote._DOH_MAX_BODY_BYTES + 1)
                    if kind == "large"
                    else b"[" * 1_500
                ),
            )
        if request.url.params["type"] == "28" or kind == "empty":
            return _doh_response(request, [])
        return _doh_response(
            request,
            [
                {
                    "name": "other.example."
                    if kind == "unrelated"
                    else "media.example.",
                    "type": 1,
                    "data": {
                        "private": "10.0.0.1",
                        "fake": "198.18.10.2",
                        "wrong_type": "2606:4700::1111",
                    }.get(kind, "93.184.216.34"),
                }
            ],
        )

    _mock_doh(monkeypatch, doh)
    with pytest.raises(UnsafeAttachmentURL, match="DoH"):
        await _resolver().resolve("media.example")


@pytest.mark.asyncio
async def test_fake_ip_does_not_relax_private_destination_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def resolve(host: str, port: int) -> tuple[str, ...]:
        return ("198.18.10.4", "10.0.0.3") if host == "mixed.example" else ("10.0.0.3",)

    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("These addresses may not be forwarded to the trusted resolver")

    monkeypatch.setattr(remote, "resolve_host_addresses", resolve)
    _mock_doh(monkeypatch, unexpected)
    policy = RemoteURLPolicy.create(
        ["https://trusted.example", "https://198.18.10.4"], 8192, fake_ip=_resolver()
    )
    for url in (
        "https://private.example",
        "https://mixed.example",
        "https://198.18.10.4",
        "https://[::ffff:198.18.10.4]",
    ):
        with pytest.raises(UnsafeAttachmentURL):
            await policy.resolve(url)
    assert (await policy.resolve("https://trusted.example"))[1] == ("10.0.0.3",)


def test_fake_ip_settings_are_loaded_and_routed_to_attachment_reload(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text("", encoding="utf-8")
    cfg = Config.load(config_path, strict=False)
    assert cfg.attachment_remote_download_fake_ip_patterns == ["198.18.10.*"]
    assert cfg.attachment_remote_download_doh_url == ""
    assert cfg.attachment_remote_download_doh_ip == ""
    registry = AttachmentRegistry()
    assert registry._remote_url_policy.fake_ip.doh_url is None
    setup = ClientSetupMixin.__new__(ClientSetupMixin)
    setup.attachment_registry = registry
    config_path.write_text(
        """[attachments]
remote_download_fake_ip_patterns = ["198.19.0.*"]
remote_download_doh_url = "https://resolver.example/dns-query"
remote_download_doh_ip = "1.1.1.1"
""",
        encoding="utf-8",
    )
    changes = cfg.update_from(Config.load(config_path, strict=False))
    keys = {
        "attachment_remote_download_fake_ip_patterns",
        "attachment_remote_download_doh_url",
        "attachment_remote_download_doh_ip",
    }
    assert keys <= changes.keys()
    assert keys <= _ATTACHMENT_KEYS
    setup.apply_attachment_config(cfg)
    assert registry._remote_url_policy.fake_ip.matches("198.19.0.20")
    assert not registry._remote_url_policy.fake_ip.matches("198.18.10.20")
    assert registry._remote_url_policy.fake_ip.doh_ip == "1.1.1.1"
    config_path.write_text(
        '[attachments]\nremote_download_fake_ip_patterns = ["198.19.0.1*"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Fake-IP"):
        Config.load(config_path, strict=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("strict", [True, False])
async def test_multimodal_download_uses_fake_ip_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    strict: bool,
) -> None:
    async def resolve(host: str, port: int) -> tuple[str, ...]:
        return ("198.19.0.4",)

    with BytesIO() as image_bytes:
        Image.new("RGB", (1, 1)).save(image_bytes, format="PNG")
        png = image_bytes.getvalue()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "1.1.1.1":
            answer = (
                [{"name": "media.example.", "type": 1, "data": "93.184.216.34"}]
                if request.url.params["type"] == "1"
                else []
            )
            return _doh_response(request, answer)
        assert request.url.host == "93.184.216.34"
        assert request.headers["Host"] == "media.example"
        return httpx.Response(200, content=png)

    monkeypatch.setattr(remote, "resolve_host_addresses", resolve)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs),
    )
    config = SimpleNamespace(
        attachment_remote_download_fake_ip_patterns=["198.19.0.*"],
        attachment_remote_download_doh_url="https://resolver.example/dns-query",
        attachment_remote_download_doh_ip="1.1.1.1",
    )
    url = "https://media.example/icon.png"
    if strict:
        data = await _strict_image(url, 1000, config)
    else:
        monkeypatch.setattr(multimodal_pkg, "_MEDIA_URL_CACHE_DIR", tmp_path)
        analyzer = MultimodalAnalyzer(
            requester=SimpleNamespace(),  # type: ignore[arg-type]
            vision_config=VisionModelConfig(
                api_url="https://vision.example/v1", api_key="test", model_name="test"
            ),
            config_getter=lambda: config,
        )
        data = await analyzer._load_media_content(url, "image")
    assert data.startswith("data:image/png;base64,")
