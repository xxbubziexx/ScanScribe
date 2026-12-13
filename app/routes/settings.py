"""Settings routes."""
import asyncio
import csv
import io
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ..config import (
    get_settings,
    openrouter_api_key,
    openrouter_base_url,
    openrouter_model,
    reload_settings,
    save_config,
)
from ..database import get_db, get_events_db, get_logs_db
from ..models.log_entry import LogEntry
from ..models.user import User
from ..schemas.metadata import (
    FileMetadataConfig,
    MetadataConfigResponse,
    MetadataTestResponse,
    MetadataUiPolicyResponse,
)
from ..services.events_router_engine import OpenRouterRateLimitManager
from ..services.metadata_engine import (
    build_config_response,
    build_ui_policy_response,
    extract_file_metadata,
    extract_log_export_values,
    get_export_csv_field_items,
    get_metadata_config,
    reset_metadata_config,
    save_metadata_config,
    test_metadata_payload,
)
from ..services.retention import prune_empty_dirs, release_purge_lock, try_acquire_purge_lock
from ..services.task_manager import task_manager
from ..utils.audio_paths import NOT_SAVED, is_saved, normalize_stored, resolve_audio_file
from .auth import get_current_active_user, get_current_admin_user

router = APIRouter(prefix="/api/settings", tags=["settings"])
logger = logging.getLogger(__name__)


class ConfigContent(BaseModel):
    """Config file content."""
    content: str


@router.get("/config")
async def get_config_file(
    current_user: User = Depends(get_current_admin_user)
):
    """Get raw config.yml content."""
    settings = get_settings()
    
    try:
        def _read():
            with open(settings.config_path, 'r', encoding='utf-8') as f:
                return f.read()
        content = await asyncio.to_thread(_read)
        return {"content": content}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="config.yml not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {str(e)}")


@router.post("/config")
async def save_config_file(
    config: ConfigContent,
    restart: bool = False,
    current_user: User = Depends(get_current_admin_user)
):
    """Save raw config.yml content and optionally auto-restart application."""
    settings = get_settings()
    
    # Validate YAML syntax
    try:
        yaml.safe_load(config.content)
    except yaml.YAMLError as e:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid YAML syntax: {str(e)}"
        )
    
    # Capture previous OpenRouter routing parameters before overwriting config
    prev_or_cfg = getattr(settings.config, "openrouter", None) or getattr(
        settings.config, "incidents_ollama", None
    )
    prev_model = openrouter_model(prev_or_cfg)
    prev_base_url = openrouter_base_url(prev_or_cfg)
    prev_api_key = openrouter_api_key(prev_or_cfg)

    # Save to file
    try:
        def _write():
            with open(settings.config_path, 'w', encoding='utf-8') as f:
                f.write(config.content)
        await asyncio.to_thread(_write)
        
        # Reload settings
        reloaded = reload_settings()
        new_or_cfg = getattr(reloaded.config, "openrouter", None) or getattr(
            reloaded.config, "incidents_ollama", None
        )
        new_model = openrouter_model(new_or_cfg)
        new_base_url = openrouter_base_url(new_or_cfg)
        new_api_key = openrouter_api_key(new_or_cfg)

        if (
            prev_model != new_model
            or prev_base_url != new_base_url
            or prev_api_key != new_api_key
        ):
            if prev_model != new_model:
                logger.info(
                    "OpenRouter model changed in config (%s -> %s); resetting rate-limit cooldown.",
                    prev_model,
                    new_model,
                )
            else:
                logger.info(
                    "OpenRouter endpoint or credentials changed in config; resetting rate-limit cooldown."
                )
            OpenRouterRateLimitManager.reset()
        
        if restart:
            _trigger_application_restart(delay_seconds=0.5)
            return {
                "message": "Configuration saved successfully. ScanScribe is auto-restarting to apply settings...",
                "restarting": True,
            }

        return {"message": "Configuration saved successfully. Click 'Restart' to apply changes.", "restarting": False}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save config: {str(e)}")


