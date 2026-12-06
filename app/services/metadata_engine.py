"""Configurable multi-recorder file metadata extraction and field policy engine."""
from __future__ import annotations

import json
import logging
import re
import struct
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Pattern, Tuple, Union

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..models.event import SystemSetting
from ..models.log_entry import LogEntry
from ..schemas.metadata import (
    FieldPolicy,
    FileMetadataConfig,
    MetadataConfigResponse,
    MetadataDbPreview,
    MetadataFieldCatalogItem,
    MetadataProfile,
    MetadataTestResponse,
    MetadataUiPolicyResponse,
    PlaceholderTokenInfo,
)
from ..utils.audio_metadata import extract_audio_metadata, get_talkgroup_from_metadata

logger = logging.getLogger(__name__)

SETTINGS_KEY = "file_metadata_config"
_PROS_MAGIC = b"pros"
_PROS_SCAN_LIMIT = 262_144
_PROS_MAX_PAYLOAD = 65_536

_config_lock = threading.Lock()
_cached_config: Optional[FileMetadataConfig] = None
_compiled_pattern_cache: Dict[str, Optional[Pattern[str]]] = {}
_match_pattern_cache: Dict[str, Optional[Pattern[str]]] = {}


CANONICAL_FIELDS: Tuple[MetadataFieldCatalogItem, ...] = (
    MetadataFieldCatalogItem(
        key="radio_id",
        label="Radio / Unit ID",
        description="Digital subscriber Unit/Radio ID (ProScan UID#, SDRTrunk FROM).",
        core=True,
        pros_key="UID#",
        placeholder="{radio_id}",
        proscan_specs=["%U1", "%U2", "%U3"],
    ),
    MetadataFieldCatalogItem(
        key="radio_alias",
        label="Radio Alias",
        description="Human-readable radio alias from recorder tag/PROS UID field.",
        core=True,
        pros_key="UID",
        placeholder="{radio_alias}",
        proscan_specs=[],
    ),
    MetadataFieldCatalogItem(
        key="system_name",
        label="System Name",
        description="Trunked or conventional radio system name (e.g. MOSWIN, St. Francois).",
        core=True,
        pros_key="SystemName",
        placeholder="{system}",
        proscan_specs=["%S", "%L2"],
    ),
    MetadataFieldCatalogItem(
        key="tgid",
        label="Talkgroup ID",
        description="Numeric digital talkgroup ID (ProScan TGID, SDRTrunk TO).",
        core=True,
        pros_key="TGID",
        placeholder="{tgid}",
        proscan_specs=["%TG", "%FT"],
    ),
    MetadataFieldCatalogItem(
        key="frequency",
        label="Frequency",
        description="RF channel frequency (and DMR slot suffix if present).",
        core=True,
        pros_key="Frequency",
        placeholder="{frequency}",
        proscan_specs=["%F"],
    ),
    MetadataFieldCatalogItem(
        key="channel_name",
        label="Channel Name",
        description="Scanner channel alpha tag.",
        core=False,
        pros_key="ChannelName",
        placeholder="{channel}",
        proscan_specs=["%C", "%L1"],
    ),
    MetadataFieldCatalogItem(
        key="department_name",
        label="Department / Group",
        description="Agency or group name from scanner favorite list.",
        core=False,
        pros_key="DepartmentName",
        placeholder="{department}",
        proscan_specs=["%G", "%B", "%DE"],
    ),
    MetadataFieldCatalogItem(
        key="site_name",
        label="Site Name",
        description="RF tower or trunked simulcast site name.",
        core=False,
        pros_key="SiteName",
        placeholder="{site}",
        proscan_specs=["%SI"],
    ),
    MetadataFieldCatalogItem(
        key="favorite_name",
        label="Favorite List",
        description="Uniden favorite list name.",
        core=False,
        pros_key="FavoriteName",
        placeholder="{favorite}",
        proscan_specs=["%FA"],
    ),
    MetadataFieldCatalogItem(
        key="digital_status",
        label="Digital Status",
        description="Voice protocol (e.g. P25 Phase 1, DMR, NXDN, Analog).",
        core=False,
        pros_key="DigitalStatus",
        placeholder="{digital_status}",
        proscan_specs=[],
    ),
    MetadataFieldCatalogItem(
        key="tone",
        label="PL / DPL / NAC Tone",
        description="CTCSS, DCS, RAN, Color Code, or P25 NAC squelch code.",
        core=False,
        pros_key="Tone",
        placeholder="{tone}",
        proscan_specs=["%T"],
    ),
    MetadataFieldCatalogItem(
        key="dmr_slot",
        label="DMR Slot",
        description="TDMA timeslot on DMR channels.",
        core=False,
        pros_key="DMRSlot",
        placeholder="{dmr_slot}",
        proscan_specs=[],
    ),
    MetadataFieldCatalogItem(
        key="modulation",
        label="Modulation",
        description="RF modulation mode (NFM, FM, AM, FMB).",
        core=False,
        pros_key="Modulation",
        placeholder="{modulation}",
        proscan_specs=["%MD"],
    ),
    MetadataFieldCatalogItem(
        key="rssi",
        label="RSSI",
        description="Received signal strength indicator reading.",
        core=False,
        pros_key="RSSI",
        placeholder="{rssi}",
        proscan_specs=["%R"],
    ),
    MetadataFieldCatalogItem(
        key="system_type",
        label="System Type",
        description="Scanner displayed system type (P25 Standard, Conventional, etc.).",
        core=False,
        pros_key="DisplayedSystemType",
        placeholder="{system_type}",
        proscan_specs=[],
    ),
    MetadataFieldCatalogItem(
        key="scanner_model",
        label="Scanner Model",
        description="Hardware model (e.g. BCD436HP, SDS200, BCD996P2).",
        core=False,
        pros_key="Scanner",
        placeholder="{scanner_model}",
        proscan_specs=["%ST"],
    ),
    MetadataFieldCatalogItem(
        key="service_type",
        label="Service Type",
        description="Uniden service tag (Law Dispatch, Fire-Tac, EMS Dispatch).",
        core=False,
        pros_key="ServiceType",
        placeholder="{service_type}",
        proscan_specs=["%ST1"],
    ),
    MetadataFieldCatalogItem(
        key="ftoa",
        label="FTO Tone A",
        description="Fire Tone-Out A frequency.",
        core=False,
        pros_key="FTOA",
        placeholder="{ftoa}",
        proscan_specs=["%TA"],
    ),
    MetadataFieldCatalogItem(
        key="ftob",
        label="FTO Tone B",
        description="Fire Tone-Out B frequency.",
        core=False,
        pros_key="FTOB",
        placeholder="{ftob}",
        proscan_specs=["%TB"],
    ),
    MetadataFieldCatalogItem(
        key="alert_color",
        label="Alert Color",
        description="LED alert color configured for channel.",
        core=False,
        pros_key="AlertColor",
        placeholder="{alert_color}",
        proscan_specs=["%AC"],
    ),
    MetadataFieldCatalogItem(
        key="scanner_mode",
        label="Scanner Mode",
        description="Scanner operating mode (Scan, Hold, Search).",
        core=False,
        pros_key="ScannerMode",
        placeholder="{scanner_mode}",
        proscan_specs=["%SC"],
    ),
    MetadataFieldCatalogItem(
        key="ending_date",
        label="Ending Timestamp",
        description="Transmission end date/time recorded in ProScan/Uniden pros close patch.",
        core=False,
        pros_key="EndingDate",
        placeholder="{ending_date}",
        proscan_specs=[],
    ),
)

