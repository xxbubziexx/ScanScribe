"""Contract tests ensuring shipped config, env, compose, and installer templates stay complete."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel
import yaml

from app.config import Config

REPO_ROOT = Path(__file__).resolve().parent.parent

# Deprecated top-level backward-compatibility aliases intentionally omitted from config.yml.example
IGNORED_TOP_LEVEL_ALIASES = frozenset({"incidents_ollama", "ratelimiter"})

# Legacy EventsPipelineConfig keys kept only for old user configs, not shipped in config.yml.example
IGNORED_LEGACY_EVENTS_KEYS = frozenset(
    {
        "llm_routing_max_tool_rounds",
        "llm_routing_log_raw",
        "llm_routing_openai_api",
        "llm_routing_max_tokens",
        "llm_routing_reasoning_effort",
        "master_llm_stale_seconds",
        "normalize_every_n_spans",
        "master_header_normalize",
    }
)


def _diff_schema(
    model_cls: type[BaseModel],
    data: dict[str, Any],
    prefix: str = "",
) -> tuple[list[str], list[str]]:
    missing: list[str] = []
    extra: list[str] = []
    for name, field in model_cls.model_fields.items():
        if prefix == "" and name in IGNORED_TOP_LEVEL_ALIASES:
            continue
        if prefix == "events_pipeline." and name in IGNORED_LEGACY_EVENTS_KEYS:
            continue
        full = f"{prefix}{name}"
        if name not in data:
            missing.append(full)
        else:
            val = data[name]
            ann = field.annotation
            if isinstance(ann, type) and issubclass(ann, BaseModel) and isinstance(val, dict):
                sub_missing, sub_extra = _diff_schema(ann, val, f"{full}.")
                missing.extend(sub_missing)
                extra.extend(sub_extra)
    for key in data:
        if key not in model_cls.model_fields:
            extra.append(f"{prefix}{key}")
    return missing, extra


def test_config_yml_example_matches_pydantic_schema():
    cfg_path = REPO_ROOT / "config.yml.example"
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    assert isinstance(raw, dict)

    # Must validate cleanly against the active Pydantic Config schema
    parsed = Config(**raw)
    assert parsed.storage.sanitize_audio_filenames is True
    assert parsed.redaction.enabled is True
    assert parsed.rate_limiter.enabled is True

    missing, extra = _diff_schema(Config, raw)
    assert missing == [], f"Keys missing from config.yml.example: {missing}"
    assert extra == [], f"Unknown keys in config.yml.example: {extra}"


def test_shipped_templates_default_sessions_to_persistent():
    targets = [
        REPO_ROOT / ".env.example",
        REPO_ROOT / "docker" / "docker-compose.cpu.example",
        REPO_ROOT / "docker" / "docker-compose.gpu.example",
        REPO_ROOT / "install.ps1",
        REPO_ROOT / "install.sh",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert "ACCESS_TOKEN_EXPIRE_MINUTES=1440" not in text, (
            f"{path.name} still ships ACCESS_TOKEN_EXPIRE_MINUTES=1440"
        )
        assert "ACCESS_TOKEN_EXPIRE_MINUTES" in text, (
            f"{path.name} is missing ACCESS_TOKEN_EXPIRE_MINUTES"
        )
        if path.name.startswith("docker-compose."):
            assert "ACCESS_TOKEN_EXPIRE_MINUTES=${ACCESS_TOKEN_EXPIRE_MINUTES:-0}" in text
            assert "OPENROUTER_API_KEY=${OPENROUTER_API_KEY:-}" in text
            assert "GEMINI_API_KEY=${GEMINI_API_KEY:-}" in text
            assert "DEFAULT_GEO_STATE=${DEFAULT_GEO_STATE:-}" in text
            assert "DEFAULT_GEO_REGION=${DEFAULT_GEO_REGION:-}" in text