def _trigger_application_restart(delay_seconds: float = 0.5) -> None:
    """Trigger application restart cleanly across Docker and native environments."""
    async def _do_restart():
        await asyncio.sleep(delay_seconds)
        is_docker = Path("/.dockerenv").exists()
        if is_docker:
            # Under Docker with restart: unless-stopped, SIGTERM terminates PID 1 so container restarts
            os.kill(os.getpid(), signal.SIGTERM)
        else:
            # Native environment (Windows / Linux): spawn detached CLI restart
            try:
                from ..server_control import _resolve_python_executable, DEFAULT_PORT
                settings = get_settings()
                port = getattr(settings, "port", DEFAULT_PORT) or DEFAULT_PORT
                py_exe = _resolve_python_executable()
                cmd = [py_exe, "-m", "app.cli", "restart", "--port", str(port), "--silent"]
                
                if sys.platform == "win32":
                    DETACHED = 0x00000008 | 0x00000200
                    subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=DETACHED,
                        close_fds=True,
                    )
                else:
                    subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                        close_fds=True,
                    )
            except Exception as ex:
                logger.warning("Spawning detached restart failed, falling back to SIGTERM: %s", ex)
                os.kill(os.getpid(), signal.SIGTERM)

    task_manager.spawn(_do_restart(), name="deferred-app-restart")