CORE_FIELD_KEYS = frozenset(item.key for item in CANONICAL_FIELDS if item.core)
EXTRA_FIELD_KEYS = frozenset(item.key for item in CANONICAL_FIELDS if not item.core)
CANONICAL_FIELD_MAP: Dict[str, MetadataFieldCatalogItem] = {item.key: item for item in CANONICAL_FIELDS}

_PROS_TO_CANONICAL: Dict[str, str] = {
    "SystemName": "system_name",
    "DepartmentName": "department_name",
    "ChannelName": "channel_name",
    "SiteName": "site_name",
    "FavoriteName": "favorite_name",
    "TGID": "tgid",
    "Frequency": "frequency",
    "Tone": "tone",
    "Modulation": "modulation",
    "DMRSlot": "dmr_slot",
    "RSSI": "rssi",
    "DigitalStatus": "digital_status",
    "DisplayedSystemType": "system_type",
    "Scanner": "scanner_model",
    "ServiceType": "service_type",
    "FTOA": "ftoa",
    "FTOB": "ftob",
    "AlertColor": "alert_color",
    "ScannerMode": "scanner_mode",
    "EndingDate": "ending_date",
}

# Placeholder token alias -> (canonical_field_key, regex_pattern)
_BRACE_TOKEN_SPECS: Dict[str, Tuple[str, str]] = {
    "radio_id": ("radio_id", r"[A-Za-z0-9-]+"),
    "uid": ("radio_id", r"[A-Za-z0-9-]+"),
    "radio_alias": ("radio_alias", r".+?"),
    "system": ("system_name", r"[^_]+?"),
    "system_name": ("system_name", r"[^_]+?"),
    "tgid": ("tgid", r"[A-Za-z0-9-]+"),
    "frequency": ("frequency", r"\d+(?:\.\d+)?[A-Za-z]?"),
    "channel": ("channel_name", r".+?"),
    "channel_name": ("channel_name", r".+?"),
    "department": ("department_name", r".+?"),
    "department_name": ("department_name", r".+?"),
    "site": ("site_name", r"[^_]+?"),
    "site_name": ("site_name", r"[^_]+?"),
    "favorite": ("favorite_name", r".+?"),
    "favorite_name": ("favorite_name", r".+?"),
    "tone": ("tone", r"[^_.\s]+?"),
    "modulation": ("modulation", r"[A-Za-z0-9]+"),
    "dmr_slot": ("dmr_slot", r"[A-Za-z0-9]+"),
    "rssi": ("rssi", r"-?\d+"),
    "digital_status": ("digital_status", r".+?"),
    "system_type": ("system_type", r".+?"),
    "scanner_model": ("scanner_model", r"[A-Za-z0-9-]+"),
    "service_type": ("service_type", r".+?"),
    "ftoa": ("ftoa", r"[^_\s]+"),
    "ftob": ("ftob", r"[^_\s]+"),
    "alert_color": ("alert_color", r"[A-Za-z]+"),
    "scanner_mode": ("scanner_mode", r"[A-Za-z]+"),
    "ending_date": ("ending_date", r"\d{8,14}"),
    "date": ("__ignore_date", r"\d{8}|\d{1,2}-\d{1,2}-\d{2,4}"),
    "time": ("__ignore_time", r"\d{6}|\d{1,2}-\d{2}-\d{2}(?:\s*(?:AM|PM))?"),
    "ignore": ("__ignore", r".*?"),
}

