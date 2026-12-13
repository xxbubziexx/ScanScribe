"""Audio storage path contract: sharded writes, layout-agnostic resolution.

Two layouts coexist by design:

    flat      audio_storage/<basename>.wav
    sharded   audio_storage/<YYYY>/<MM>/<DD>/<basename>.wav

``log_entries.audio_path`` stores the storage-relative path, so resolution always
follows the stored value and never an assumption about the layout. That is what lets an
existing install adopt sharded writes without a migration: its old rows keep pointing at
flat files, new rows point into date directories, and both resolve.

The shard date is the row's own ``log_date``, which is derived from the file's capture
timestamp at ingest. Never use the wall clock or mtime here: retention filters on
``log_date``, so any disagreement would let the directory tree drift away from what a
purge believes it is deleting.
"""
from __future__ import annotations

import logging
import os
import re
import urllib.parse
from pathlib import Path, PurePosixPath
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

#: Prefix stored in ``log_entries.audio_path`` for files kept on disk.
STORAGE_PREFIX = "audio_storage/"

#: Sentinel written when a transmission was transcribed without keeping its audio.
NOT_SAVED = "file not saved"

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_CHARS_RE = re.compile(r'[<>:"|?*#%]')
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def sanitize_audio_filename(
    raw_name: str,
    *,
    max_stem_length: int = 180,
    strict: bool = True,
) -> str:
    """Normalize a raw audio filename into a safe single-component basename.

    Always enforces path-traversal defense (basename extraction across POSIX and
    Windows separators, ASCII control-char stripping, rejecting ``""`` / ``.`` /
    ``..``). When ``strict=True``, also replaces filesystem/URL-unsafe chars
    (``<>:"|?*#%``) with ``_``, strips leading/trailing stem dots/spaces,
    prefixes Windows reserved device names, lowercases the suffix, and clamps
    the stem to ``max_stem_length``. Returns ``""`` when no valid stem remains.
    """
    if not raw_name or max_stem_length <= 0:
        return ""

    # Fold backslashes before basename extraction so Windows paths are stripped on Linux too.
    normalized = str(raw_name).replace("\\", "/")
    basename = PurePosixPath(normalized).name
    if not basename:
        return ""

    cleaned = _CONTROL_CHARS_RE.sub("", basename).strip()
    if not cleaned or cleaned in {".", ".."}:
        return ""

    if not strict:
        parsed_raw = PurePosixPath(cleaned)
        if not parsed_raw.stem and not parsed_raw.name:
            return ""
        return parsed_raw.name

    cleaned = _UNSAFE_CHARS_RE.sub("_", cleaned).strip().rstrip(". ")
    if not cleaned:
        return ""

    parsed = PurePosixPath(cleaned)
    stem = parsed.stem.strip(". ")
    suffix = parsed.suffix.lower()

    if not stem:
        return ""

    if len(stem) > max_stem_length:
        stem = stem[:max_stem_length].rstrip(". ")
        if not stem:
            return ""

    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"

    return f"{stem}{suffix}"


def is_saved(stored: Optional[str]) -> bool:
    """True when ``stored`` names a real file rather than the not-saved sentinel."""
    if not stored:
        return False
    value = str(stored).strip()
    return bool(value) and value != NOT_SAVED


def normalize_stored(stored: str) -> str:
    """Return the storage-relative portion of a stored path, POSIX separators.

    Backslashes are folded because the development tree is Windows while every
    deployment is Linux; a stored ``\\`` would break both the URL and path resolution.
    """
    value = str(stored).strip().replace("\\", "/").lstrip("/")
    if value.startswith(STORAGE_PREFIX):
        value = value[len(STORAGE_PREFIX):]
    return value.lstrip("/")


def shard_parts(log_date: Optional[str]) -> Tuple[str, ...]:
    """Split ``YYYY-MM-DD`` into ``(YYYY, MM, DD)``; empty tuple if unusable.

    An unparseable date yields no parts, which makes the caller store the file flat
    rather than invent a directory name from a bad value.
    """
    if not log_date:
        return ()
    match = _DATE_RE.match(str(log_date).strip())
    return match.groups() if match else ()


def shard_target(
    output_dir: Path,
    log_date: Optional[str],
    filename: str,
    *,
    sanitize: bool = True,
) -> Tuple[Path, str]:
    """Absolute destination and the value to persist in ``audio_path``.

    Returns ``(output_dir/YYYY/MM/DD/name, "audio_storage/YYYY/MM/DD/name")``, or the
    flat equivalent when ``log_date`` is missing or malformed. The caller is
    responsible for creating the parent directory.
    """
    safe_name = sanitize_audio_filename(filename, strict=sanitize)
    if not safe_name:
        raise ValueError(f"Invalid audio filename after sanitization: {filename!r}")
    parts = shard_parts(log_date)
    relative = Path(*parts) / safe_name if parts else Path(safe_name)
    return Path(output_dir) / relative, STORAGE_PREFIX + relative.as_posix()


def unique_shard_target(
    output_dir: Path,
    log_date: Optional[str],
    filename: str,
    *,
    sanitize: bool = True,
) -> Tuple[Path, str]:
    """Return a non-colliding ``shard_target`` destination and ``audio_path``.

    Appends ``_1``, ``_2``, ... before the extension if the destination path
    already exists so two uploads that normalize to the same filename on the
    same day never overwrite each other.
    """
    dest, stored = shard_target(output_dir, log_date, filename, sanitize=sanitize)
    if not dest.exists():
        return dest, stored

    stem = dest.stem
    suffix = dest.suffix
    parts = shard_parts(log_date)
    root = Path(output_dir)
    counter = 1
    while True:
        candidate_name = f"{stem}_{counter}{suffix}"
        relative = Path(*parts) / candidate_name if parts else Path(candidate_name)
        candidate_dest = root / relative
        if not candidate_dest.exists():
            return candidate_dest, STORAGE_PREFIX + relative.as_posix()
        counter += 1


def resolve_audio_file(stored: Optional[str], output_dir: Path) -> Optional[Path]:
    """Map a stored ``audio_path`` to an existing file inside ``output_dir``.

    Tries the exact stored relative path first (sharded or flat), then falls back to
    the basename so a row written before a layout change still finds its file.
    Every candidate is confined to ``output_dir``: the stored value is data, and data
    must not be able to address files outside the audio tree.
    """
    if not is_saved(stored):
        return None

    root = Path(output_dir).resolve()
    raw = str(stored).strip().replace("\\", "/")

    if os.path.isabs(raw):
        candidate = Path(raw).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            logger.warning("audio path escapes the output directory, ignoring: %s", raw)
            return None
        return candidate if candidate.is_file() else None

    relative = normalize_stored(raw)
    if not relative:
        return None

    for candidate_rel in (relative, Path(relative).name):
        candidate = (root / candidate_rel).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        if candidate.is_file():
            return candidate
    return None


def audio_url_for(stored: Optional[str]) -> str:
    """Static playback URL for a stored path, or ``""`` when nothing was saved."""
    relative = normalize_stored(stored) if is_saved(stored) else ""
    if not relative:
        return ""
    return "/audio_storage/" + urllib.parse.quote(relative, safe="/")
