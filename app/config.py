"""Application configuration management."""
import os
import yaml
from pathlib import Path
from pydantic import BaseModel, ConfigDict
from functools import lru_cache
from typing import Any, Dict, List, Literal, Optional
from pydantic import Field
import logging

_BASE_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _BASE_DIR / ".env"

logger = logging.getLogger(__name__)

def _load_env_file(env_path: Path) -> None:
    """Load key-value pairs from .env into os.environ without third-party dependencies."""
    if not env_path.is_file():
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'\"")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception as e:
        logger.warning(f"Could not load .env file from {env_path}: {e}")

_load_env_file(_ENV_FILE)


class ModelConfig(BaseModel):
    """Model configuration."""
    name: str = "scanscribe-public-safety-radio-v1.0.0"
    path: str = str(_BASE_DIR / "models")
    workers: int = 3
    device: Literal["cpu", "cuda"] = "cpu"


class WatcherConfig(BaseModel):
    """Server watcher configuration (simplified - just monitors /ingest)."""
    auto_start: bool = True


class StorageConfig(BaseModel):
    """Storage configuration."""
    save_audio_for_playback: bool = True
    sanitize_audio_filenames: bool = True
    retention_days: int = 30
    cleanup_hour: int = 3


# Watchdog Client Configuration (used by scanscribe_client)
class ClientStabilityConfig(BaseModel):
    """Client stability check settings."""
    filesize_check_ms: int = 600
    stability_window_ms: int = 800


class ClientRejectionSizeConfig(BaseModel):
    """Client size rejection settings."""
    enabled: bool = False
    min_kb: int = 100


class ClientRejectionDurationConfig(BaseModel):
    """Client duration rejection settings."""
    enabled: bool = True
    min_seconds: float = 2.5


class ClientRejectionConfig(BaseModel):
    """Client rejection filters."""
    size: ClientRejectionSizeConfig = ClientRejectionSizeConfig()
    duration: ClientRejectionDurationConfig = ClientRejectionDurationConfig()


class WatchdogClientConfig(BaseModel):
    """Watchdog client configuration (fetched by scanscribe_client)."""
    stability: ClientStabilityConfig = ClientStabilityConfig()
    rejection: ClientRejectionConfig = ClientRejectionConfig()
    extensions: List[str] = [".wav", ".mp3"]
    delete_after_upload: bool = True


class TranscriptionConfig(BaseModel):
    """Transcription settings. English-only transcription."""
    beam_size: int = 5
    vad_enabled: bool = False
    vad_threshold: float = 0.5
    vad_speech_pad_ms: int = 150  # Silero: pad each segment by this many ms (reduces cut-off at boundaries)
    vad_min_speech_duration_ms: int = 100  # Silero: keep segments this short or longer (lower = keep more short utterances)
    vad_chunking_mode: Literal["speech", "silence"] = "speech"  # speech = VAD segments only; silence = remove only below noise floor
    vad_chunking_enabled: bool = True  # When true, trim audio (by speech or silence); when false, only use VAD as gate
    vad_save_speech_only: bool = False  # When true and chunking used, save speech-only WAV to storage instead of original
    vad_segment_pad_s: float = 0.2  # Padding (seconds) around each VAD segment after Silero (speech mode only)
    # Silence-removal mode (only cut out silence; keeps everything above noise floor)
    silence_threshold: float = 0.015  # RMS below this = silence (tune to your noise floor; 0.01–0.03 typical)
    min_silence_duration_s: float = 0.5  # Only remove silence gaps at least this long (seconds)
    silence_gap_s: float = 0.1  # Replace removed silence with this many seconds of gap


class QueueConfig(BaseModel):
    """Queue settings."""
    max_size: int = 0
    pause_on_full: bool = False
    fifo_order: bool = True


class HourlySummariesApiConfig(BaseModel):
    """Hourly Summaries API (Insights hour summaries)."""
    enabled: bool = False
    # gemini = Google Generative Language API; openrouter = OpenAI-compatible cloud
    provider: Literal["gemini", "openrouter"] = "gemini"
    api_key: str = ""
    # Gemini: "gemini-2.5-flash". OpenRouter: e.g. "google/gemini-2.5-flash"
    model: str = "gemini-2.5-flash"
    # OpenRouter only. Empty → https://openrouter.ai/api
    base_url: str = ""
    max_output_tokens: int = 8192  # For summaries; increase if responses are cut off