# ProScan Engine A specifiers ordered longest-first to mirror General.GetFormatters precedence
_PROSCAN_TOKEN_SPECS: List[Tuple[str, str, str]] = [
    ("%AF1", "__ignore_af1", r".+?"),
    ("%AF2", "__ignore_af2", r"[^\\/_]+?"),
    ("%STC", "__ignore_stc", r"[A-Za-z]+"),
    ("%ST1", "service_type", r".+?"),
    ("%FT", "tgid", r"[A-Za-z0-9.-]+"),
    ("%TG", "tgid", r"[A-Za-z0-9-]+"),
    ("%L2", "system_name", r".+?"),
    ("%L1", "channel_name", r".+?"),
    ("%FA", "favorite_name", r".+?"),
    ("%SI", "site_name", r".+?"),
    ("%DE", "department_name", r".+?"),
    ("%MD", "modulation", r"[A-Za-z0-9]+"),
    ("%TA", "ftoa", r"[^_\s]+"),
    ("%TB", "ftob", r"[^_\s]+"),
    ("%U1", "radio_id", r"[A-Za-z0-9-]+"),
    ("%U2", "radio_id", r"[A-Za-z0-9-]+"),
    ("%U3", "radio_id", r"[A-Za-z0-9-]+"),
    ("%AC", "alert_color", r"[A-Za-z]+"),
    ("%SC", "scanner_mode", r"[A-Za-z]+"),
    ("%ST", "scanner_model", r"[A-Za-z0-9-]+"),
    ("%DD", "__ignore_dd", r"\d{2}"),
    ("%DT", "__ignore_dt", r"\d{1,2}-\d{1,2}-\d{2,4}\s+\d{1,2}-\d{2}-\d{2}(?:\s*(?:AM|PM))?"),
    ("%TT", "__ignore_tt", r"\d{1,2}-\d{2}-\d{2}(?:\s*(?:AM|PM))?"),
    ("%MM", "__ignore_mm", r"[A-Za-z]{3}"),
    ("%YY", "__ignore_yy", r"\d{4}"),
    ("%S", "system_name", r".+?"),
    ("%G", "department_name", r".+?"),
    ("%B", "department_name", r".+?"),
    ("%C", "channel_name", r".+?"),
    ("%F", "frequency", r"\d+(?:\.\d+)?[A-Za-z]?"),
    ("%T", "tone", r"[^_\s]+"),
    ("%R", "rssi", r"-?\d+"),
    ("%P", "__ignore_port", r"\d+"),
    ("%D", "__ignore_d", r"\d{1,2}-\d{1,2}-\d{2,4}"),
    ("%M", "__ignore_m", r"\d{2}"),
    ("%Y", "__ignore_y", r"\d{2}"),
    ("%H", "__ignore_h", r"\d{2}"),
]

PLACEHOLDER_TOKEN_INFOS: Tuple[PlaceholderTokenInfo, ...] = (
    PlaceholderTokenInfo(token="{radio_id}", field="radio_id", label="Radio ID", description="Digital subscriber UID / FROM"),
    PlaceholderTokenInfo(token="{radio_alias}", field="radio_alias", label="Radio Alias", description="Unit alias name"),
    PlaceholderTokenInfo(token="{system}", field="system_name", label="System", description="Radio system name"),
    PlaceholderTokenInfo(token="{tgid}", field="tgid", label="TGID", description="Numeric talkgroup ID / TO"),
    PlaceholderTokenInfo(token="{channel}", field="channel_name", label="Channel", description="Channel alpha tag"),
    PlaceholderTokenInfo(token="{department}", field="department_name", label="Department", description="Agency / group name"),
    PlaceholderTokenInfo(token="{site}", field="site_name", label="Site", description="RF site name"),
    PlaceholderTokenInfo(token="{frequency}", field="frequency", label="Frequency", description="Channel frequency"),
    PlaceholderTokenInfo(token="{tone}", field="tone", label="Tone", description="PL/DPL/NAC/CC tone"),
    PlaceholderTokenInfo(token="{date}", field="__ignore", label="Date", description="Recording date segment"),
    PlaceholderTokenInfo(token="{time}", field="__ignore", label="Time", description="Recording time segment"),
    PlaceholderTokenInfo(token="{ignore}", field="__ignore", label="Wildcard", description="Ignore arbitrary segment"),
)

