import asyncio
import shutil
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from aiohttp import web
from aiohttp.web_response import Response

from Undefined.config.loader import Config
from Undefined.config.loader import CONFIG_PATH, load_toml_data
from Undefined.config import get_config_manager
from Undefined.utils import io as async_io
from ..utils.config_io import config_write_lock
from ._shared import routes, check_auth
from ..utils import (
    ConfigTemplateSyncResult,
    read_config_source,
    validate_toml,
    validate_required_config,
    load_default_data,
    load_comment_map,
    merge_defaults,
    apply_patch,
    render_toml,
    sort_config,
    sync_config_file,
)

_BACKUP_DIR = Path("data") / "config_backups"
_MAX_BACKUPS = 50


def _config_backups() -> list[Path]:
    return sorted(
        _BACKUP_DIR.glob("config_*.toml"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    )


def _backup_config() -> str | None:
    """Create a timestamped backup of the current config.toml.

    Returns the backup filename, or *None* if the source file does not exist.
    """
    if not CONFIG_PATH.exists():
        return None
    _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    with NamedTemporaryFile(
        prefix=f"config_{ts}_", suffix=".toml", dir=_BACKUP_DIR, delete=False
    ) as backup:
        backup_path = Path(backup.name)
    try:
        shutil.copyfile(CONFIG_PATH, backup_path)
    except Exception:
        backup_path.unlink(missing_ok=True)
        raise
    # Trim old backups beyond the cap
    backups = _config_backups()
    while len(backups) > _MAX_BACKUPS:
        backups.pop(0).unlink(missing_ok=True)
    return backup_path.name


@routes.get("/api/v1/management/config")
@routes.get("/api/config")
async def get_config_handler(request: web.Request) -> Response:
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    return web.json_response(read_config_source())


@routes.post("/api/v1/management/config")
@routes.post("/api/config")
async def save_config_handler(request: web.Request) -> Response:
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    data = await request.json()
    content = data.get("content")
    if not content:
        return web.json_response({"error": "No content provided"}, status=400)
    valid, msg = validate_toml(content)
    if not valid:
        return web.json_response({"success": False, "error": msg}, status=400)
    try:
        parsed_content = tomllib.loads(content)
        Config.from_mapping(parsed_content, strict=False)
    except ValueError as exc:
        return web.json_response({"success": False, "error": str(exc)}, status=400)
    try:

        def write_config() -> None:
            with config_write_lock(CONFIG_PATH):
                _backup_config()
                async_io.write_text_sync(CONFIG_PATH, content, use_lock=False)

        async def save_and_reload() -> tuple[bool, str]:
            await asyncio.to_thread(write_config)
            get_config_manager().reload()
            return validate_required_config()

        logic_valid, logic_msg = await async_io.run_cancellation_safe(save_and_reload())
        return web.json_response(
            {
                "success": True,
                "message": "Saved",
                "warning": None if logic_valid else logic_msg,
            }
        )
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


@routes.post("/api/v1/management/config/validate")
async def validate_config_handler(request: web.Request) -> Response:
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    content = str(data.get("content") or "")
    syntax_valid, syntax_message = validate_toml(content)
    strict_valid = False
    strict_message = ""
    if syntax_valid:
        with NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".toml", delete=False
        ) as f:
            f.write(content)
            f.flush()
            temp_path = Path(f.name)
        try:
            Config.load(temp_path, strict=True)
            strict_valid = True
            strict_message = "OK"
        except Exception as exc:
            strict_valid = False
            strict_message = str(exc)
        finally:
            temp_path.unlink(missing_ok=True)
    return web.json_response(
        {
            "success": syntax_valid and strict_valid,
            "syntax_valid": syntax_valid,
            "syntax_message": syntax_message,
            "strict_valid": strict_valid,
            "strict_message": strict_message,
        }
    )


@routes.get("/api/v1/management/config/summary")
@routes.get("/api/config/summary")
async def config_summary_handler(request: web.Request) -> Response:
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    data = load_toml_data()
    defaults = load_default_data()
    summary = merge_defaults(defaults, data)
    ordered = sort_config(summary)
    comments = load_comment_map()
    return web.json_response({"data": ordered, "comments": comments})


