"""Pydantic v2 schemas for first-run station onboarding and Scanner_Controller setup."""
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class OnboardingStatusResponse(BaseModel):
    """Public/authenticated onboarding state returned by GET /api/onboarding/status."""

    claimed: bool
    completed: bool
    needs_onboarding: bool
    min_password_length: int
    allow_public_registration: bool


class WhisperModelOption(BaseModel):
    """Canonical Whisper ASR model option."""

    id: str
    repo_id: str
    label: str
    description: str
    recommended: bool = False
    installed_locally: bool = False


class NerModelOption(BaseModel):
    """Canonical public safety NER model option."""

    id: str
    repo_id: str
    local_path: str
    label: str
    description: str
    recommended: bool = False
    legacy: bool = False
    installed_locally: bool = False


class HardwareSummary(BaseModel):
    """Detected CPU/GPU capabilities and recommended compute settings."""

    cuda_available: bool
    gpu_name: Optional[str] = None
    cpu_count: int
    recommended_device: Literal["cpu", "cuda"]
    recommended_workers: int


class OnboardingDetailsResponse(BaseModel):
    """Full station configuration payload for the admin onboarding wizard."""

    ingest_dir: str
    output_dir: str
    models_dir: str
    config_path: str
    hardware: HardwareSummary
    whisper_catalog: List[WhisperModelOption]
    ner_catalog: List[NerModelOption]
    current_config: Dict[str, Any]
    metadata_profiles: List[Dict[str, Any]]
    saved_onboarding: Dict[str, Any] = Field(default_factory=dict)


class ScannerControllerUrlRequest(BaseModel):
    """Request payload targeting a Scanner_Controller HTTP API base URL."""

    base_url: str = Field(..., min_length=1, max_length=500)


class ScannerControllerConfigureRequest(BaseModel):
    """Push scanner and feeder settings to Scanner_Controller and optionally test dispatch."""

    base_url: str = Field(..., min_length=1, max_length=500)
    scanner_a: Optional[Dict[str, Any]] = None
    feeder: Optional[Dict[str, Any]] = None
    auto_link_ingest: bool = True
    test_dispatch: bool = False


class OnboardingApplyRequest(BaseModel):
    """Apply wizard selections to config.yml, metadata profiles, and onboarding state."""

    source_mode: Literal["scanner_controller", "sdrtrunk", "proscan_uniden", "custom"] = (
        "scanner_controller"
    )
    scanner_controller_url: Optional[str] = None
    custom_filename_template: Optional[str] = None
    custom_title_template: Optional[str] = None
    whisper_model: str = "scanscribe-public-safety-radio-v1.0.0"
    device: Literal["cpu", "cuda"] = "cpu"
    workers: int = Field(default=4, ge=0, le=64)
    pipeline_mode: Literal["full", "ner_only", "transcription_only"] = "full"
    ner_model_path: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    openrouter_model: Optional[str] = None
    retention_days: Optional[int] = Field(default=None, ge=0, le=3650)
    allow_public_registration: bool = False
    restart_if_needed: bool = False


class OnboardingApplyResponse(BaseModel):
    """Result of applying onboarding configuration."""

    ok: bool
    requires_restart: bool
    restart_reasons: List[str] = Field(default_factory=list)
    restarting: bool = False
    message: str
