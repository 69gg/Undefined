from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
import hashlib
import logging
import mimetypes
from pathlib import Path
import shutil
import threading
from typing import Any
from uuid import uuid4

from PIL import Image

from Undefined.attachments import AttachmentRecord
from Undefined.context import RequestContext
from Undefined.memes._image_utils import (
    _compose_grid,
    _extract_gif_frames,
    _guess_suffix,
    _is_retryable_llm_error,
    _normalize_tags,
    _now_iso,
)
from Undefined.memes._image_utils import _sample_frame_indices  # noqa: F401
from Undefined.memes.models import (
    IngestDigestLockEntry,
    MemeRecord,
    MemeSearchItem,
    MemeSourceRecord,
    build_search_text,
)
from Undefined.memes.search import MemeSearchMixin
from Undefined.memes.store import MemeStore
from Undefined.memes.vector_store import MemeVectorStore
from Undefined.utils.io import run_cancellation_safe
from Undefined.utils.paths import ensure_dir

logger = logging.getLogger(__name__)

__all__ = [
    "MemeService",
    "_compose_grid",
    "_extract_gif_frames",
    "_is_retryable_llm_error",
    "_sample_frame_indices",
]


class MemeService(MemeSearchMixin):
    def __init__(
        self,
        *,
        config_getter: Any,
        store: MemeStore,
        vector_store: MemeVectorStore,
        job_queue: Any | None = None,
        ai_client: Any | None = None,
        attachment_registry: Any | None = None,
        retrieval_runtime: Any | None = None,
    ) -> None:
        self._config_getter = config_getter
        self._store = store
        self._vector_store = vector_store
        self._job_queue = job_queue
        self._ai_client = ai_client
        self._attachment_registry = attachment_registry
        self._retrieval_runtime = retrieval_runtime
        # Serialize same-content ingest and final metadata/index mutations.
        self._ingest_digest_locks: dict[str, IngestDigestLockEntry] = {}
        self._ingest_digest_locks_guard = asyncio.Lock()
        self._prune_lock = asyncio.Lock()
        self._global_image_cache: dict[str, AttachmentRecord] = {}
        self._global_image_cache_lock = threading.Lock()
        self._global_image_cache_generation = 0

    @property
    def enabled(self) -> bool:
        cfg = self._config_getter()
        return bool(getattr(cfg, "enabled", False))

    @property
    def default_query_mode(self) -> str:
        mode = (
            str(
                getattr(self._config_getter(), "query_default_mode", "hybrid")
                or "hybrid"
            )
            .strip()
            .lower()
        )
        return mode if mode in {"keyword", "semantic", "hybrid"} else "hybrid"

    def _cfg(self) -> Any:
        return self._config_getter()

    def _blob_dir(self) -> Path:
        return ensure_dir(Path(self._cfg().blob_dir))

    async def _acquire_ingest_digest_lock(self, digest: str) -> IngestDigestLockEntry:
        async with self._ingest_digest_locks_guard:
            entry = self._ingest_digest_locks.get(digest)
            if entry is None:
                entry = IngestDigestLockEntry(lock=asyncio.Lock())
                self._ingest_digest_locks[digest] = entry
            entry.users += 1
        try:
            await entry.lock.acquire()
        except BaseException:
            await self._release_ingest_digest_lock_reference(digest, entry)
            raise
        return entry

    async def _release_ingest_digest_lock_reference(
        self,
        digest: str,
        entry: IngestDigestLockEntry,
        *,
        release_lock: bool = False,
    ) -> None:
        if release_lock and entry.lock.locked():
            entry.lock.release()
        async with self._ingest_digest_locks_guard:
            entry.users = max(0, entry.users - 1)
            current = self._ingest_digest_locks.get(digest)
            if current is entry and entry.users == 0 and not entry.lock.locked():
                self._ingest_digest_locks.pop(digest, None)

    @asynccontextmanager
    async def _meme_mutation_lock(self, digest: str) -> AsyncIterator[None]:
        entry = await self._acquire_ingest_digest_lock(digest)
        try:
            yield
        finally:
            await run_cancellation_safe(
                self._release_ingest_digest_lock_reference(
                    digest, entry, release_lock=True
                )
            )

    def _preview_dir(self) -> Path:
        return ensure_dir(Path(self._cfg().preview_dir))

    def _queue_enabled(self) -> bool:
        return self._job_queue is not None

    def _invalidate_global_image_cache(self, uid: str) -> None:
        normalized_uid = str(uid or "").strip()
        if not normalized_uid:
            return
        with self._global_image_cache_lock:
            self._global_image_cache.pop(normalized_uid, None)
            self._global_image_cache_generation += 1

    async def get_meme(self, uid: str) -> dict[str, Any] | None:
        record = await self._store.get(uid)
        if record is None:
            return None
        sources = await self._store.get_sources(uid)
        return {
            "record": self.serialize_record(record),
            "sources": [source.__dict__ for source in sources],
        }

    async def get_record(self, uid: str) -> MemeRecord | None:
        return await self._store.get(uid)

    def serialize_record(self, record: MemeRecord) -> dict[str, Any]:
        preview_path = record.preview_path or record.blob_path
        return {
            "uid": record.uid,
            "description": record.description,
            "auto_description": record.auto_description,
            "manual_description": record.manual_description,
            "ocr_text": record.ocr_text,
            "tags": list(record.tags),
            "aliases": list(record.aliases),
            "enabled": bool(record.enabled),
            "pinned": bool(record.pinned),
            "is_animated": bool(record.is_animated),
            "mime_type": record.mime_type,
            "file_size": record.file_size,
            "width": record.width,
            "height": record.height,
            "blob_url": f"/api/v1/management/memes/{record.uid}/blob",
            "preview_url": f"/api/v1/management/memes/{record.uid}/preview",
            "use_count": record.use_count,
            "last_used_at": record.last_used_at,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "status": record.status,
            "search_text": record.search_text,
            "preview_path": preview_path,
        }

    def serialize_list_item(self, record: MemeRecord) -> dict[str, Any]:
        return {
            "uid": record.uid,
            "description": record.description,
            "enabled": bool(record.enabled),
            "pinned": bool(record.pinned),
            "is_animated": bool(record.is_animated),
            "use_count": int(record.use_count),
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "status": record.status,
        }

    async def list_memes(
        self,
        *,
        query: str = "",
        enabled: bool | None = None,
        animated: bool | None = None,
        pinned: bool | None = None,
        sort: str = "updated_at",
        page: int = 1,
        page_size: int = 50,
        summary: bool = False,
    ) -> dict[str, Any]:
        items, total = await self._store.list_memes(
            query=query,
            enabled=enabled,
            animated=animated,
            pinned=pinned,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        return {
            "ok": True,
            "total": total,
            "window_total": total,
            "total_exact": True,
            "page": max(1, int(page)),
            "page_size": max(1, min(200, int(page_size))),
            "has_more": max(1, int(page)) * max(1, min(200, int(page_size))) < total,
            "sort": str(sort or "updated_at"),
            "items": [
                self.serialize_list_item(item)
                if summary
                else self.serialize_record(item)
                for item in items
            ],
        }

    async def stats(self) -> dict[str, Any]:
        stats = await self._store.stats()
        cfg = self._cfg()
        stats["max_items"] = int(cfg.max_items)
        stats["max_total_bytes"] = int(cfg.max_total_bytes)
        queue = self._job_queue.snapshot() if self._job_queue is not None else None
        stats["queue"] = queue
        return stats

    async def update_meme(
        self,
        uid: str,
        *,
        manual_description: str | None = None,
        tags: list[str] | str | None = None,
        aliases: list[str] | str | None = None,
        enabled: bool | None = None,
        pinned: bool | None = None,
    ) -> dict[str, Any] | None:
        record = await self._store.get(uid)
        if record is None:
            return None

        async def commit() -> dict[str, Any] | None:
            current = await self._store.get(uid)
            if current is None or current.generation != record.generation:
                return None
            next_tags = list(current.tags) if tags is None else _normalize_tags(tags)
            next_aliases = (
                list(current.aliases) if aliases is None else _normalize_tags(aliases)
            )
            next_manual = (
                current.manual_description
                if manual_description is None
                else str(manual_description or "").strip()
            )
            next_search_text = build_search_text(
                manual_description=next_manual,
                auto_description=current.auto_description,
                ocr_text="",
                tags=next_tags,
                aliases=next_aliases,
            )

            updated = await self._store.update_fields(
                uid,
                {
                    "manual_description": next_manual,
                    "tags_json": next_tags,
                    "aliases_json": next_aliases,
                    "enabled": current.enabled if enabled is None else bool(enabled),
                    "pinned": current.pinned if pinned is None else bool(pinned),
                    "search_text": next_search_text,
                    "updated_at": _now_iso(),
                },
                expected_record=current,
            )
            if updated is None:
                return None
            self._invalidate_global_image_cache(uid)
            await self._vector_store.upsert(updated)
            return self.serialize_record(updated)

        async with self._meme_mutation_lock(record.content_sha256):
            return await run_cancellation_safe(commit())

    async def delete_meme(
        self, uid: str, *, expected_record: MemeRecord | None = None
    ) -> bool:
        record = expected_record or await self._store.get(uid)
        if record is None:
            return False

        async def commit() -> bool:
            current = await self._store.get(uid)
            if (
                current is None
                or current.generation != record.generation
                or current.content_sha256 != record.content_sha256
                or (
                    expected_record is not None
                    and current.revision != expected_record.revision
                )
            ):
                return False
            # 保留可重试的 SQL 记录和容量统计，直到所有外部收尾成功。
            await self._vector_store.delete(uid)
            await asyncio.to_thread(
                self._delete_file_if_exists, Path(current.blob_path), strict=True
            )
            if current.preview_path and current.preview_path != current.blob_path:
                await asyncio.to_thread(
                    self._delete_file_if_exists,
                    Path(current.preview_path),
                    strict=True,
                )
            await asyncio.to_thread(self._cleanup_gif_frame_files, uid, strict=True)
            deleted = await self._store.delete(
                uid, expected_record=expected_record or current
            )
            if deleted is None:
                return False
            self._invalidate_global_image_cache(uid)
            return True

        async with self._meme_mutation_lock(record.content_sha256):
            return await run_cancellation_safe(commit())

    def _delete_file_if_exists(self, path: Path, *, strict: bool = False) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            if strict:
                raise
            logger.debug("[memes] 删除文件失败: path=%s", path, exc_info=True)

    def _cleanup_gif_frame_files(self, uid: str, *, strict: bool = False) -> None:
        """清理 GIF 多帧分析产生的临时帧文件 ({uid}_f{i}.png)。"""
        preview_dir = self._preview_dir()
        for frame_file in preview_dir.glob(f"{uid}_f*.png"):
            try:
                frame_file.unlink(missing_ok=True)
            except OSError:
                if strict:
                    raise
                logger.debug(
                    "[memes] 删除帧文件失败: path=%s", frame_file, exc_info=True
                )

    async def _cleanup_meme_artifacts(
        self,
        *,
        uid: str | None,
        blob_path: Path,
        preview_path: Path | None,
    ) -> None:
        if uid:
            try:
                await self._store.delete(uid)
                self._invalidate_global_image_cache(uid)
            except Exception:
                logger.exception(
                    "[memes] 清理记录失败: uid=%s",
                    uid,
                )
            try:
                await self._vector_store.delete(uid)
            except Exception:
                logger.exception(
                    "[memes] 清理向量索引失败: uid=%s",
                    uid,
                )
        await asyncio.to_thread(self._delete_file_if_exists, blob_path)
        if preview_path is not None and preview_path != blob_path:
            await asyncio.to_thread(self._delete_file_if_exists, preview_path)
        if uid:
            await asyncio.to_thread(self._cleanup_gif_frame_files, uid)

    async def search_memes(
        self,
        query: str,
        *,
        query_mode: str = "hybrid",
        keyword_query: str | None = None,
        semantic_query: str | None = None,
        top_k: int = 8,
        include_disabled: bool = False,
        sort: str = "relevance",
    ) -> dict[str, Any]:
        raw_query = str(query or "").strip()
        raw_keyword_query = str(keyword_query or "").strip()
        raw_semantic_query = str(semantic_query or "").strip()
        normalized_mode = str(query_mode or "hybrid").strip().lower()
        if normalized_mode not in {"keyword", "semantic", "hybrid"}:
            normalized_mode = "hybrid"
        resolved_keyword_query = raw_keyword_query or raw_query
        resolved_semantic_query = raw_semantic_query or raw_query
        if normalized_mode == "keyword" and not resolved_keyword_query:
            return {
                "ok": True,
                "count": 0,
                "query_mode": normalized_mode,
                "keyword_query": resolved_keyword_query,
                "semantic_query": resolved_semantic_query,
                "items": [],
            }
        if normalized_mode == "semantic" and not resolved_semantic_query:
            return {
                "ok": True,
                "count": 0,
                "query_mode": normalized_mode,
                "keyword_query": resolved_keyword_query,
                "semantic_query": resolved_semantic_query,
                "items": [],
            }
        if (
            normalized_mode == "hybrid"
            and not resolved_keyword_query
            and not resolved_semantic_query
        ):
            return {
                "ok": True,
                "count": 0,
                "query_mode": normalized_mode,
                "keyword_query": resolved_keyword_query,
                "semantic_query": resolved_semantic_query,
                "items": [],
            }

        cfg = self._cfg()
        keyword_hits: list[dict[str, Any]] = []
        if normalized_mode in {"keyword", "hybrid"} and resolved_keyword_query:
            keyword_hits = await self._store.search_keyword(
                resolved_keyword_query,
                limit=max(int(cfg.keyword_top_k), int(top_k)),
                include_disabled=include_disabled,
            )
        semantic_hits: list[dict[str, Any]] = []
        if normalized_mode in {"semantic", "hybrid"} and resolved_semantic_query:
            semantic_hits = await self._vector_store.query(
                resolved_semantic_query,
                top_k=max(int(cfg.semantic_top_k), int(top_k)),
                include_disabled=include_disabled,
            )
        merged: dict[str, dict[str, Any]] = {}

        for item in keyword_hits:
            record: MemeRecord = item["record"]
            merged[record.uid] = {
                "record": record,
                "keyword_score": float(item.get("keyword_score", 0.0)),
                "semantic_score": 0.0,
                "rerank_score": None,
            }

        missing_semantic_uids = [
            str(item.get("uid") or "").strip()
            for item in semantic_hits
            if str(item.get("uid") or "").strip()
            and str(item.get("uid") or "").strip() not in merged
        ]
        missing_records = (
            await self._store.get_many(missing_semantic_uids)
            if missing_semantic_uids
            else {}
        )

        for item in semantic_hits:
            uid = str(item.get("uid") or "").strip()
            if not uid:
                continue
            existing = merged.get(uid)
            if existing is None:
                stored_record = missing_records.get(uid)
                if (
                    stored_record is None
                    or stored_record.status != "ready"
                    or (not include_disabled and not stored_record.enabled)
                ):
                    continue
                existing = {
                    "record": stored_record,
                    "keyword_score": 0.0,
                    "semantic_score": 0.0,
                    "rerank_score": None,
                }
                merged[uid] = existing
            existing["semantic_score"] = max(
                float(existing.get("semantic_score", 0.0)),
                float(item.get("semantic_score", 0.0)),
            )

        reranker = (
            self._retrieval_runtime.ensure_reranker()
            if self._retrieval_runtime is not None
            else None
        )
        ranked_candidates = list(merged.values())
        rerank_query = resolved_semantic_query or resolved_keyword_query
        if (
            reranker is not None
            and normalized_mode in {"semantic", "hybrid"}
            and rerank_query
            and ranked_candidates
        ):
            documents = [
                candidate["record"].search_text for candidate in ranked_candidates
            ]
            reranked = await reranker.rerank(
                rerank_query,
                documents,
                top_n=min(len(documents), int(cfg.rerank_top_k)),
            )
            for item in reranked:
                try:
                    index = int(item.get("index"))
                except (TypeError, ValueError):
                    continue
                if index < 0 or index >= len(ranked_candidates):
                    continue
                ranked_candidates[index]["rerank_score"] = float(
                    item.get("relevance_score", 0.0) or 0.0
                )

        def _final_score(item: dict[str, Any]) -> float:
            rerank_score = item.get("rerank_score")
            if rerank_score is not None:
                return float(rerank_score)
            return max(
                float(item.get("keyword_score", 0.0)),
                float(item.get("semantic_score", 0.0)),
            )

        normalized_sort = str(sort or "relevance").strip().lower()
        if normalized_sort == "use_count":
            ranked_candidates.sort(
                key=lambda item: (
                    item["record"].pinned,
                    item["record"].use_count,
                    item["record"].updated_at,
                    _final_score(item),
                ),
                reverse=True,
            )
        elif normalized_sort == "created_at":
            ranked_candidates.sort(
                key=lambda item: (
                    item["record"].pinned,
                    item["record"].created_at,
                    item["record"].updated_at,
                    _final_score(item),
                ),
                reverse=True,
            )
        elif normalized_sort == "updated_at":
            ranked_candidates.sort(
                key=lambda item: (
                    item["record"].pinned,
                    item["record"].updated_at,
                    item["record"].use_count,
                    _final_score(item),
                ),
                reverse=True,
            )
        else:
            ranked_candidates.sort(
                key=lambda item: (
                    _final_score(item),
                    item["record"].pinned,
                    item["record"].use_count,
                    item["record"].updated_at,
                ),
                reverse=True,
            )

        items: list[dict[str, Any]] = []
        for candidate in ranked_candidates[: max(1, int(top_k))]:
            record = candidate["record"]
            search_item = MemeSearchItem(
                uid=record.uid,
                description=record.description,
                tags=list(record.tags),
                aliases=list(record.aliases),
                enabled=bool(record.enabled),
                pinned=bool(record.pinned),
                is_animated=record.is_animated,
                created_at=record.created_at,
                updated_at=record.updated_at,
                score=round(_final_score(candidate), 6),
                keyword_score=round(float(candidate.get("keyword_score", 0.0)), 6),
                semantic_score=round(float(candidate.get("semantic_score", 0.0)), 6),
                rerank_score=(
                    round(float(candidate["rerank_score"]), 6)
                    if candidate.get("rerank_score") is not None
                    else None
                ),
                use_count=record.use_count,
            )
            items.append(search_item.__dict__)
        return {
            "ok": True,
            "count": len(items),
            "query_mode": normalized_mode,
            "keyword_query": resolved_keyword_query,
            "semantic_query": resolved_semantic_query,
            "sort": normalized_sort,
            "items": items,
        }

    async def enqueue_incoming_attachments(
        self,
        *,
        attachments: list[dict[str, str]],
        chat_type: str,
        chat_id: int,
        sender_id: int,
        message_id: int | None,
        scope_key: str,
    ) -> None:
        if not self.enabled or not self._queue_enabled():
            return
        cfg = self._cfg()
        if chat_type == "group" and not bool(cfg.auto_ingest_group):
            return
        if chat_type == "private" and not bool(cfg.auto_ingest_private):
            return

        for item in attachments:
            media_type = str(item.get("media_type") or item.get("kind") or "").strip()
            uid = str(item.get("uid") or "").strip()
            if media_type != "image" or not uid:
                continue
            job = {
                "request_id": f"meme_ingest_{uid}",
                "kind": "ingest",
                "attachment_uid": uid,
                "scope_key": scope_key,
                "chat_type": chat_type,
                "chat_id": str(chat_id),
                "sender_id": str(sender_id),
                "message_id": str(message_id or ""),
                "queued_at": _now_iso(),
            }
            queue = self._job_queue
            if queue is None:
                return
            await queue.enqueue(job)

    async def enqueue_reanalyze(self, uid: str) -> str | None:
        if not self._queue_enabled():
            return None
        queue = self._job_queue
        if queue is None:
            return None
        result = await queue.enqueue(
            {
                "request_id": f"meme_reanalyze_{uid}",
                "kind": "reanalyze",
                "uid": uid,
                "queued_at": _now_iso(),
            }
        )
        return str(result)

    async def enqueue_reindex(self, uid: str) -> str | None:
        if not self._queue_enabled():
            return None
        queue = self._job_queue
        if queue is None:
            return None
        result = await queue.enqueue(
            {
                "request_id": f"meme_reindex_{uid}",
                "kind": "reindex",
                "uid": uid,
                "queued_at": _now_iso(),
            }
        )
        return str(result)

    async def process_job(self, job: Mapping[str, Any]) -> None:
        kind = str(job.get("kind") or "").strip().lower()
        if kind == "ingest":
            await self._process_ingest_job(job)
            return
        if kind == "reanalyze":
            await self._process_reanalyze_job(job)
            return
        if kind == "reindex":
            await self._process_reindex_job(job)
            return
        raise ValueError(f"unsupported meme job kind: {kind}")

    async def _process_reindex_job(self, job: Mapping[str, Any]) -> None:
        uid = str(job.get("uid") or "").strip()
        if not uid:
            return
        record = await self._store.get(uid)
        if record is None:
            return

        async def commit() -> None:
            current = await self._store.get(uid)
            if current is not None and current.generation == record.generation:
                await self._vector_store.upsert(current)

        async with self._meme_mutation_lock(record.content_sha256):
            await run_cancellation_safe(commit())

    async def _process_reanalyze_job(self, job: Mapping[str, Any]) -> None:
        uid = str(job.get("uid") or "").strip()
        if not uid:
            return
        record = await self._store.get(uid)
        if record is None:
            return
        if self._ai_client is None:
            raise RuntimeError("reanalyze requires ai_client")
        analyze_path: str | list[str] = (
            record.preview_path if record.preview_path else record.blob_path
        )
        # GIF 多帧模式：与 ingest 路径保持一致
        if record.is_animated:
            cfg = self._cfg()
            if str(getattr(cfg, "gif_analysis_mode", "grid")).lower() == "multi":
                frame_owner = f"{uid}_{uuid4().hex}"
                try:
                    analyze_path = await run_cancellation_safe(
                        self._prepare_gif_multi_frames(
                            Path(record.blob_path), frame_owner
                        )
                    )
                    await self._reanalyze_record(record, analyze_path)
                finally:
                    await run_cancellation_safe(
                        asyncio.to_thread(self._cleanup_gif_frame_files, frame_owner)
                    )
                return
        await self._reanalyze_record(record, analyze_path)

    async def _reanalyze_record(
        self, record: MemeRecord, analyze_path: str | list[str]
    ) -> None:
        uid = record.uid
        ai_client = self._ai_client
        if ai_client is None:
            raise RuntimeError("reanalyze requires ai_client")
        try:
            judgement = await ai_client.judge_meme_image(analyze_path)
        except Exception as exc:
            if _is_retryable_llm_error(exc):
                raise
            logger.exception(
                "[memes] judge stage failed during reanalyze: uid=%s err=%s", uid, exc
            )
            return
        if not bool(judgement.get("is_meme", False)):
            await self.delete_meme(uid, expected_record=record)
            return
        try:
            described = await ai_client.describe_meme_image(analyze_path)
        except Exception as exc:
            if _is_retryable_llm_error(exc):
                raise
            logger.exception(
                "[memes] describe stage failed during reanalyze: uid=%s err=%s",
                uid,
                exc,
            )
            return
        auto_description = str(described.get("description") or "").strip()
        next_tags = _normalize_tags(described.get("tags"))
        if not auto_description and not next_tags:
            logger.warning(
                "[memes] reanalyze describe failed, skip update: uid=%s", uid
            )
            return

        async def commit() -> None:
            current = await self._store.get(uid)
            if current is None:
                return
            saved = await self._store.update_fields(
                uid,
                {
                    "auto_description": auto_description,
                    "ocr_text": "",
                    "tags_json": next_tags,
                    "search_text": build_search_text(
                        manual_description=current.manual_description,
                        auto_description=auto_description,
                        ocr_text="",
                        tags=next_tags,
                        aliases=current.aliases,
                    ),
                    "updated_at": _now_iso(),
                },
                expected_record=record,
            )
            if saved is not None:
                self._invalidate_global_image_cache(saved.uid)
                await self._vector_store.upsert(saved)

        async with self._meme_mutation_lock(record.content_sha256):
            await run_cancellation_safe(commit())

    async def _process_ingest_job(self, job: Mapping[str, Any]) -> None:
        if self._attachment_registry is None:
            raise RuntimeError("ingest requires attachment_registry")
        if self._ai_client is None:
            raise RuntimeError("ingest requires ai_client")

        attachment_uid = str(job.get("attachment_uid") or "").strip()
        scope_key = str(job.get("scope_key") or "").strip() or None
        if not attachment_uid:
            return
        attachment = self._attachment_registry.resolve(attachment_uid, scope_key)
        if attachment is None:
            raise FileNotFoundError(f"attachment uid unavailable: {attachment_uid}")
        if str(attachment.media_type).lower() != "image":
            return
        source_path = Path(str(attachment.local_path or ""))
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        file_size = source_path.stat().st_size
        cfg = self._cfg()
        if file_size > int(cfg.max_source_image_bytes):
            logger.info(
                "[memes] skip oversized image: uid=%s size=%s limit=%s",
                attachment_uid,
                file_size,
                cfg.max_source_image_bytes,
            )
            return

        digest = await asyncio.to_thread(self._hash_file, source_path)
        digest_lock_entry = await self._acquire_ingest_digest_lock(digest)
        try:
            existing = await self._store.find_by_sha256(digest)
            if existing is not None and not Path(existing.blob_path).is_file():
                logger.warning(
                    "[memes] 检测到孤儿记录，删除后重新入库: uid=%s blob_path=%s",
                    existing.uid,
                    existing.blob_path,
                )
                await self._cleanup_meme_artifacts(
                    uid=existing.uid,
                    blob_path=Path(existing.blob_path),
                    preview_path=(
                        Path(existing.preview_path) if existing.preview_path else None
                    ),
                )
                existing = await self._store.find_by_sha256(digest)
                if existing is not None and not Path(existing.blob_path).is_file():
                    raise RuntimeError(
                        f"stale meme record cleanup failed: uid={existing.uid}"
                    )
            source = MemeSourceRecord(
                uid=existing.uid if existing is not None else "",
                source_type="message_attachment",
                chat_type=str(job.get("chat_type") or ""),
                chat_id=str(job.get("chat_id") or ""),
                sender_id=str(job.get("sender_id") or ""),
                message_id=str(job.get("message_id") or ""),
                attachment_uid=attachment_uid,
                source_url=str(attachment.source_ref or ""),
                seen_at=_now_iso(),
            )
            if existing is not None:
                await self._store.add_source(replace(source, uid=existing.uid))
                await self._vector_store.upsert(existing)
                return

            with Image.open(source_path) as image:
                width, height = image.size
                is_animated = bool(getattr(image, "is_animated", False))
            if is_animated and not bool(cfg.allow_gif):
                return

            uid = await self._generate_uid()
            suffix = _guess_suffix(source_path, str(attachment.mime_type or ""))
            blob_path = self._blob_dir() / f"{uid}{suffix}"
            cleanup_preview_path = (
                self._preview_dir() / f"{uid}.png" if is_animated else blob_path
            )
            persisted_uid: str | None = None

            try:
                preview_path = await self._prepare_blob_and_preview(
                    source_path=source_path,
                    target_uid=uid,
                    suffix=suffix,
                    is_animated=is_animated,
                )
                if preview_path is not None:
                    cleanup_preview_path = preview_path
                mime_type = str(
                    attachment.mime_type
                    or mimetypes.guess_type(source_path.name)[0]
                    or "application/octet-stream"
                )
                analyze_path: str | list[str] = str(
                    preview_path if preview_path is not None else blob_path
                )
                if (
                    is_animated
                    and str(getattr(cfg, "gif_analysis_mode", "grid")).lower()
                    == "multi"
                ):
                    analyze_path = await self._prepare_gif_multi_frames(
                        source_path, uid
                    )
                meme_group_id = 0
                meme_user_id = 0
                meme_chat_type = str(job.get("chat_type") or "").strip().lower()
                if meme_chat_type == "group":
                    try:
                        meme_group_id = max(0, int(str(job.get("chat_id") or 0)))
                    except (TypeError, ValueError):
                        meme_group_id = 0
                elif meme_chat_type == "private":
                    for candidate in (job.get("chat_id"), job.get("sender_id")):
                        if candidate is None:
                            continue
                        try:
                            parsed_uid = int(str(candidate).strip())
                        except (TypeError, ValueError):
                            continue
                        if parsed_uid > 0:
                            meme_user_id = parsed_uid
                            break
                async with AsyncExitStack() as vision_ctx_stack:
                    if meme_group_id > 0:
                        await vision_ctx_stack.enter_async_context(
                            RequestContext(request_type="group", group_id=meme_group_id)
                        )
                    elif meme_user_id > 0:
                        await vision_ctx_stack.enter_async_context(
                            RequestContext(
                                request_type="private",
                                user_id=meme_user_id,
                                sender_id=meme_user_id,
                            )
                        )
                    try:
                        judgement = await self._ai_client.judge_meme_image(analyze_path)
                    except Exception as exc:
                        if _is_retryable_llm_error(exc):
                            if isinstance(analyze_path, list):
                                await asyncio.to_thread(
                                    self._cleanup_gif_frame_files, uid
                                )
                            raise
                        logger.exception(
                            "[memes] judge stage failed, treat as non-meme: uid=%s err=%s",
                            uid,
                            exc,
                        )
                        judgement = {"is_meme": False}
                    if not bool(judgement.get("is_meme", False)):
                        if isinstance(analyze_path, list):
                            await asyncio.to_thread(self._cleanup_gif_frame_files, uid)
                        await self._cleanup_meme_artifacts(
                            uid=None,
                            blob_path=blob_path,
                            preview_path=cleanup_preview_path,
                        )
                        return

                    try:
                        described = await self._ai_client.describe_meme_image(
                            analyze_path
                        )
                    except Exception as exc:
                        if _is_retryable_llm_error(exc):
                            if isinstance(analyze_path, list):
                                await asyncio.to_thread(
                                    self._cleanup_gif_frame_files, uid
                                )
                            raise
                        logger.exception(
                            "[memes] describe stage failed, drop uid=%s err=%s",
                            uid,
                            exc,
                        )
                        described = {"description": "", "tags": []}
                # GIF 多帧文件用完即清理
                if isinstance(analyze_path, list):
                    await asyncio.to_thread(self._cleanup_gif_frame_files, uid)
                tags = _normalize_tags(described.get("tags"))
                auto_description = str(described.get("description") or "").strip()
                if not auto_description and not tags:
                    logger.warning(
                        "[memes] describe stage returned empty result, drop uid=%s", uid
                    )
                    await self._cleanup_meme_artifacts(
                        uid=None,
                        blob_path=blob_path,
                        preview_path=cleanup_preview_path,
                    )
                    return
                now = _now_iso()
                record = MemeRecord(
                    uid=uid,
                    content_sha256=digest,
                    blob_path=str(blob_path),
                    preview_path=(
                        str(preview_path) if preview_path is not None else None
                    ),
                    mime_type=mime_type,
                    file_size=file_size,
                    width=width,
                    height=height,
                    is_animated=is_animated,
                    enabled=True,
                    pinned=False,
                    auto_description=auto_description,
                    manual_description="",
                    ocr_text="",
                    tags=tags,
                    aliases=[],
                    search_text=build_search_text(
                        manual_description="",
                        auto_description=auto_description,
                        ocr_text="",
                        tags=tags,
                        aliases=[],
                    ),
                    use_count=0,
                    last_used_at="",
                    created_at=now,
                    updated_at=now,
                    status="ready",
                    segment_data={"subType": "1"},
                )
                saved = await self._store.upsert_record(record)
                self._invalidate_global_image_cache(saved.uid)
                persisted_uid = saved.uid
                await self._store.add_source(replace(source, uid=saved.uid))
                await self._vector_store.upsert(saved)
            except Exception:
                await self._cleanup_meme_artifacts(
                    uid=persisted_uid,
                    blob_path=blob_path,
                    preview_path=cleanup_preview_path,
                )
                raise
        finally:
            await self._release_ingest_digest_lock_reference(
                digest,
                digest_lock_entry,
                release_lock=True,
            )
        await self._prune_if_needed()

    async def _prepare_blob_and_preview(
        self,
        *,
        source_path: Path,
        target_uid: str,
        suffix: str,
        is_animated: bool,
    ) -> Path | None:
        blob_path = self._blob_dir() / f"{target_uid}{suffix}"

        def _copy() -> None:
            shutil.copy2(source_path, blob_path)

        await asyncio.to_thread(_copy)
        if not is_animated:
            return blob_path

        cfg = self._cfg()
        mode = str(getattr(cfg, "gif_analysis_mode", "grid")).lower()
        n_frames = max(2, int(getattr(cfg, "gif_analysis_frames", 6)))
        preview_path = self._preview_dir() / f"{target_uid}.png"

        def _render_preview() -> None:
            frames = _extract_gif_frames(source_path, n_frames)
            if mode == "multi":
                frames[0].save(preview_path, format="PNG")
            else:
                _compose_grid(frames, preview_path)
            for f in frames:
                f.close()

        await asyncio.to_thread(_render_preview)
        return preview_path

    async def _prepare_gif_multi_frames(
        self, source_path: Path, target_uid: str
    ) -> list[str]:
        """multi 模式：将 GIF 各帧单独保存为 PNG，返回路径列表。"""
        cfg = self._cfg()
        n_frames = max(2, int(getattr(cfg, "gif_analysis_frames", 6)))
        preview_dir = self._preview_dir()

        def _render_frames() -> list[str]:
            frames = _extract_gif_frames(source_path, n_frames)
            paths: list[str] = []
            for i, frame in enumerate(frames):
                p = preview_dir / f"{target_uid}_f{i}.png"
                frame.save(p, format="PNG")
                frame.close()
                paths.append(str(p))
            return paths

        return await asyncio.to_thread(_render_frames)

    def _hash_file(self, path: Path) -> str:
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
        return hasher.hexdigest()

    async def _generate_uid(self) -> str:
        while True:
            candidate = f"pic_{uuid4().hex[:8]}"
            if await self._store.get(candidate) is not None:
                continue
            if (
                self._attachment_registry is not None
                and self._attachment_registry.get(candidate) is not None
            ):
                continue
            return candidate

    async def _prune_if_needed(self) -> None:
        async with self._prune_lock:
            cfg = self._cfg()
            stats = await self._store.stats()
            total_count = int(stats.get("total_count", 0))
            total_bytes = int(stats.get("total_bytes", 0))
            if total_count <= int(cfg.max_items) and total_bytes <= int(
                cfg.max_total_bytes
            ):
                return
            candidates = await self._store.list_prune_candidates()
            for candidate in candidates:
                if candidate.pinned:
                    continue
                stats = await self._store.stats()
                if int(stats.get("total_count", 0)) <= int(cfg.max_items) and int(
                    stats.get("total_bytes", 0)
                ) <= int(cfg.max_total_bytes):
                    break
                await self.delete_meme(candidate.uid, expected_record=candidate)

    async def blob_path_for_uid(
        self, uid: str, *, preview: bool = False
    ) -> Path | None:
        record = await self._store.get(uid)
        if record is None:
            return None
        path_text = (
            record.preview_path if preview and record.preview_path else record.blob_path
        )
        path = Path(path_text)
        return path if path.is_file() else None
