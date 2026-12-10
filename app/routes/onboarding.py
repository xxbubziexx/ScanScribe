"""First-run onboarding wizard and Scanner_Controller integration routes."""
import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

try:
    import torch
except ImportError:
    torch = None  # type: ignore[assignment]

from ..config import (
    get_settings,
    openrouter_api_key,
    openrouter_model,
    reload_settings,
)
from ..database import get_db, get_events_db
from ..models.event import SystemSetting
from ..models.user import User
from ..schemas.onboarding import (
    HardwareSummary,
    NerModelOption,
    OnboardingApplyRequest,
    OnboardingApplyResponse,
    OnboardingDetailsResponse,
    OnboardingStatusResponse,
    ScannerControllerConfigureRequest,
    ScannerControllerUrlRequest,
    WhisperModelOption,
)
from ..services.events_router_engine import OpenRouterRateLimitManager
from ..services.events_worker import (
    ensure_ner_model_loaded,
    is_events_pipeline_active,
    warn_if_no_monitors_configured,
)
from ..services.metadata_engine import get_metadata_config, save_metadata_config
from ..services.queue_processor import get_processor
from ..services.task_manager import task_manager
from ..services.watcher import get_watcher_service
from .auth import MIN_PASSWORD_LENGTH, get_current_admin_user
from .settings import _trigger_application_restart

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])
logger = logging.getLogger(__name__)

ONBOARDING_SETTING_KEY = "onboarding_completed"

WHISPER_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "scanscribe-public-safety-radio-v1.0.0",
        "repo_id": "xxbubziexx/scanscribe-public-safety-radio-v1.0.0",
        "label": "ScanScribe Public Safety Radio v1.0.0",
        "description": "Fine-tuned on public safety scanner audio, unit callsigns, and 10-codes.",
        "recommended": True,
    },
    {
        "id": "whisper-small.en-police-radio",
        "repo_id": "sepiaapps/whisper-small.en-police-radio",
        "label": "Police Radio English (Fine-Tune)",
        "description": "Community police-radio Whisper small.en checkpoint.",
        "recommended": False,
    },
    {
        "id": "whisper-small.en",
        "repo_id": "openai/whisper-small.en",
        "label": "OpenAI Whisper Small (English)",
        "description": "General-purpose English Whisper Small baseline.",
        "recommended": False,
    },
]

NER_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "incident_NER_public-safety_v1.0.0",
        "repo_id": "xxbubziexx/incident_NER_public-safety_v1.0.0",
        "local_path": "./models/incident_NER_public-safety_v1.0.0",
        "label": "Incident NER Public Safety v1.0.0 (ModernBERT)",
        "description": "Multi-task ModernBERT extractor for entities, confidence scoring, and call classification.",
        "recommended": True,
        "legacy": False,
    },
    {
        "id": "incident_ner_v1",
        "repo_id": "xxbubziexx/incident_ner_v1",
        "local_path": "./models/incident_ner_v1",
        "label": "Incident NER v1 (Legacy BERT)",
        "description": "Original BERT token-classification checkpoint for lightweight CPU deployments.",
        "recommended": False,
        "legacy": True,
    },
]


def _get_onboarding_state(db: Session) -> Optional[Dict[str, Any]]:
    row = db.query(SystemSetting).filter(SystemSetting.key == ONBOARDING_SETTING_KEY).first()
    if not row or not row.value:
        return None
    try:
        parsed = json.loads(row.value)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError) as exc:
        logger.debug("Invalid onboarding_completed JSON in system_settings: %s", exc)
        return None


def _save_onboarding_state(db: Session, payload: Dict[str, Any]) -> None:
    encoded = json.dumps(payload)
    row = db.query(SystemSetting).filter(SystemSetting.key == ONBOARDING_SETTING_KEY).first()
    if not row:
        row = SystemSetting(key=ONBOARDING_SETTING_KEY, value=encoded)
        db.add(row)
    else:
        row.value = encoded
        row.updated_at = datetime.now(timezone.utc)
    db.commit()


def _validate_controller_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scanner_Controller URL must be a valid http:// or https:// address",
        )
    return cleaned


def _is_model_dir_populated(models_dir: Path, folder_name: str) -> bool:
    for candidate in (models_dir / folder_name, Path("models") / folder_name):
        try:
            if candidate.is_dir() and any(candidate.iterdir()):
                return True
        except OSError:
            continue
    return False