PROSCAN_TOKEN_INFOS: Tuple[PlaceholderTokenInfo, ...] = (
    PlaceholderTokenInfo(token="%U1", field="radio_id", label="%U1 (UID 1)", description="Primary Unit ID (Engine A)"),
    PlaceholderTokenInfo(token="%TG", field="tgid", label="%TG (Talkgroup)", description="Talkgroup ID"),
    PlaceholderTokenInfo(token="%FT", field="tgid", label="%FT (Freq/TG)", description="Talkgroup if trunked else freq"),
    PlaceholderTokenInfo(token="%S", field="system_name", label="%S (System)", description="System name (same as %L2)"),
    PlaceholderTokenInfo(token="%C", field="channel_name", label="%C (Channel)", description="Channel name (same as %L1)"),
    PlaceholderTokenInfo(token="%DE", field="department_name", label="%DE (Group)", description="Department/Group (%G/%B/%DE)"),
    PlaceholderTokenInfo(token="%SI", field="site_name", label="%SI (Site)", description="Site name"),
    PlaceholderTokenInfo(token="%FA", field="favorite_name", label="%FA (Favorite)", description="Favorite list name"),
    PlaceholderTokenInfo(token="%F", field="frequency", label="%F (Freq+Slot)", description="Frequency + DMR slot"),
    PlaceholderTokenInfo(token="%T", field="tone", label="%T (Tone)", description="CTCSS/DCS/NAC tone"),
    PlaceholderTokenInfo(token="%DT", field="__ignore", label="%DT (Date+Time)", description="Full date + time (Engine A only)"),
    PlaceholderTokenInfo(token="%TT", field="__ignore", label="%TT (Time)", description="Time only (Engine A only)"),
    PlaceholderTokenInfo(token="%D", field="__ignore", label="%D (Full Date)", description="Full date (%DD is day of month)"),
)


def default_field_policies() -> Dict[str, FieldPolicy]:
    """Return balanced default storage/UI/export/LLM field policies."""
    out: Dict[str, FieldPolicy] = {}
    for item in CANONICAL_FIELDS:
        if item.key in ("radio_id", "radio_alias", "system_name", "tgid"):
            out[item.key] = FieldPolicy(store=True, show_in_ui=True, export_csv=True, send_to_llm=True)
        elif item.key == "frequency":
            out[item.key] = FieldPolicy(store=True, show_in_ui=True, export_csv=True, send_to_llm=False)
        elif item.key in ("digital_status", "tone", "dmr_slot"):
            out[item.key] = FieldPolicy(store=True, show_in_ui=True, export_csv=False, send_to_llm=False)
        else:
            out[item.key] = FieldPolicy(store=False, show_in_ui=False, export_csv=False, send_to_llm=False)
    return out


def default_metadata_profiles() -> List[MetadataProfile]:
    """Return built-in ordered recorder profiles for ProScan/Scanner_Controller, SDRTrunk, and fallback."""
    return [
        MetadataProfile(
            id="proscan_uniden",
            name="ProScan / Scanner_Controller",
            enabled=True,
            builtin=True,
            match_mode="has_pros",
            match_pattern="",
            sources=["pros", "tags", "filename"],
            filename_template="",
            tag_mappings={"band": "department_name"},
            talkgroup_template="",
        ),
        MetadataProfile(
            id="sdrtrunk",
            name="SDRTrunk Digital",
            enabled=True,
            builtin=True,
            match_mode="filename_regex",
            match_pattern=r"(?:^|_)TO_[^_]+_FROM_[^_]+(?:$|[_\.])",
            sources=["tags", "filename"],
            filename_template="{date}_{time}_{system}_{ignore}_TO_{tgid}_FROM_{radio_id}",
            tag_mappings={"artist": "radio_alias", "album": "system_name"},
            talkgroup_template="",
        ),
        MetadataProfile(
            id="generic_fallback",
            name="Generic / Legacy Fallback",
            enabled=True,
            builtin=True,
            match_mode="always",
            match_pattern="",
            sources=["tags", "filename"],
            filename_template="",
            tag_mappings={},
            talkgroup_template="",
        ),
    ]


def default_metadata_config() -> FileMetadataConfig:
    """Return complete default FileMetadataConfig."""
    return FileMetadataConfig(
        version=1,
        profiles=default_metadata_profiles(),
        fields=default_field_policies(),
    )


def _normalize_config(cfg: FileMetadataConfig) -> FileMetadataConfig:
    """Ensure all canonical fields exist in policy dict and profile IDs are valid."""
    normalized = deepcopy(cfg)
    defaults = default_field_policies()
    for key, default_policy in defaults.items():
        if key not in normalized.fields:
            normalized.fields[key] = default_policy
    if not normalized.profiles:
        normalized.profiles = default_metadata_profiles()
    return normalized


def build_config_response(cfg: FileMetadataConfig) -> MetadataConfigResponse:
    """Wrap FileMetadataConfig with static field catalog and token palettes."""
    return MetadataConfigResponse(
        config=_normalize_config(cfg),
        field_catalog=list(CANONICAL_FIELDS),
        placeholder_tokens=list(PLACEHOLDER_TOKEN_INFOS),
        proscan_tokens=list(PROSCAN_TOKEN_INFOS),
    )


