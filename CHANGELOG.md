# Changelog

All notable changes to **ScanScribe** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Active development lives on the `snapshot` branch (`[Unreleased]`); tagged production releases are promoted to `main`.

## [Unreleased]

### Added
- **Search History Dropdown:** Added a `localStorage`-backed recent searches dropdown (`SearchHistoryInput` + `useSearchHistory`) directly beneath the search bar on **Database → Transmissions**, **Fine-Tuning Dataset**, and **`/search`**. Features case-insensitive deduplication, cross-tab sync, live substring filtering when typing, relative timestamps, keyboard navigation (`ArrowDown` / `ArrowUp` / `Enter` / `Escape`), per-entry removal, and `Clear all`.
- **Live Export Status Visualization:** Added a unified streaming download tracker (`exportTracker`) and floating bottom-right **Export Status Dock** (`ExportStatusDock`) with inline button spinners (`Spinner`) across all CSV and ZIP exports (Database Transmissions CSV, Bulk Audio ZIP, Whisper Dataset ZIP, Events CSV, Incident Tracker CSV, NER Entities CSV, Settings Audio Archive ZIP, and client-side Search CSV). Displays format badges, live elapsed time, a 3-stage rail (`Generating` → `Transferring` → `Saved`), determinate/indeterminate progress bars, byte/percent/speed telemetry, `Cancel` abort support, and `Dismiss` controls.
- **Backend Export Telemetry Headers:** Added UTF-8 `Content-Length` headers to `GET /api/logs/export`, `POST /api/logs/bulk-download`, `POST /api/logs/export-dataset`, `GET /api/events/export-headers`, and `POST /api/events/entities/export-csv`, plus `X-Export-Count` on logs and events CSV exports.
- **Scrubbable Waveform Audio Player:** Upgraded `ScAudioPlayer` with click-to-seek, pointer-drag scrubbing with pointer capture, hover guide line and timestamp readout, dual-pass played/unplayed waveform contrast, play/pause preserving the scrubbed position, decoded-duration fallback, and `role="slider"` keyboard seeking (`Arrow` ±5s, `Shift+Arrow` ±1s, `Home`, `End`, `Space`).
- **Date-Range Scoped Talkgroup Dropdowns:** Added optional `date_from` / `date_to` query parameters to `GET /api/logs/talkgroups` (using `is_deleted IS NOT 1` to keep the index plan fast) and updated **Database → Transmissions** and **`/search`** to display only talkgroups active within the selected date range, automatically pruning out-of-range selections.

### Changed
- **Shipped Config & Template Parity:** Aligned `config.yml.example`, `.env.example`, `docker/docker-compose.cpu.example`, `docker/docker-compose.gpu.example`, `install.ps1`, and `install.sh` with `app/config.py`, formatted `config.yml.example` and `.env.example` with section explanations, fixed stale `ACCESS_TOKEN_EXPIRE_MINUTES` default to `0`, and added `tests/test_config_completeness.py`.
- **README Front-Page Polish:** Condensed `What's New in v2.2` in `README.md` into 6 scannable front-page bullets with the full technical breakdown tucked inside an expandable `<details>` section.

### Fixed
- **Resizable Expanded Transcript Textarea:** Removed `flex-1` from the expanded `FULL TRANSCRIPT` `<textarea>` in `LogExpandedRow` and switched `.ss-db-expand-body` to `items-start` so vertical resizing via the drag handle works reliably.

## [2.2.2] - 2026-12-13

### Fixed
- **Empty `alembic_version` Legacy Upgrade Bootstrap:** Updated `get_db_migration_state()` in `app/db_backup.py` to classify 0-row `alembic_version` tables as `unstamped_legacy`, and added `_bootstrap_unstamped_legacy_version()` in `alembic/env.py` on an isolated pre-migration connection so `scanscribe update` upgrades pre-Alembic databases cleanly without `table hour_summaries already exists` rollbacks.

## [2.2.1] - 2026-12-13

### Fixed
- **`transformers >= 5.0` Whisper Compatibility:** Removed the deprecated `forced_decoder_ids` kwarg from Whisper `generate()` calls in `app/services/transcription_engine.py`, passing `language="en"` and `task="transcribe"` only for multilingual models while keeping `output_scores=True`.
- **Legacy Database Schema Fingerprinting & Safe Migrations:** Added read-only `infer_legacy_alembic_revision()` in `app/db_backup.py` plus automatic pre-migration backup, `alembic stamp <inferred_rev>`, and `alembic upgrade head` in `run_safe_migration()`, `cmd_update()`, and `cmd_start()`.
- **Whisper Error Surfacing:** Added `TranscriptionEngine.last_error` and wired `app/services/queue_processor.py` to report real exceptions in logs and Notification Center alerts instead of generic empty-transcription messages.

## [2.2.0] - 2026-12-13

