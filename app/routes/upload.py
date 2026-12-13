"""Upload routes for client file transfers."""
import asyncio
import os
import logging
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Form, Request
from sqlalchemy.orm import Session

from .. import __version__
from ..database import get_db
from ..models.user import User
from .auth import get_current_active_user
from ..config import get_settings
from ..services.websocket import websocket_manager
from ..schemas.upload import UploadAudioResponse, UploadStatusResponse
from ..utils.audio_paths import sanitize_audio_filename

router = APIRouter(prefix="/api/upload", tags=["upload"])
logger = logging.getLogger(__name__)


@router.post("/audio", response_model=UploadAudioResponse)
async def upload_audio(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
) -> UploadAudioResponse:
    """Upload audio file to ingest directory without blocking event loop on disk I/O."""
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    
    # Log client connection (automatically goes to console, file, and WebSocket)
    logger.info(f"📤 Client upload: {current_user.username} @ {client_ip}")

    raw_filename = (file.filename or "").strip()
    if not raw_filename:
        logger.warning(f"❌ Missing filename from {current_user.username}")
        raise HTTPException(status_code=400, detail="Missing filename")

    sanitize_names = bool(
        getattr(settings.config.storage, "sanitize_audio_filenames", True)
    )
    safe_filename = sanitize_audio_filename(raw_filename, strict=sanitize_names)
    if not safe_filename:
        logger.warning(f"❌ Invalid filename from {current_user.username}: {raw_filename!r}")
        raise HTTPException(status_code=400, detail="Invalid filename")

    # Validate file extension
    allowed_extensions = settings.config.watchdog_client.extensions
    file_ext = Path(safe_filename).suffix.lower()

    if file_ext not in allowed_extensions:
        logger.warning(f"❌ Invalid file type from {current_user.username}: {raw_filename}")
        raise HTTPException(
            status_code=400,
            detail=f"Invalid file type. Allowed: {', '.join(allowed_extensions)}"
        )

    # Save directly to queue (client already handled stability)
    try:
        queue_dir = settings.ingest_dir / "queue"
        queue_dir.mkdir(parents=True, exist_ok=True)
        resolved_queue_dir = queue_dir.resolve()

        queue_path = queue_dir / safe_filename
        try:
            queue_path.resolve().relative_to(resolved_queue_dir)
        except ValueError:
            logger.warning(f"❌ Path traversal blocked from {current_user.username}: {raw_filename!r}")
            raise HTTPException(status_code=400, detail="Invalid filename path")

        # Handle duplicate filenames
        counter = 1
        original_stem = Path(safe_filename).stem
        while queue_path.exists():
            queue_path = queue_dir / f"{original_stem}_{counter}{file_ext}"
            counter += 1

        try:
            queue_path.resolve().relative_to(resolved_queue_dir)
        except ValueError:
            logger.warning(f"❌ Path traversal blocked from {current_user.username}: {raw_filename!r}")
            raise HTTPException(status_code=400, detail="Invalid filename path")

        # Read uploaded bytes and publish atomically: write to a temp name in
        # the queue directory, then os.replace() it into place. The queue
        # processor therefore only ever sees a complete file, so a mid-write
        # read is impossible. The ".part" suffix cannot match the audio
        # extension filter, so a stray temp file is never picked up as a
        # transmission.
        content = await file.read()
        tmp_path = queue_path.with_name(f".{queue_path.name}.part")
        try:
            await asyncio.to_thread(tmp_path.write_bytes, content)
            await asyncio.to_thread(os.replace, str(tmp_path), str(queue_path))
        except OSError as e:
            logger.error(f"❌ Upload write failed for {safe_filename}: {e}")
            try:
                await asyncio.to_thread(tmp_path.unlink)
            except OSError as cleanup_err:
                logger.debug("Temp upload cleanup failed for %s: %s", tmp_path, cleanup_err)
            raise

        file_size_mb = len(content) / (1024 * 1024)

        logger.info(f"✅ Uploaded: {queue_path.name} ({file_size_mb:.2f} MB) from {current_user.username} @ {client_ip}")

        return UploadAudioResponse(
            message="File uploaded successfully",
            filename=queue_path.name,
            size_mb=round(file_size_mb, 2),
            path=str(queue_path)
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Upload failed from {current_user.username} @ {client_ip}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


@router.get("/status", response_model=UploadStatusResponse)
async def upload_status(
    request: Request,
    current_user: User = Depends(get_current_active_user)
) -> UploadStatusResponse:
    """Get upload endpoint status."""
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    
    logger.info(f"🔌 Client connected: {current_user.username} @ {client_ip}")
    await websocket_manager.send_log(
        f"🔌 Client connected: {current_user.username} @ {client_ip}",
        level="info"
    )
    
    return UploadStatusResponse(
        online=True,
        ingest_directory=str(settings.ingest_dir),
        allowed_extensions=settings.config.watchdog_client.extensions,
        server_version=__version__
    )