def _detect_hardware() -> HardwareSummary:
    cpu_count = os.cpu_count() or 4
    recommended_workers = max(2, min(8, cpu_count))
    cuda_available = False
    gpu_name: Optional[str] = None
    if torch is not None:
        try:
            cuda_mod = getattr(torch, "cuda", None)
            if cuda_mod is not None and cuda_mod.is_available() is True:
                cuda_available = True
                raw_name = cuda_mod.get_device_name(0)
                if isinstance(raw_name, str) and raw_name.strip():
                    gpu_name = raw_name.strip()
        except Exception as exc:
            logger.debug("CUDA hardware probe failed cleanly: %s", exc)
            cuda_available = False
            gpu_name = None

    return HardwareSummary(
        cuda_available=cuda_available,
        gpu_name=gpu_name,
        cpu_count=cpu_count,
        recommended_device="cuda" if cuda_available else "cpu",
        recommended_workers=recommended_workers,
    )


def is_onboarding_pending(db: Session) -> bool:
    """Return True when the station is unclaimed or onboarding has not completed yet."""
    if db.query(User).count() == 0:
        return True
    state = _get_onboarding_state(db)
    if state is not None:
        return not bool(state.get("completed", True))
    return False


async def _activate_deferred_runtime() -> None:
    """Start deferred Whisper queue processor, NER model, and file watcher once onboarding finishes."""
    try:
        qp = get_processor()
        if not qp.running:
            qp.refresh_from_settings()
            await qp.start()

        pipe_cfg = getattr(get_settings().config, "events_pipeline", None)
        if is_events_pipeline_active(pipe_cfg):
            await asyncio.to_thread(ensure_ner_model_loaded)
            await asyncio.to_thread(warn_if_no_monitors_configured)

        watcher = get_watcher_service()
        if not getattr(watcher, "running", False):
            await watcher.start()

        logger.info("Deferred runtime services activated after onboarding.")
    except Exception as exc:
        logger.exception("Failed activating deferred runtime after onboarding: %s", exc)


@router.get("/status", response_model=OnboardingStatusResponse)
def onboarding_status(db: Session = Depends(get_db)) -> OnboardingStatusResponse:
    """Report whether the station is claimed and whether first-run onboarding is needed."""
    claimed = db.query(User).count() > 0
    settings = get_settings()
    auth_cfg = getattr(settings.config, "auth", None)
    allow_public = bool(getattr(auth_cfg, "allow_public_registration", False))

    pending = is_onboarding_pending(db)
    return OnboardingStatusResponse(
        claimed=claimed,
        completed=not pending,
        needs_onboarding=pending,
        min_password_length=MIN_PASSWORD_LENGTH,
        allow_public_registration=allow_public,
    )