@router.post("/restart")
async def restart_application(
    current_user: User = Depends(get_current_admin_user)
):
    """Restart the application to apply config changes."""
    try:
        _trigger_application_restart(delay_seconds=0.5)
        return {"message": "Application restarting..."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to restart: {str(e)}")


def _compute_audio_stats(audio_dir: Path) -> dict:
    total_files = 0
    total_size = 0
    file_types = {}
    
    if audio_dir.exists():
        for file_path in audio_dir.rglob("*"):
            if file_path.is_file():
                total_files += 1
                size = file_path.stat().st_size
                total_size += size
                
                ext = file_path.suffix.lower()
                if ext not in file_types:
                    file_types[ext] = {"count": 0, "size": 0}
                file_types[ext]["count"] += 1
                file_types[ext]["size"] += size
    
    total_size_mb = total_size / (1024 * 1024)
    total_size_gb = total_size / (1024 * 1024 * 1024)
    
    return {
        "total_files": total_files,
        "total_size_bytes": total_size,
        "total_size_mb": round(total_size_mb, 2),
        "total_size_gb": round(total_size_gb, 2),
        "file_types": file_types,
        "directory": str(audio_dir)
    }


@router.get("/audio-storage/stats")
async def get_audio_storage_stats(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """Get audio storage statistics asynchronously."""
    settings = get_settings()
    audio_dir = settings.output_dir
    
    try:
        stats = await asyncio.to_thread(_compute_audio_stats, audio_dir)
        return stats
    except Exception as e:
        logger.error(f"Error getting audio storage stats: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to get stats: {str(e)}")


def _purge_disk_files(audio_dir: Path) -> Tuple[int, int, List[str], Set[Path], int]:
    deleted_count = 0
    deleted_size = 0
    errors: List[str] = []
    failed_paths: Set[Path] = set()

    if audio_dir.exists():
        for file_path in audio_dir.rglob("*"):
            if file_path.is_file():
                try:
                    size = file_path.stat().st_size
                    file_path.unlink()
                    deleted_count += 1
                    deleted_size += size
                except FileNotFoundError:
                    continue
                except Exception as e:
                    failed_paths.add(file_path.resolve())
                    errors.append(f"{file_path.name}: {str(e)}")

    empty_dirs_removed = prune_empty_dirs(audio_dir)
    return deleted_count, deleted_size, errors, failed_paths, empty_dirs_removed


@router.post("/audio-storage/purge")
async def purge_audio_storage(
    current_user: User = Depends(get_current_admin_user),
    db: Session = Depends(get_logs_db)
):
    """Purge all saved audio files."""
    if not try_acquire_purge_lock():
        raise HTTPException(status_code=409, detail="Another purge is already in progress")

    settings = get_settings()
    audio_dir = settings.output_dir

    try:
        (
            deleted_count,
            deleted_size,
            errors,
            failed_paths,
            empty_dirs_removed,
        ) = await asyncio.to_thread(_purge_disk_files, audio_dir)

        # Only blank audio_path on rows whose file was actually unlinked (or already gone)
        def _update_db():
            if not failed_paths:
                updated = (
                    db.query(LogEntry)
                    .filter(LogEntry.audio_path != NOT_SAVED)
                    .update({"audio_path": NOT_SAVED}, synchronize_session=False)
                )
            else:
                updated = 0
                for row in db.query(LogEntry).filter(LogEntry.audio_path != NOT_SAVED).all():
                    resolved = resolve_audio_file(row.audio_path, audio_dir)
                    if resolved is not None and resolved.resolve() in failed_paths:
                        continue
                    row.audio_path = NOT_SAVED
                    updated += 1
            db.commit()
            return updated

        updated = await asyncio.to_thread(_update_db)

        logger.info(
            "Purged %d audio files (%.2f MB), pruned %d empty dirs, failed=%d",
            deleted_count,
            deleted_size / (1024 * 1024),
            empty_dirs_removed,
            len(failed_paths),
        )

        return {
            "success": True,
            "deleted_files": deleted_count,
            "deleted_size_mb": round(deleted_size / (1024 * 1024), 2),
            "database_updated": updated,
            "empty_dirs_removed": empty_dirs_removed,
            "errors": errors,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error purging audio storage: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to purge: {str(e)}")
    finally:
        release_purge_lock()


def _build_audio_zip_metadata_index(
    db: Session,
) -> Tuple[Dict[str, List[Any]], Dict[str, List[Any]], List[str]]:
    """Build relative-path and unambiguous-basename metadata lookup maps for audio storage ZIPs."""
    export_fields = get_export_csv_field_items(get_metadata_config(db))
    export_keys = [f.key for f in export_fields]
    logs = (
        db.query(LogEntry)
        .filter(LogEntry.is_deleted.is_not(True))
        .order_by(LogEntry.id.asc())
        .all()
    )
    by_rel: Dict[str, List[Any]] = {}
    name_candidates: Dict[str, List[List[Any]]] = {}
    for log in logs:
        if not is_saved(log.audio_path):
            continue
        rel_posix = normalize_stored(log.audio_path)
        if not rel_posix:
            continue
        row_vals: List[Any] = [
            log.id,
            log.timestamp.isoformat() if log.timestamp else "",
            log.log_date or "",
            log.talkgroup or "",
            log.filename or "",
            log.duration if log.duration is not None else "",
            log.file_size if log.file_size is not None else "",
            log.confidence if log.confidence is not None else "",
            bool(log.is_reviewed),
            log.transcript or "",
            log.corrected_transcript or "",
        ] + extract_log_export_values(log, export_fields)
        by_rel[rel_posix] = row_vals
        name_candidates.setdefault(Path(rel_posix).name, []).append(row_vals)

    unique_by_name = {
        name: rows[0] for name, rows in name_candidates.items() if len(rows) == 1
    }
    return by_rel, unique_by_name, export_keys


def _build_audio_zip(
    audio_dir: Path,
    zip_path: str,
    by_rel: Optional[Dict[str, List[Any]]] = None,
    by_name: Optional[Dict[str, List[Any]]] = None,
    export_keys: Optional[List[str]] = None,
) -> int:
    extra_keys = list(export_keys or [])
    rel_map = by_rel or {}
    name_map = by_name or {}
    csv_rows: List[List[Any]] = []
    file_count = 0

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        if audio_dir.exists():
            for file_path in sorted(audio_dir.rglob("*")):
                if file_path.is_file():
                    arcname = file_path.relative_to(audio_dir).as_posix()
                    zipf.write(file_path, arcname)
                    file_count += 1
                    matched = rel_map.get(arcname) or name_map.get(file_path.name)
                    if matched is not None:
                        csv_rows.append([arcname] + matched)
                    else:
                        csv_rows.append(
                            [
                                arcname,
                                "",
                                "",
                                "",
                                "",
                                file_path.name,
                                "",
                                file_path.stat().st_size,
                                "",
                                "",
                                "",
                                "",
                            ]
                            + [""] * len(extra_keys)
                        )

        if file_count > 0:
            csv_buf = io.StringIO()
            writer = csv.writer(csv_buf)
            writer.writerow(
                [
                    "audio_file",
                    "id",
                    "timestamp",
                    "log_date",
                    "talkgroup",
                    "filename",
                    "duration_seconds",
                    "file_size_bytes",
                    "confidence",
                    "is_reviewed",
                    "transcript",
                    "corrected_transcript",
                ]
                + extra_keys
            )
            writer.writerows(csv_rows)
            zipf.writestr("metadata.csv", csv_buf.getvalue().encode("utf-8"))

    return file_count


@router.get("/audio-storage/download-zip")
def download_audio_zip(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db),
):
    """Download all saved audio files as a ZIP archive with metadata.csv."""
    settings = get_settings()
    audio_dir = Path(settings.output_dir)

    try:
        temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
        temp_zip.close()

        by_rel, by_name, export_keys = _build_audio_zip_metadata_index(db)
        file_count = _build_audio_zip(
            audio_dir,
            temp_zip.name,
            by_rel=by_rel,
            by_name=by_name,
            export_keys=export_keys,
        )

        if file_count == 0:
            if os.path.exists(temp_zip.name):
                os.unlink(temp_zip.name)
            raise HTTPException(status_code=404, detail="No audio files to download")

        logger.info(f"Created ZIP archive with {file_count} audio files for {current_user.username}")

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"scanscribe_audio_{timestamp}.zip"
        cleanup = BackgroundTask(os.unlink, temp_zip.name)

        return FileResponse(
            temp_zip.name,
            media_type="application/zip",
            filename=filename,
            background=cleanup,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating ZIP archive: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to create ZIP: {str(e)}")


_MAX_TEST_UPLOAD_BYTES = 25 * 1024 * 1024


@router.get("/metadata", response_model=MetadataConfigResponse)
async def get_file_metadata_config(
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> MetadataConfigResponse:
    """Return active File Metadata & Unit ID extraction config, catalog, and placeholder palettes."""
    cfg = await asyncio.to_thread(get_metadata_config, events_db)
    return build_config_response(cfg)


@router.get("/metadata/ui-policy", response_model=MetadataUiPolicyResponse)
async def get_file_metadata_ui_policy(
    current_user: User = Depends(get_current_active_user),
    events_db: Session = Depends(get_events_db),
) -> MetadataUiPolicyResponse:
    """Return UI/CSV display policy for metadata fields cleanly to all authenticated views."""
    cfg = await asyncio.to_thread(get_metadata_config, events_db)
    return build_ui_policy_response(cfg)


@router.put("/metadata", response_model=MetadataConfigResponse)
async def update_file_metadata_config(
    payload: FileMetadataConfig,
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> MetadataConfigResponse:
    """Persist File Metadata config in system_settings and hot-reload without restarting Whisper."""
    saved = await asyncio.to_thread(save_metadata_config, events_db, payload)
    logger.info("Saved file_metadata_config (%d profiles) by admin=%s", len(saved.profiles), current_user.username)
    return build_config_response(saved)


@router.post("/metadata/reset", response_model=MetadataConfigResponse)
async def reset_file_metadata_config(
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> MetadataConfigResponse:
    """Reset File Metadata config back to factory defaults."""
    saved = await asyncio.to_thread(reset_metadata_config, events_db)
    logger.info("Reset file_metadata_config to defaults by admin=%s", current_user.username)
    return build_config_response(saved)


@router.post("/metadata/test", response_model=MetadataTestResponse)
async def test_file_metadata_extraction(
    filename: Optional[str] = Form(None),
    config_json: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> MetadataTestResponse:
    """Live sample tester: inspect raw sources, matched profile, and DB record preview without writing."""
    draft_cfg: Optional[FileMetadataConfig] = None
    if config_json and config_json.strip():
        try:
            draft_cfg = FileMetadataConfig.model_validate(json.loads(config_json))
        except (ValueError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"Invalid draft metadata config: {exc}")
    else:
        draft_cfg = await asyncio.to_thread(get_metadata_config, events_db)

    raw_bytes: Optional[bytes] = None
    sample_name = (filename or "").strip()
    if file is not None:
        raw_bytes = await file.read(_MAX_TEST_UPLOAD_BYTES + 1)
        if len(raw_bytes) > _MAX_TEST_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Sample audio file exceeds 25 MB limit")
        if not sample_name:
            sample_name = Path(file.filename or "sample.wav").name

    if not sample_name:
        raise HTTPException(status_code=422, detail="Provide either a sample audio file or a filename string")

    def _run_test() -> MetadataTestResponse:
        tmp_path: Optional[str] = None
        try:
            if raw_bytes is not None:
                suffix = Path(sample_name).suffix or ".wav"
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                    tmp.write(raw_bytes)
                    tmp_path = tmp.name
            res = extract_file_metadata(
                tmp_path,
                sample_name,
                config=draft_cfg,
                audio_bytes=raw_bytes,
            )
            return test_metadata_payload(res)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError as exc:
                    logger.debug("Temp metadata sample cleanup failed for %s: %s", tmp_path, exc)

    return await asyncio.to_thread(_run_test)