class ChatConfig(BaseModel):
    """Scanner Intelligence natural-language chat configuration."""
    enabled: bool = True
    provider: Literal["openrouter", "gemini"] = "openrouter"
    api_key: str = ""
    # OpenRouter: e.g. "google/gemini-2.5-flash" or "anthropic/claude-3.5-haiku"
    model: str = "google/gemini-2.5-flash"
    base_url: str = ""
    max_output_tokens: int = 4096
    max_transmissions_context: int = 2500
    temperature: float = 0.2
    system_prompt_rules: Optional[str] = ""
    # Agentic mode: model queries the database through read-only tools instead of receiving the full log.
    agentic_enabled: bool = True
    max_tool_iterations: int = 6
    # Request model reasoning/thinking summaries where the provider and model support them.
    reasoning_enabled: bool = True
    reasoning_effort: Literal["low", "medium", "high"] = "low"


class SummariesConfig(BaseModel):
    """Hour summaries (Insights) auto-generation schedule."""
    auto_generate_enabled: bool = False

    # How often to check for missing summaries (seconds)
    auto_generate_interval_seconds: int = 300
    # How many days back from today to fill (1 = today only)
    auto_generate_days: int = 1


class LoggingConfig(BaseModel):
    """Logging configuration."""
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    format: Literal["simple", "detailed"] = "simple"
    max_size_mb: int = 100
    backup_count: int = 5


class TimestampConfig(BaseModel):
    """Timestamp extraction configuration."""
    method: Literal["metadata", "title", "both"] = "metadata"  # both = try title first, fallback to metadata
    title_format_1: str = "YYYYMMDD_HHMMSS"  # Format: 20260125_123543
    title_format_2: str = "HH-MM-SS AM/PM"   # Format: 12-36-13 PM


VALID_REASONING_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high"})


class OpenRouterConfig(BaseModel):
    """OpenRouter / OpenAI-compatible API configuration for Events Pipeline single-pass router."""
    model_config = ConfigDict(protected_namespaces=())

    api_key: str = ""
    base_url: str = "https://openrouter.ai/api/v1"
    model_name: str = "google/gemini-2.5-flash"
    timeout_seconds: int = 30
    temperature: float = 0.0
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "none"
    reasoning_max_tokens: Optional[int] = None
    max_tokens: int = 2048
    summary_reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "none"
    summary_max_tokens: int = 512


# Backward compatibility alias / deprecation
IncidentsOllamaConfig = OpenRouterConfig


def openrouter_api_key(cfg: Optional[OpenRouterConfig] = None) -> str:
    """Provider-specific env key (OPENROUTER_API_KEY) wins over config.api_key."""
    env = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    if env:
        return env
    if cfg is not None:
        return (getattr(cfg, "api_key", "") or "").strip()
    return ""


def openrouter_base_url(cfg: Optional[OpenRouterConfig] = None) -> str:
    """Effective base URL for OpenRouter/OpenAI API endpoint."""
    env = (os.getenv("OPENROUTER_BASE_URL") or "").strip()
    if env:
        return env.rstrip("/")
    if cfg is not None:
        raw = (getattr(cfg, "base_url", "") or "").strip()
        if raw:
            return raw.rstrip("/")
    return "https://openrouter.ai/api/v1"


def openrouter_model(cfg: Optional[OpenRouterConfig] = None) -> str:
    """Effective model name for OpenRouter. config.yml model_name wins over env defaults."""
    if cfg is not None:
        m = (
            getattr(cfg, "model_name", "")
            or getattr(cfg, "model", "")
            or getattr(cfg, "master_model", "")
            or getattr(cfg, "worker_model", "")
            or ""
        ).strip()
        if m:
            return m
    env = (os.getenv("OPENROUTER_MODEL") or "").strip()
    if env:
        return env
    return "google/gemini-2.5-flash"


def openrouter_reasoning_effort(cfg: Optional[OpenRouterConfig] = None, events_cfg: Any = None) -> str:
    """Effective reasoning effort for OpenRouter routing decisions."""
    env = (os.getenv("OPENROUTER_REASONING_EFFORT") or "").strip().lower()
    if env in VALID_REASONING_EFFORTS:
        return env
    if cfg is not None and "reasoning_effort" in getattr(cfg, "model_fields_set", set()):
        val = str(getattr(cfg, "reasoning_effort", "") or "").strip().lower()
        if val in VALID_REASONING_EFFORTS:
            return val
    if events_cfg is not None:
        legacy_val = getattr(events_cfg, "llm_routing_reasoning_effort", None)
        if isinstance(legacy_val, str):
            norm = legacy_val.strip().lower()
            if norm in VALID_REASONING_EFFORTS:
                return norm
    if cfg is not None:
        val = str(getattr(cfg, "reasoning_effort", "none") or "none").strip().lower()
        if val in VALID_REASONING_EFFORTS:
            return val
    return "none"