@router.get("/details", response_model=OnboardingDetailsResponse)
def onboarding_details(
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> OnboardingDetailsResponse:
    """Return paths, detected hardware, model catalogs, and current settings for onboarding."""
    settings = get_settings()
    cfg = settings.config
    models_dir = Path(cfg.model.path)
    hw = _detect_hardware()

    whisper_catalog = [
        WhisperModelOption(
            **item,
            installed_locally=_is_model_dir_populated(models_dir, item["id"]),
        )
        for item in WHISPER_CATALOG
    ]
    ner_catalog = [
        NerModelOption(
            **item,
            installed_locally=_is_model_dir_populated(models_dir, item["id"]),
        )
        for item in NER_CATALOG
    ]

    or_cfg = getattr(cfg, "openrouter", None) or getattr(cfg, "incidents_ollama", None)
    events_cfg = getattr(cfg, "events_pipeline", None)
    storage_cfg = getattr(cfg, "storage", None)
    auth_cfg = getattr(cfg, "auth", None)

    if getattr(events_cfg, "enabled", False):
        pipeline_mode = "full"
    elif getattr(events_cfg, "ner_only", False):
        pipeline_mode = "ner_only"
    else:
        pipeline_mode = "transcription_only"

    meta_cfg = get_metadata_config(events_db)
    saved_state = _get_onboarding_state(events_db) or {}

    return OnboardingDetailsResponse(
        ingest_dir=str(settings.ingest_dir),
        output_dir=str(settings.output_dir),
        models_dir=str(models_dir),
        config_path=str(settings.config_path),
        hardware=hw,
        whisper_catalog=whisper_catalog,
        ner_catalog=ner_catalog,
        current_config={
            "whisper_model": cfg.model.name,
            "device": cfg.model.device,
            "workers": cfg.model.workers,
            "pipeline_mode": pipeline_mode,
            "ner_model_path": getattr(events_cfg, "ner_model_path", "./models/incident_NER_public-safety_v1.0.0"),
            "openrouter_model": openrouter_model(or_cfg),
            "openrouter_key_configured": bool(openrouter_api_key(or_cfg)),
            "retention_days": int(getattr(storage_cfg, "retention_days", 30)),
            "allow_public_registration": bool(getattr(auth_cfg, "allow_public_registration", False)),
        },
        metadata_profiles=[
            {
                "id": p.id,
                "name": p.name,
                "enabled": p.enabled,
                "builtin": p.builtin,
                "match_mode": p.match_mode,
                "sources": list(p.sources),
                "filename_template": p.filename_template,
                "talkgroup_template": p.talkgroup_template,
            }
            for p in meta_cfg.profiles
        ],
        saved_onboarding=saved_state,
    )


@router.post("/scanner-controller/probe")
async def probe_scanner_controller(
    payload: ScannerControllerUrlRequest,
    current_user: User = Depends(get_current_admin_user),
) -> Dict[str, Any]:
    """Probe Scanner_Controller /api/health and /api/config without blocking the event loop."""
    base_url = _validate_controller_url(payload.base_url)
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            health_resp, cfg_resp = await asyncio.gather(
                client.get(f"{base_url}/api/health"),
                client.get(f"{base_url}/api/config"),
            )
            health_resp.raise_for_status()
            cfg_resp.raise_for_status()
            return {
                "reachable": True,
                "base_url": base_url,
                "health": health_resp.json(),
                "config": cfg_resp.json(),
                "error": None,
            }
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "reachable": False,
            "base_url": base_url,
            "health": None,
            "config": None,
            "error": str(exc),
        }


@router.post("/scanner-controller/discover")
async def discover_scanner_controller(
    payload: ScannerControllerUrlRequest,
    current_user: User = Depends(get_current_admin_user),
) -> Dict[str, Any]:
    """Query Scanner_Controller serial ports, LAN scanners, audio input devices, and model catalog."""
    base_url = _validate_controller_url(payload.base_url)
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            ports_r, lan_r, audio_r, models_r = await asyncio.gather(
                client.get(f"{base_url}/api/ports/detect"),
                client.get(f"{base_url}/api/scanners/discover_lan"),
                client.get(f"{base_url}/api/audio/devices"),
                client.get(f"{base_url}/api/models/catalog"),
            )
            ports_r.raise_for_status()
            lan_r.raise_for_status()
            audio_r.raise_for_status()
            models_r.raise_for_status()
            return {
                "reachable": True,
                "base_url": base_url,
                "ports": ports_r.json().get("ports", []),
                "lan_scanners": lan_r.json().get("scanners", []),
                "audio_devices": audio_r.json().get("devices", []),
                "models_catalog": models_r.json().get("models", []),
                "error": None,
            }
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "reachable": False,
            "base_url": base_url,
            "ports": [],
            "lan_scanners": [],
            "audio_devices": [],
            "models_catalog": [],
            "error": str(exc),
        }