def build_ui_policy_response(cfg: Optional[FileMetadataConfig] = None) -> MetadataUiPolicyResponse:
    """Return active field display/export flags for authenticated UI views."""
    active = cfg or get_metadata_config()
    return MetadataUiPolicyResponse(fields=deepcopy(active.fields))


def invalidate_metadata_config_cache() -> None:
    """Clear in-memory config and compiled regex caches cleanly on config update."""
    global _cached_config
    with _config_lock:
        _cached_config = None
        _compiled_pattern_cache.clear()
        _match_pattern_cache.clear()


def get_metadata_config(db: Optional[Session] = None) -> FileMetadataConfig:
    """Read hot-cached FileMetadataConfig from SQLite system_settings, falling back to defaults."""
    global _cached_config
    with _config_lock:
        if _cached_config is not None and db is None:
            return deepcopy(_cached_config)

    close_db = False
    session = db
    if session is None:
        from ..database import EventsSessionLocal

        session = EventsSessionLocal()
        close_db = True

    cfg = default_metadata_config()
    try:
        row = session.query(SystemSetting).filter(SystemSetting.key == SETTINGS_KEY).first()
        if row and row.value:
            raw_obj = json.loads(row.value)
            cfg = _normalize_config(FileMetadataConfig.model_validate(raw_obj))
    except (SQLAlchemyError, ValueError, TypeError) as exc:
        logger.warning("Failed reading %s from system_settings, using defaults: %s", SETTINGS_KEY, exc)
        cfg = default_metadata_config()
    finally:
        if close_db and session is not None:
            session.close()

    with _config_lock:
        _cached_config = deepcopy(cfg)
    return cfg


def save_metadata_config(db: Session, cfg: FileMetadataConfig) -> FileMetadataConfig:
    """Persist validated FileMetadataConfig into system_settings and refresh in-memory cache."""
    normalized = _normalize_config(cfg)
    payload = normalized.model_dump_json()
    row = db.query(SystemSetting).filter(SystemSetting.key == SETTINGS_KEY).first()
    if row is None:
        row = SystemSetting(key=SETTINGS_KEY, value=payload)
        db.add(row)
    else:
        row.value = payload
    db.commit()
    invalidate_metadata_config_cache()
    with _config_lock:
        global _cached_config
        _cached_config = deepcopy(normalized)
    return normalized


def reset_metadata_config(db: Session) -> FileMetadataConfig:
    """Reset persisted FileMetadataConfig to factory defaults."""
    return save_metadata_config(db, default_metadata_config())


def parse_pros_chunk_bytes(data: bytes) -> Dict[str, str]:
    """Parse ProScan / Scanner_Controller binary `pros` metadata chunk from MP3 or WAV bytes."""
    if not data:
        return {}
    idx = data.find(_PROS_MAGIC)
    while idx != -1:
        if idx + 8 > len(data):
            break
        length = struct.unpack_from("<I", data, idx + 4)[0]
        if 4 <= length <= _PROS_MAX_PAYLOAD and idx + 8 + length <= len(data) + 1:
            payload = data[idx + 8 : min(len(data), idx + 8 + length)]
            if b":" in payload:
                parsed: Dict[str, str] = {}
                for chunk in payload.split(b"\x00"):
                    if not chunk:
                        continue
                    text = chunk.decode("latin-1", errors="replace")
                    if ":" not in text:
                        continue
                    key, val = text.split(":", 1)
                    key_clean = key.strip()
                    val_clean = val.strip()
                    if not key_clean or not val_clean:
                        continue
                    if key_clean == "EndingDate" and val_clean == "00000000000000":
                        continue
                    parsed[key_clean] = val_clean
                if parsed:
                    return parsed
        idx = data.find(_PROS_MAGIC, idx + 4)
    return {}


def parse_pros_chunk_file(file_path: Union[str, Path]) -> Dict[str, str]:
    """Read header slice (or full small file) and parse ProScan / Scanner_Controller `pros` chunk."""
    path = Path(file_path)
    try:
        with path.open("rb") as fh:
            head = fh.read(_PROS_SCAN_LIMIT)
        parsed = parse_pros_chunk_bytes(head)
        if parsed:
            return parsed
        size = path.stat().st_size
        if size > _PROS_SCAN_LIMIT and size <= 4 * 1024 * 1024:
            return parse_pros_chunk_bytes(path.read_bytes())
        return {}
    except OSError as exc:
        logger.debug("Could not inspect pros chunk on %s: %s", path.name, exc)
        return {}


def _compile_match_regex(pattern: str) -> Optional[Pattern[str]]:
    if not pattern or not pattern.strip():
        return None
    with _config_lock:
        if pattern in _match_pattern_cache:
            return _match_pattern_cache[pattern]
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        logger.warning("Invalid profile match regex %r: %s", pattern, exc)
        compiled = None
    with _config_lock:
        _match_pattern_cache[pattern] = compiled
    return compiled