### Added
- **Multi-Task ModernBERT NER & 7-Class Call Classification:** Joint extraction of `UNIT`, `LOC`, `ADDRESS`, `EVT_TYPE`, `STATUS`, and `TIME` entities alongside 7 radio-traffic call classes with confidence scoring and noise-gated NER suppression.
- **Hardened NER-Only Mode (`events_pipeline.ner_only: true`):** Local ModernBERT extraction, span storage, and Insights analytics without requiring an external LLM router or API key.
- **File Metadata & Unit ID Engine:** Configurable parsing profiles for SDRTrunk, ProScan, and Trunk Recorder filenames/tags with a Live Sample Tester in `Settings → File Metadata & Unit IDs` and full `radio_id` / `radio_alias` / `system_name` propagation across Search, Database Workbench, Insights, Intel tools, and CSV/ZIP exports.
- **Guided Web Onboarding Wizard (`/app/onboarding`):** First-run setup claiming the initial admin account (zero default credentials), radio source/metadata/model selection, and deferred ML model loading until onboarding completes.
- **Pre-Update Backup & Failsafe Restore:** Automated online SQLite WAL + `config.yml` + `.env` backups before updates and migrations with fail-closed rollback (`scanscribe backup` / `backups` / `restore`).
- **Sharded Audio Storage & Simple/Advanced Retention Panel:** Stores recordings under `audio_storage/YYYY/MM/DD/`, introduces a Simple/Advanced `Settings → Storage & Retention` panel with SQLite/WAL/freelist telemetry, `Optimize Database` / `Checkpoint WAL` / `VACUUM`, inline retention config editing, dry-run previews, and `InfoTooltip` helpers.
- **Audio Filename Sanitization:** Hardened path-traversal/control-character checks and Windows-safe filename sanitization (`storage.sanitize_audio_filenames`, enabled by default) with collision-safe archival.
- **Zero-Leftover Purge Engine:** Unlinks audio before row deletion and hard-deletes dependent spans, entity observations, event links, closed events, hour summaries, and debug logs without nulling foreign keys, with admin-only access and overlap locking.
- **Severity-Based Notification Center:** Top-right `NotificationBell` with critical/warning/info escalation, pinned critical banners, dismiss controls, and `Settings → Notifications` rules for releases, disk space, watcher faults, transcription streaks, model errors, OpenRouter cooldowns, queue backlogs, feed silence, SQLite bloat, and retention summaries.
- **Database Workbench & Mobile Polish:** Full-bleed sortable workbench with drag-resizable persisted columns, multi-select talkgroups, bulk ZIP and NER CSV exports, inline NER highlighting (with toggle), handheld radio branding, `Lexend` transcript typography, collapsible mobile Search filters, portaled bottom-sheet date/time pickers, redesigned `/app/events/debug` feed, monitor delete impact modal, and `/app/insights` mobile overflow fixes.

### Changed
- **Persistent Login Sessions:** Removed forced JWT session timeouts (`ACCESS_TOKEN_EXPIRE_MINUTES=0` default) so sessions persist until explicit logout and survive transient restarts.
- **OpenRouter Router & Rate-Limit Controls:** Improved prompts, bounded reasoning token usage, automatic cooldown resets on model/config changes, and mobile-safe rate-limit banners.

## [2.1.1] - 2026-11-07

### Fixed
- **Zero-Fallback Policy & CUDA/Memory Remediation:** Eliminated silent runtime fallbacks, hardened CUDA OOM recovery and pagefile/swap bloat remediation, and fixed native settings restarts.

## [2.1.0] - 2026-10-30

### Added
- **Scanner Intelligence & Insights Overhaul:** Expanded Intel console workflows, overhauled the Insights engine, added the Talkgroup Tracker widget, and aligned Whisper processor handling.

## [2.0.3] - 2026-10-14

### Fixed
- **Mobile Insights & Auth Serialization:** Restored mobile insights search, improved responsive card layouts, and fixed localhost auth serialization.

## [2.0.2] - 2026-10-13

### Changed
- **Modernized Docker Pipeline:** Added self-migrating Docker entrypoint and updated installer Docker routing.

## [2.0.1] - 2026-10-13

### Fixed
- **Mobile Ergonomics & Pipeline Safety:** Delivered mobile ergonomics improvements, audio deduplication, and async pipeline safety fixes.

## [2.0.0] - 2026-10-10

### Added
- **ScanScribe 2.0 Architecture:** Modular backend and React SPA architecture, unified SQLite database, native installer, and `scanscribe` CLI.

[Unreleased]: https://github.com/xxbubziexx/ScanScribe/compare/v2.2.2...snapshot
[2.2.2]: https://github.com/xxbubziexx/ScanScribe/compare/v2.2.1...v2.2.2
[2.2.1]: https://github.com/xxbubziexx/ScanScribe/compare/v2.2.0...v2.2.1
[2.2.0]: https://github.com/xxbubziexx/ScanScribe/compare/v2.1.1...v2.2.0
[2.1.1]: https://github.com/xxbubziexx/ScanScribe/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/xxbubziexx/ScanScribe/compare/v2.0.3...v2.1.0
[2.0.3]: https://github.com/xxbubziexx/ScanScribe/compare/v2.0.2...v2.0.3
[2.0.2]: https://github.com/xxbubziexx/ScanScribe/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/xxbubziexx/ScanScribe/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/xxbubziexx/ScanScribe/releases/tag/v2.0.0