@routes.post("/api/v1/management/config/patch")
@routes.post("/api/patch")
async def config_patch_handler(request: web.Request) -> Response:
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    patch = body.get("patch")
    if not isinstance(patch, dict):
        return web.json_response({"error": "Invalid payload"}, status=400)

    def write_patch() -> None:
        with config_write_lock(CONFIG_PATH):
            source = read_config_source()
            data = tomllib.loads(source["content"]) if source["content"].strip() else {}
            patched = apply_patch(data, patch)
            # 写盘前先做结构与冲突校验（如重复 group_id、reviewers.count 不匹配）
            Config.from_mapping(patched, strict=False)
            _backup_config()
            async_io.write_text_sync(
                CONFIG_PATH,
                render_toml(patched, comments=load_comment_map()),
                use_lock=False,
            )

    async def patch_and_reload() -> tuple[bool, str]:
        await asyncio.to_thread(write_patch)
        get_config_manager().reload()
        return validate_required_config()

    try:
        validation_ok, validation_msg = await async_io.run_cancellation_safe(
            patch_and_reload()
        )
    except tomllib.TOMLDecodeError as exc:
        return web.json_response({"error": f"TOML parse error: {exc}"}, status=400)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response(
        {
            "success": True,
            "message": "Saved",
            "warning": None if validation_ok else validation_msg,
        }
    )


@routes.post("/api/v1/management/config/sync-template")
@routes.post("/api/config/sync-template")
async def sync_config_template_handler(request: web.Request) -> Response:
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    prune = request.query.get("prune") == "true"
    write = request.query.get("write", "true").lower() != "false"

    async def sync_and_reload() -> tuple[ConfigTemplateSyncResult, bool, str | None]:
        result = await asyncio.to_thread(sync_config_file, prune=prune, write=write)
        validation_ok = True
        validation_msg: str | None = None
        if write:
            get_config_manager().reload()
            validation_ok, validation_msg = validate_required_config()
        return result, validation_ok, validation_msg

    try:
        result, validation_ok, validation_msg = await async_io.run_cancellation_safe(
            sync_and_reload()
        )
        return web.json_response(
            {
                "success": True,
                "message": "Synced",
                "preview": not write,
                "added_paths": result.added_paths,
                "added_count": len(result.added_paths),
                "removed_paths": result.removed_paths,
                "removed_count": len(result.removed_paths),
                "warning": None if validation_ok else validation_msg,
            }
        )
    except FileNotFoundError as exc:
        return web.json_response({"success": False, "error": str(exc)}, status=404)
    except ValueError as exc:
        return web.json_response({"success": False, "error": str(exc)}, status=400)
    except Exception as exc:
        return web.json_response({"success": False, "error": str(exc)}, status=500)


# ---------------------------------------------------------------------------
# Config version history
# ---------------------------------------------------------------------------


@routes.get("/api/v1/management/config/history")
@routes.get("/api/config/history")
async def config_history_handler(request: web.Request) -> Response:
    """Return the list of config backups, newest first."""
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)

    def read_history() -> list[dict[str, object]]:
        with config_write_lock(CONFIG_PATH):
            if not _BACKUP_DIR.exists():
                return []
            backups: list[dict[str, object]] = []
            for f in reversed(_config_backups()):
                stat = f.stat()
                backups.append(
                    {"name": f.name, "size": stat.st_size, "mtime": stat.st_mtime}
                )
            return backups

    backups = await asyncio.to_thread(read_history)
    return web.json_response({"backups": backups})


@routes.post("/api/v1/management/config/history/restore")
@routes.post("/api/config/history/restore")
async def config_restore_handler(request: web.Request) -> Response:
    """Restore a config backup by name (auto-backs-up current config first)."""
    if not check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    name = str(data.get("name", ""))
    if not name or ".." in name or "/" in name or "\\" in name:
        return web.json_response({"error": "Invalid backup name"}, status=400)
    backup_path = (_BACKUP_DIR / name).resolve()
    if not str(backup_path).startswith(str(_BACKUP_DIR.resolve())):
        return web.json_response({"error": "Invalid backup name"}, status=400)

    def write_restore() -> None:
        with config_write_lock(CONFIG_PATH):
            content = backup_path.read_text(encoding="utf-8")
            valid, msg = validate_toml(content)
            if not valid:
                raise ValueError(f"Backup TOML invalid: {msg}")
            _backup_config()
            async_io.write_text_sync(CONFIG_PATH, content, use_lock=False)

    async def restore_and_reload() -> None:
        await asyncio.to_thread(write_restore)
        get_config_manager().reload()

    try:
        await async_io.run_cancellation_safe(restore_and_reload())
    except FileNotFoundError:
        return web.json_response({"error": "Backup not found"}, status=404)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response({"success": True, "message": "Restored"})