@router.post("/scanner-controller/configure")
async def configure_scanner_controller(
    payload: ScannerControllerConfigureRequest,
    current_user: User = Depends(get_current_admin_user),
) -> Dict[str, Any]:
    """Merge scanner/feeder settings into Scanner_Controller and optionally trigger a test recording."""
    base_url = _validate_controller_url(payload.base_url)
    settings = get_settings()

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            cfg_resp = await client.get(f"{base_url}/api/config")
            cfg_resp.raise_for_status()
            sc_cfg = cfg_resp.json()
            if not isinstance(sc_cfg, dict):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Scanner_Controller returned an invalid configuration payload",
                )

            if payload.scanner_a and isinstance(sc_cfg.get("scanner_a"), dict):
                sc_cfg["scanner_a"].update(payload.scanner_a)

            feeder = sc_cfg.get("feeder") if isinstance(sc_cfg.get("feeder"), dict) else {}
            if payload.auto_link_ingest:
                feeder["enable_feeder"] = True
                feeder["feeder_mode"] = "DIRECTORY_DROP"
                feeder["inbox_directory"] = str(settings.ingest_dir)
                feeder["enable_proscan_tags"] = True
            if payload.feeder:
                feeder.update(payload.feeder)
            sc_cfg["feeder"] = feeder

            update_resp = await client.post(f"{base_url}/api/config", json=sc_cfg)
            update_resp.raise_for_status()
            updated_body = update_resp.json()

            test_dispatch_result = None
            if payload.test_dispatch:
                test_resp = await client.post(
                    f"{base_url}/api/feeder/dispatch_test",
                    json={"scanner_id": "scanner_a"},
                )
                test_resp.raise_for_status()
                test_dispatch_result = test_resp.json()

            return {
                "ok": True,
                "config": updated_body.get("config", sc_cfg),
                "test_dispatch_result": test_dispatch_result,
                "error": None,
            }
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed configuring Scanner_Controller: {exc}",
        ) from exc


def _prioritize_profile(profiles: List[Any], target_id: str) -> List[Any]:
    chosen = [p for p in profiles if p.id == target_id]
    others = [p for p in profiles if p.id != target_id]
    for p in chosen:
        p.enabled = True
    return chosen + others