def compile_placeholder_template(template: str) -> Optional[Pattern[str]]:
    """Compile a filename template containing `{token}` or ProScan `%XX` placeholders into a regex."""
    tpl = (template or "").strip()
    if not tpl:
        return None
    with _config_lock:
        if tpl in _compiled_pattern_cache:
            return _compiled_pattern_cache[tpl]

    proscan_sorted = sorted(_PROSCAN_TOKEN_SPECS, key=lambda x: len(x[0]), reverse=True)
    regex_parts: List[str] = ["^"]
    seen_groups: Dict[str, int] = {}
    i = 0
    n = len(tpl)

    def _group(field_key: str, inner_pattern: str) -> str:
        if field_key.startswith("__ignore"):
            return f"(?:{inner_pattern})"
        cnt = seen_groups.get(field_key, 0) + 1
        seen_groups[field_key] = cnt
        gname = field_key if cnt == 1 else f"{field_key}__dup{cnt}"
        return f"(?P<{gname}>{inner_pattern})"

    while i < n:
        ch = tpl[i]
        if ch == "{":
            close = tpl.find("}", i + 1)
            if close != -1:
                tok = tpl[i + 1 : close].strip().lower()
                if tok in _BRACE_TOKEN_SPECS:
                    field_key, pat = _BRACE_TOKEN_SPECS[tok]
                    regex_parts.append(_group(field_key, pat))
                    i = close + 1
                    continue
        if ch == "%":
            matched_pct = None
            for spec, field_key, pat in proscan_sorted:
                if tpl.startswith(spec, i):
                    matched_pct = (spec, field_key, pat)
                    break
            if matched_pct is not None:
                spec, field_key, pat = matched_pct
                regex_parts.append(_group(field_key, pat))
                i += len(spec)
                continue
        if ch.isspace():
            while i < n and tpl[i].isspace():
                i += 1
            regex_parts.append(r"\s+")
            continue
        regex_parts.append(re.escape(ch))
        i += 1

    regex_parts.append("$")
    expr = "".join(regex_parts)
    try:
        compiled: Optional[Pattern[str]] = re.compile(expr, re.IGNORECASE)
    except re.error as exc:
        logger.warning("Failed compiling filename placeholder template %r -> %r: %s", tpl, expr, exc)
        compiled = None

    with _config_lock:
        _compiled_pattern_cache[tpl] = compiled
    return compiled


def _pros_to_canonical_fields(pros_raw: Dict[str, str]) -> Dict[str, str]:
    """Map raw ProScan/Scanner_Controller `pros` keys into canonical field names."""
    out: Dict[str, str] = {}
    for pros_key, canonical_key in _PROS_TO_CANONICAL.items():
        val = (pros_raw.get(pros_key) or "").strip()
        if val:
            out[canonical_key] = val

    uid_num = (pros_raw.get("UID#") or "").strip()
    uid_alias = (pros_raw.get("UID") or "").strip()
    if uid_num:
        out["radio_id"] = uid_num
        if uid_alias and uid_alias != uid_num:
            out["radio_alias"] = uid_alias
    elif uid_alias:
        if re.fullmatch(r"[0-9-]+", uid_alias):
            out["radio_id"] = uid_alias
        else:
            out["radio_alias"] = uid_alias
    return out


def _tags_to_canonical_fields(audio_meta: Dict[str, Any], tag_mappings: Dict[str, str]) -> Dict[str, str]:
    """Map Mutagen container tags using profile tag_mappings + standard TXXX scanner frames."""
    out: Dict[str, str] = {}
    if not audio_meta:
        return out
    for tag_key, target_field in (tag_mappings or {}).items():
        canon = str(target_field or "").strip()
        if canon not in CANONICAL_FIELD_MAP:
            continue
        raw_val = None
        if tag_key.startswith("txxx:"):
            raw_val = (audio_meta.get("txxx") or {}).get(tag_key.split(":", 1)[1].lower())
        else:
            raw_val = audio_meta.get(tag_key)
        if isinstance(raw_val, str) and raw_val.strip():
            out[canon] = raw_val.strip()

    # Standard optional TXXX mappings if recorder embeds them explicitly
    txxx = audio_meta.get("txxx") or {}
    for tx_key, canon_key in (
        ("radio_id", "radio_id"),
        ("uid", "radio_id"),
        ("src", "radio_id"),
        ("tgid", "tgid"),
        ("system", "system_name"),
        ("system_name", "system_name"),
        ("frequency", "frequency"),
    ):
        val = txxx.get(tx_key)
        if val and canon_key not in out:
            out[canon_key] = str(val).strip()
    return out


def _filename_to_canonical_fields(filename: str, filename_template: str) -> Dict[str, str]:
    """Extract canonical fields from filename using a compiled placeholder template."""
    compiled = compile_placeholder_template(filename_template)
    if compiled is None or not filename:
        return {}
    has_ext_literal = bool(re.search(r"\.[a-z0-9]{2,5}$", filename_template.strip(), re.IGNORECASE))
    target_name = Path(filename).name if has_ext_literal else Path(filename).stem
    match = compiled.match(target_name)
    if not match:
        return {}
    out: Dict[str, str] = {}
    for gname, val in match.groupdict().items():
        if not val or not val.strip():
            continue
        base_key = gname.split("__dup", 1)[0]
        if base_key in CANONICAL_FIELD_MAP and base_key not in out:
            out[base_key] = val.strip()
    return out