def openrouter_reasoning_max_tokens(cfg: Optional[OpenRouterConfig] = None) -> Optional[int]:
    """Optional hard cap for OpenRouter reasoning tokens when reasoning is enabled."""
    env = (os.getenv("OPENROUTER_REASONING_MAX_TOKENS") or "").strip()
    if env:
        try:
            parsed = int(env)
            if parsed > 0:
                return max(64, parsed)
        except ValueError:
            pass
    if cfg is not None:
        raw = getattr(cfg, "reasoning_max_tokens", None)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            return max(64, raw)
    return None


def openrouter_max_tokens(cfg: Optional[OpenRouterConfig] = None, events_cfg: Any = None) -> int:
    """Effective max_tokens budget for OpenRouter routing decisions."""
    env = (os.getenv("OPENROUTER_MAX_TOKENS") or "").strip()
    if env:
        try:
            parsed = int(env)
            if parsed > 0:
                return max(256, parsed)
        except ValueError:
            pass
    if cfg is not None and "max_tokens" in getattr(cfg, "model_fields_set", set()):
        raw = getattr(cfg, "max_tokens", None)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            return max(256, raw)
    if events_cfg is not None:
        legacy_raw = getattr(events_cfg, "llm_routing_max_tokens", None)
        if isinstance(legacy_raw, int) and not isinstance(legacy_raw, bool) and legacy_raw > 0:
            return max(256, legacy_raw)
    if cfg is not None:
        raw = getattr(cfg, "max_tokens", None)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            return max(256, raw)
    return 2048


def openrouter_summary_reasoning_effort(cfg: Optional[OpenRouterConfig] = None) -> str:
    """Effective reasoning effort for OpenRouter incident header summaries."""
    env = (os.getenv("OPENROUTER_SUMMARY_REASONING_EFFORT") or "").strip().lower()
    if env in VALID_REASONING_EFFORTS:
        return env
    if cfg is not None:
        val = str(getattr(cfg, "summary_reasoning_effort", "none") or "none").strip().lower()
        if val in VALID_REASONING_EFFORTS:
            return val
    return "none"


def openrouter_summary_max_tokens(cfg: Optional[OpenRouterConfig] = None) -> int:
    """Effective max_tokens budget for OpenRouter incident header summaries."""
    env = (os.getenv("OPENROUTER_SUMMARY_MAX_TOKENS") or "").strip()
    if env:
        try:
            parsed = int(env)
            if parsed > 0:
                return max(128, parsed)
        except ValueError:
            pass
    if cfg is not None:
        raw = getattr(cfg, "summary_max_tokens", None)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            return max(128, raw)
    return 512


# Deprecated helper aliases for backward compatibility
def incidents_ollama_master_model(cfg: Any) -> str:
    return openrouter_model(cfg)


def incidents_ollama_worker_model(cfg: Any) -> str:
    return openrouter_model(cfg)


def incidents_ollama_api_key(cfg: Any) -> str:
    return openrouter_api_key(cfg)


def incidents_ollama_base_url(cfg: Any) -> str:
    return openrouter_base_url(cfg)


def hourly_summaries_api_key(cfg: HourlySummariesApiConfig) -> str:
    """Provider-specific env key wins over config.api_key."""
    if cfg.provider == "openrouter":
        env = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    else:
        env = (os.getenv("GEMINI_API_KEY") or "").strip()
    if env:
        return env
    return (cfg.api_key or "").strip()


def hourly_summaries_base_url(cfg: HourlySummariesApiConfig) -> str:
    """Effective OpenRouter base URL (ignored for Gemini)."""
    raw = (cfg.base_url or "").strip().rstrip("/")
    if raw:
        return raw
    return "https://openrouter.ai/api"