@router.post("/apply", response_model=OnboardingApplyResponse)
async def apply_onboarding(
    payload: OnboardingApplyRequest,
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> OnboardingApplyResponse:
    """Persist onboarding settings to config.yml, metadata profiles, and system_settings."""
    settings = get_settings()
    config_path = Path(settings.config_path)

    prev_cfg = settings.config
    prev_model = prev_cfg.model.name
    prev_device = prev_cfg.model.device
    prev_ner_path = getattr(prev_cfg.events_pipeline, "ner_model_path", "")
    prev_or_cfg = getattr(prev_cfg, "openrouter", None) or getattr(prev_cfg, "incidents_ollama", None)
    prev_or_model = openrouter_model(prev_or_cfg)
    prev_or_key = openrouter_api_key(prev_or_cfg)

    def _read_yaml() -> Dict[str, Any]:
        if not config_path.is_file():
            return {}
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}

    cfg_dict = await asyncio.to_thread(_read_yaml)

    auth_sec = cfg_dict.get("auth") if isinstance(cfg_dict.get("auth"), dict) else {}
    auth_sec["allow_public_registration"] = bool(payload.allow_public_registration)
    cfg_dict["auth"] = auth_sec

    model_sec = cfg_dict.get("model") if isinstance(cfg_dict.get("model"), dict) else {}
    model_sec["name"] = payload.whisper_model.strip() or "scanscribe-public-safety-radio-v1.0.0"
    model_sec.setdefault("path", str(prev_cfg.model.path))
    model_sec["device"] = payload.device
    model_sec["workers"] = int(payload.workers)
    cfg_dict["model"] = model_sec

    ep_sec = (
        cfg_dict.get("events_pipeline")
        if isinstance(cfg_dict.get("events_pipeline"), dict)
        else {}
    )
    if payload.pipeline_mode == "full":
        ep_sec["enabled"] = True
        ep_sec["ner_only"] = False
    elif payload.pipeline_mode == "ner_only":
        ep_sec["enabled"] = False
        ep_sec["ner_only"] = True
    else:
        ep_sec["enabled"] = False
        ep_sec["ner_only"] = False

    if payload.ner_model_path and payload.ner_model_path.strip():
        ep_sec["ner_model_path"] = payload.ner_model_path.strip()
    elif payload.pipeline_mode in ("full", "ner_only") and not ep_sec.get("ner_model_path"):
        ep_sec["ner_model_path"] = "./models/incident_NER_public-safety_v1.0.0"
    cfg_dict["events_pipeline"] = ep_sec

    or_sec = cfg_dict.get("openrouter") if isinstance(cfg_dict.get("openrouter"), dict) else {}
    if payload.openrouter_model and payload.openrouter_model.strip():
        or_sec["model_name"] = payload.openrouter_model.strip()
    if payload.openrouter_api_key is not None and payload.openrouter_api_key.strip():
        or_sec["api_key"] = payload.openrouter_api_key.strip()
    if or_sec:
        cfg_dict["openrouter"] = or_sec

    if payload.retention_days is not None:
        st_sec = cfg_dict.get("storage") if isinstance(cfg_dict.get("storage"), dict) else {}
        st_sec["retention_days"] = int(payload.retention_days)
        cfg_dict["storage"] = st_sec

    def _write_yaml() -> None:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(config_path, "w", encoding="utf-8") as fh:
            yaml.safe_dump(cfg_dict, fh, default_flow_style=False, sort_keys=False)

    await asyncio.to_thread(_write_yaml)
    reloaded = reload_settings()

    new_cfg = reloaded.config
    new_or_cfg = getattr(new_cfg, "openrouter", None) or getattr(new_cfg, "incidents_ollama", None)
    if openrouter_model(new_or_cfg) != prev_or_model or openrouter_api_key(new_or_cfg) != prev_or_key:
        OpenRouterRateLimitManager.reset()

    # Align metadata profile order with selected radio source
    meta_cfg = get_metadata_config(events_db)
    if payload.source_mode in ("scanner_controller", "proscan_uniden"):
        meta_cfg.profiles = _prioritize_profile(meta_cfg.profiles, "proscan_uniden")
    elif payload.source_mode == "sdrtrunk":
        meta_cfg.profiles = _prioritize_profile(meta_cfg.profiles, "sdrtrunk")
    elif payload.source_mode == "custom":
        for profile in meta_cfg.profiles:
            if profile.id == "generic_fallback":
                if payload.custom_filename_template is not None:
                    profile.filename_template = payload.custom_filename_template.strip()
                if payload.custom_title_template is not None:
                    profile.talkgroup_template = payload.custom_title_template.strip()
        meta_cfg.profiles = _prioritize_profile(meta_cfg.profiles, "generic_fallback")
    save_metadata_config(events_db, meta_cfg)

    _save_onboarding_state(
        events_db,
        {
            "completed": True,
            "skipped": False,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "source_mode": payload.source_mode,
            "scanner_controller_url": (payload.scanner_controller_url or "").strip() or None,
        },
    )

    runtime_deferred = not get_processor().running

    restart_reasons: List[str] = []
    if not runtime_deferred:
        if new_cfg.model.name != prev_model:
            restart_reasons.append(f"Whisper model changed ({prev_model} -> {new_cfg.model.name})")
        if new_cfg.model.device != prev_device:
            restart_reasons.append(f"Compute device changed ({prev_device} -> {new_cfg.model.device})")
        new_ner_path = getattr(new_cfg.events_pipeline, "ner_model_path", "")
        if payload.pipeline_mode in ("full", "ner_only") and new_ner_path != prev_ner_path:
            restart_reasons.append(f"NER model changed ({prev_ner_path} -> {new_ner_path})")

    requires_restart = len(restart_reasons) > 0
    restarting = False
    if runtime_deferred:
        task_manager.spawn(_activate_deferred_runtime(), name="onboarding-activate-runtime")
    elif payload.restart_if_needed and requires_restart:
        _trigger_application_restart(delay_seconds=0.5)
        restarting = True

    logger.info(
        "Onboarding configuration applied by %s (source=%s, pipeline=%s, deferred_start=%s, restart_needed=%s)",
        current_user.username,
        payload.source_mode,
        payload.pipeline_mode,
        runtime_deferred,
        requires_restart,
    )

    return OnboardingApplyResponse(
        ok=True,
        requires_restart=requires_restart,
        restart_reasons=restart_reasons,
        restarting=restarting,
        message=(
            "Setup saved. Loading configured models and starting station workers..."
            if runtime_deferred
            else (
                "Setup saved. Restarting ScanScribe to load updated models..."
                if restarting
                else "Setup saved successfully."
            )
        ),
    )


@router.post("/skip")
async def skip_onboarding(
    current_user: User = Depends(get_current_admin_user),
    events_db: Session = Depends(get_events_db),
) -> Dict[str, Any]:
    """Mark first-run onboarding as skipped/completed without modifying config.yml."""
    _save_onboarding_state(
        events_db,
        {
            "completed": True,
            "skipped": True,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    if not get_processor().running:
        task_manager.spawn(_activate_deferred_runtime(), name="onboarding-activate-runtime")
    logger.info("Onboarding skipped by %s", current_user.username)
    return {"ok": True}