def _select_profile(
    profiles: Iterable[MetadataProfile],
    *,
    filename: str,
    has_pros: bool,
) -> Optional[MetadataProfile]:
    """Return the first enabled profile matching the ingested file."""
    for prof in profiles:
        if not prof.enabled:
            continue
        if prof.match_mode == "has_pros":
            if has_pros:
                return prof
        elif prof.match_mode == "filename_regex":
            rx = _compile_match_regex(prof.match_pattern)
            if rx is not None and rx.search(filename or ""):
                return prof
        elif prof.match_mode == "always":
            return prof
    return None


def _render_talkgroup_template(template: str, resolved: Dict[str, str]) -> Optional[str]:
    """Render optional display talkgroup template with resolved fields cleanly."""
    tpl = (template or "").strip()
    if not tpl:
        return None
    token_lookup = {
        "radio_id": resolved.get("radio_id", ""),
        "radio_alias": resolved.get("radio_alias", ""),
        "system": resolved.get("system_name", ""),
        "system_name": resolved.get("system_name", ""),
        "tgid": resolved.get("tgid", ""),
        "frequency": resolved.get("frequency", ""),
        "channel": resolved.get("channel_name", ""),
        "channel_name": resolved.get("channel_name", ""),
        "department": resolved.get("department_name", ""),
        "department_name": resolved.get("department_name", ""),
        "site": resolved.get("site_name", ""),
        "site_name": resolved.get("site_name", ""),
        "favorite": resolved.get("favorite_name", ""),
        "favorite_name": resolved.get("favorite_name", ""),
        "tone": resolved.get("tone", ""),
    }

    def _repl(m: re.Match[str]) -> str:
        return token_lookup.get(m.group(1).strip().lower(), "")

    rendered = re.sub(r"\{([a-z0-9_]+)\}", _repl, tpl, flags=re.IGNORECASE)
    for spec, field_key, _pat in sorted(_PROSCAN_TOKEN_SPECS, key=lambda x: len(x[0]), reverse=True):
        if spec in rendered:
            rendered = rendered.replace(spec, resolved.get(field_key, ""))
    # Collapse leftover blank separators when middle fields are empty
    rendered = re.sub(r"\s+", " ", rendered).strip(" -|:/·\t\r\n")
    return rendered or None