def chat_api_key(cfg: ChatConfig) -> str:
    """Provider-specific env key wins over config.api_key for chat."""
    if cfg.provider == "openrouter":
        env = (os.getenv("CHAT_OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY") or "").strip()
    else:
        env = (os.getenv("CHAT_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    if env:
        return env
    return (cfg.api_key or "").strip()


def chat_base_url(cfg: ChatConfig) -> str:
    """Effective OpenRouter base URL for chat (ignored for Gemini)."""
    raw = (cfg.base_url or "").strip().rstrip("/")
    if raw:
        return raw
    return "https://openrouter.ai/api"



def rate_limiter_config(cfg: Any = None) -> Any:
    """Return effective RateLimiterConfig from app settings or passed config."""
    if cfg is not None:
        rl = getattr(cfg, "rate_limiter", None) or getattr(cfg, "ratelimiter", None)
        if rl is not None:
            return rl
    try:
        settings = get_settings()
        rl = getattr(settings.config, "rate_limiter", None) or getattr(settings.config, "ratelimiter", None)
        if rl is not None:
            return rl
    except Exception:
        pass
    return RateLimiterConfig()


class EventsPipelineConfig(BaseModel):
    """Events pipeline: NER entity extraction + Single-pass OpenRouter LLM router."""
    enabled: bool = False
    # Run NER + span/entity extraction only, never call the LLM router or create events
    ner_only: bool = False
    # Hardware compute device for NER model ('cpu', 'cuda', or None to inherit from model.device)
    ner_device: Optional[str] = None
    # Path to NER model folder (contains model.safetensors, config.json, tokenizer)
    ner_model_path: str = "./models/incident_NER_public-safety_v1.0.0"
    # Strip ASCII commas from span text before NER only. false = revert to raw transcript for NER
    ner_strip_commas: bool = True
    # Minimum per-span confidence score (0.0–1.0) to keep an NER entity. 0.0 = disabled.
    ner_confidence_threshold: float = 0.85
    # Subword-to-word probability aggregation strategy for token NER ('first', 'average', 'max')
    ner_aggregation: Literal["first", "average", "max"] = "first"
    # Suppress NER extraction when Multi-Task ModernBERT classifies transmission as NOISE_OR_GARBLED
    ner_suppress_on_noise: bool = True
    ner_noise_threshold: float = 0.5
    # Auto-close open events when no new span has been attached for this many seconds. 0 = disable.
    auto_close_stale_seconds: int = 0
    # IANA timezone for naive LogEntry.timestamp values (e.g. America/Chicago). Queue ingest uses naive
    # local wall times; empty = host system local timezone.
    log_naive_timezone: str = ""
    # How often (seconds) the background cleanup sweep runs. 0 = disable.
    cleanup_interval_seconds: int = 0
    # Number of recent channel transmissions within the monitor to provide to the LLM router (default 6)
    recent_spans_limit: int = 6
    # Global system prompt rules, 10-codes, and regional context injected into all routing & summarization prompts
    global_prompt_rules: Optional[str] = ""
    # Legacy / optional fields kept for backwards compatibility
    llm_routing_max_tool_rounds: Optional[int] = 12
    llm_routing_log_raw: Optional[bool] = False
    llm_routing_openai_api: Optional[bool] = True
    llm_routing_max_tokens: Optional[int] = None
    llm_routing_reasoning_effort: Optional[str] = None
    master_llm_stale_seconds: Optional[int] = 3600
    normalize_every_n_spans: Optional[int] = 5
    master_header_normalize: Optional[bool] = True


class RateLimiterConfig(BaseModel):
    """OpenRouter rate limiter settings."""
    enabled: bool = True
    auto_start_events_after_timeout: bool = True


class RedactionConfig(BaseModel):
    """PII redaction settings (e.g. SSN)."""
    enabled: bool = True
    redact_ssn: bool = True
    replacement: str = "[REDACTED SSN]"


class AdvancedConfig(BaseModel):
    """Advanced configuration."""
    archive_directory: str = "/app/audio_storage"
    debug_mode: bool = False
    max_file_size_mb: int = 0
    transcription_timeout: int = 0
    chunk_length_s: int = 30  # Whisper's native chunk size
    chunk_stride_s: int = 5   # Overlap between chunks


class AuthConfig(BaseModel):
    """Authentication and user registration configuration."""
    allow_public_registration: bool = False


class Config(BaseModel):
    """Main configuration."""
    auth: AuthConfig = AuthConfig()
    model: ModelConfig = ModelConfig()
    watcher: WatcherConfig = WatcherConfig()
    watchdog_client: WatchdogClientConfig = WatchdogClientConfig()
    storage: StorageConfig = StorageConfig()
    transcription: TranscriptionConfig = TranscriptionConfig()
    redaction: RedactionConfig = RedactionConfig()
    queue: QueueConfig = QueueConfig()
    hourly_summaries: HourlySummariesApiConfig = HourlySummariesApiConfig()
    summaries: SummariesConfig = SummariesConfig()
    chat: ChatConfig = ChatConfig()
    events_pipeline: EventsPipelineConfig = EventsPipelineConfig()

    openrouter: OpenRouterConfig = OpenRouterConfig()
    incidents_ollama: Optional[OpenRouterConfig] = None
    rate_limiter: RateLimiterConfig = RateLimiterConfig()
    ratelimiter: Optional[RateLimiterConfig] = None
    logging: LoggingConfig = LoggingConfig()
    advanced: AdvancedConfig = AdvancedConfig()
    timestamp: TimestampConfig = TimestampConfig()
    landmarks: Dict[str, str] = Field(default_factory=dict)


class Settings:
    """Application settings with environment variable overrides."""
    
    def __init__(self):
        # Load config.yml
        config_path = os.getenv("CONFIG_PATH")
        if not config_path:
            local_config = _BASE_DIR / "config.yml"
            if local_config.exists():
                config_path = str(local_config)
            elif Path("/app/config.yml").exists():
                config_path = "/app/config.yml"
            else:
                config_path = str(local_config)
        self.config_path = config_path
        
        try:
            with open(config_path) as f:
                config_data = yaml.safe_load(f) or {}
            self.config = Config(**config_data)
            if self.config.incidents_ollama is not None:
                if not self.config.openrouter.api_key and self.config.incidents_ollama.api_key:
                    self.config.openrouter.api_key = self.config.incidents_ollama.api_key
                if (
                    self.config.openrouter.base_url == "https://openrouter.ai/api/v1"
                    and self.config.incidents_ollama.base_url
                    and self.config.incidents_ollama.base_url != "http://localhost:11434"
                ):
                    self.config.openrouter.base_url = self.config.incidents_ollama.base_url
            if self.config.ratelimiter is not None:
                self.config.rate_limiter = self.config.ratelimiter
        except FileNotFoundError:
            logger.warning(f"Config file not found at {config_path}, using defaults")
            self.config = Config()
        except Exception as e:
            logger.error(f"Error loading config: {e}")
            raise
        
        # Security settings from environment variables (not in config.yml)
        self.secret_key = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")
        self.access_token_expire_minutes = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "0"))
        self.algorithm = "HS256"
        
        # Directory paths from environment variables
        self.ingest_dir = Path(os.getenv("INGEST_DIR", str(_BASE_DIR / "ingest")))
        self.output_dir = Path(os.getenv("OUTPUT_DIR", str(_BASE_DIR / "audio_storage")))
        self.log_dir = Path(os.getenv("LOG_DIR", str(_BASE_DIR / "logs")))
        self.db_path = Path(os.getenv("DB_PATH", str(_BASE_DIR / "data" / "scanscribe.db")))
        
        # Aliases for easier access (commonly used settings)
        self.model_name = self.config.model.name
        self.model_path = Path(self.config.model.path)
        self.num_workers = self.config.model.workers
        self.retention_days = self.config.storage.retention_days
        self.save_audio_for_playback = self.config.storage.save_audio_for_playback
        self.hourly_summaries_api_key = hourly_summaries_api_key(self.config.hourly_summaries)
        self.openrouter_api_key = openrouter_api_key(self.config.openrouter)


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