def extract_file_metadata(
    file_path: Optional[Union[str, Path]],
    filename: str,
    *,
    config: Optional[FileMetadataConfig] = None,
    audio_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Run unified multi-source extraction + profile resolution + field storage policy."""
    active_cfg = _normalize_config(config) if config is not None else get_metadata_config()

    if audio_bytes is not None:
        pros_raw = parse_pros_chunk_bytes(audio_bytes)
    elif file_path is not None and Path(file_path).is_file():
        pros_raw = parse_pros_chunk_file(file_path)
    else:
        pros_raw = {}

    if file_path is not None and Path(file_path).is_file():
        audio_meta = extract_audio_metadata(file_path)
    else:
        audio_meta = {
            "title": None,
            "artist": None,
            "album": None,
            "band": None,
            "comment": None,
            "txxx": {},
            "duration": 0.0,
            "bitrate": 0,
            "sample_rate": 0,
            "channels": 0,
        }

    profile = _select_profile(active_cfg.profiles, filename=filename, has_pros=bool(pros_raw))
    pros_fields = _pros_to_canonical_fields(pros_raw) if pros_raw else {}
    tags_fields = _tags_to_canonical_fields(audio_meta, profile.tag_mappings if profile else {})
    filename_fields = (
        _filename_to_canonical_fields(filename, profile.filename_template)
        if profile and profile.filename_template
        else {}
    )

    source_maps: Dict[str, Dict[str, str]] = {
        "pros": pros_fields,
        "tags": tags_fields,
        "filename": filename_fields,
    }
    ordered_sources = profile.sources if profile else ["pros", "tags", "filename"]
    resolved_fields: Dict[str, str] = {}
    for src in ordered_sources:
        for key, val in source_maps.get(src, {}).items():
            if val and key not in resolved_fields:
                resolved_fields[key] = val

    # Talkgroup preserves legacy TIT2 -> filename fallback unless profile defines talkgroup_template
    custom_tg = (
        _render_talkgroup_template(profile.talkgroup_template, resolved_fields)
        if profile and profile.talkgroup_template
        else None
    )
    talkgroup = custom_tg or get_talkgroup_from_metadata(audio_meta, filename)

    core_values: Dict[str, Optional[str]] = {}
    extra_values: Dict[str, str] = {}
    for field_item in CANONICAL_FIELDS:
        policy = active_cfg.fields.get(field_item.key) or FieldPolicy()
        val = resolved_fields.get(field_item.key)
        if field_item.core:
            core_values[field_item.key] = (val or None) if policy.store else None
        elif policy.store and val:
            extra_values[field_item.key] = val

    db_preview = MetadataDbPreview(
        talkgroup=talkgroup,
        radio_id=core_values.get("radio_id"),
        radio_alias=core_values.get("radio_alias"),
        system_name=core_values.get("system_name"),
        tgid=core_values.get("tgid"),
        frequency=core_values.get("frequency"),
        extra_metadata=extra_values,
    )

    raw_sources: Dict[str, Dict[str, Any]] = {
        "pros": pros_raw,
        "tags": {
            k: v
            for k, v in audio_meta.items()
            if k in ("title", "artist", "album", "band", "comment", "txxx") and v
        },
        "filename": filename_fields,
    }

    return {
        "filename": filename,
        "matched_profile_id": profile.id if profile else None,
        "matched_profile_name": profile.name if profile else None,
        "raw_sources": raw_sources,
        "resolved_fields": resolved_fields,
        "db_preview": db_preview.model_dump(),
        "audio_meta": audio_meta,
    }


def parse_extra_metadata_json(raw: Optional[str]) -> Dict[str, Any]:
    """Safely parse LogEntry.extra_metadata JSON string into a dict."""
    if not raw or not raw.strip():
        return {}
    try:
        loaded = json.loads(raw)
        return loaded if isinstance(loaded, dict) else {}
    except (ValueError, TypeError):
        return {}


def build_llm_metadata_context(
    log_entry: Optional[LogEntry],
    cfg: Optional[FileMetadataConfig] = None,
) -> Dict[str, str]:
    """Return ordered dict of persisted radio/metadata fields toggled `send_to_llm=True`."""
    if log_entry is None:
        return {}
    active_cfg = cfg or get_metadata_config()
    extra = parse_extra_metadata_json(getattr(log_entry, "extra_metadata", None))
    out: Dict[str, str] = {}
    for item in CANONICAL_FIELDS:
        policy = active_cfg.fields.get(item.key)
        if not policy or not policy.send_to_llm:
            continue
        raw_val = getattr(log_entry, item.key, None) if item.core else extra.get(item.key)
        if raw_val is not None and str(raw_val).strip():
            out[item.key] = str(raw_val).strip()
    return out


def test_metadata_payload(res: Dict[str, Any]) -> MetadataTestResponse:
    """Validate extraction dictionary into a strongly typed MetadataTestResponse."""
    return MetadataTestResponse(
        filename=res["filename"],
        matched_profile_id=res.get("matched_profile_id"),
        matched_profile_name=res.get("matched_profile_name"),
        raw_sources=res.get("raw_sources") or {},
        resolved_fields=res.get("resolved_fields") or {},
        db_preview=MetadataDbPreview.model_validate(res["db_preview"]),
    )


def get_export_csv_field_items(
    cfg: Optional[FileMetadataConfig] = None,
) -> List[MetadataFieldCatalogItem]:
    """Return ordered canonical fields toggled `export_csv=True`."""
    active_cfg = cfg or get_metadata_config()
    out: List[MetadataFieldCatalogItem] = []
    for item in CANONICAL_FIELDS:
        pol = active_cfg.fields.get(item.key)
        if pol and pol.export_csv:
            out.append(item)
    return out


def extract_log_export_values(
    log_entry: LogEntry,
    field_items: List[MetadataFieldCatalogItem],
) -> List[str]:
    """Extract ordered CSV export values for one LogEntry across opted-in metadata fields."""
    if not field_items:
        return []
    extra = parse_extra_metadata_json(getattr(log_entry, "extra_metadata", None))
    vals: List[str] = []
    for item in field_items:
        raw_val = getattr(log_entry, item.key, None) if item.core else extra.get(item.key)
        vals.append(str(raw_val).strip() if raw_val is not None else "")
    return vals


def serialize_log_radio_metadata(
    log_entry: LogEntry,
    *,
    ui_only: bool = False,
    cfg: Optional[FileMetadataConfig] = None,
) -> Dict[str, Any]:
    """Return core radio metadata columns + parsed extra_metadata dict for API responses."""
    raw_extra = parse_extra_metadata_json(getattr(log_entry, "extra_metadata", None))
    if not ui_only:
        return {
            "radio_id": getattr(log_entry, "radio_id", None),
            "radio_alias": getattr(log_entry, "radio_alias", None),
            "system_name": getattr(log_entry, "system_name", None),
            "tgid": getattr(log_entry, "tgid", None),
            "frequency": getattr(log_entry, "frequency", None),
            "extra_metadata": raw_extra,
        }

    active_cfg = cfg or get_metadata_config()

    def _allow(key: str) -> bool:
        pol = active_cfg.fields.get(key)
        return True if pol is None else bool(pol.show_in_ui)

    return {
        "radio_id": getattr(log_entry, "radio_id", None) if _allow("radio_id") else None,
        "radio_alias": getattr(log_entry, "radio_alias", None) if _allow("radio_alias") else None,
        "system_name": getattr(log_entry, "system_name", None) if _allow("system_name") else None,
        "tgid": getattr(log_entry, "tgid", None) if _allow("tgid") else None,
        "frequency": getattr(log_entry, "frequency", None) if _allow("frequency") else None,
        "extra_metadata": {k: v for k, v in raw_extra.items() if _allow(k)},
    }