def reload_settings():
    """Reload settings by clearing the cache."""
    get_settings.cache_clear()
    return get_settings()


def save_config(config_dict: dict, config_path: str = None) -> bool:
    """Save configuration to YAML file."""
    if config_path is None:
        config_path = os.getenv("CONFIG_PATH")
        if not config_path:
            local_config = _BASE_DIR / "config.yml"
            if local_config.exists():
                config_path = str(local_config)
            elif Path("/app/config.yml").exists():
                config_path = "/app/config.yml"
            else:
                config_path = str(local_config)
    
    try:
        # Direct write (atomic rename doesn't work well with Docker bind mounts)
        with open(config_path, 'w') as f:
            yaml.safe_dump(config_dict, f, default_flow_style=False, sort_keys=False)
        
        # Reload settings
        reload_settings()
        
        logger.info(f"Configuration saved to {config_path}")
        return True
    except Exception as e:
        logger.error(f"Error saving config: {e}")
        return False


# Ensure directories exist
def init_directories():
    """Create required directories if they don't exist."""
    settings = get_settings()
    for directory in [
        settings.ingest_dir,
        settings.output_dir,
        settings.log_dir,
        settings.db_path.parent,
        settings.model_path,
    ]:
        directory.mkdir(parents=True, exist_ok=True)
