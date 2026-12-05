# ScanScribe Active Context & Inter-Model Blackboard

Shared working memory across AI models and workstations (Ubuntu live Docker node and Windows dev machines). Read this file on session start and append a concise entry on wrap-up. *(Historical session logs prior to 2026-11-24 are preserved in git history.)*

---

## 1. Current System State

- **Active Development Branch:** `snapshot` (ahead of release branch `main`; commit all changes to `snapshot` only — see [`AGENTS.md`](file:///a:/Scanscribe_Projects/scanscribe/AGENTS.md)).
- **Runtime & Database:** Unified SQLite DB (`data/scanscribe.db`, `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`), managed via Alembic ([`alembic/versions/`](file:///a:/Scanscribe_Projects/scanscribe/alembic/versions/)). Live Ubuntu node runs inside Docker with `./app` bind-mounted (`scanscribe restart` picks up app code edits).
- **Audio & Intelligence Pipelines:** Local Whisper ASR (`xxbubziexx/scanscribe-public-safety-radio-v1.0.0` default, or `openai/whisper-small`), Multi-Task ModernBERT (`ModernBertForMultiTask`) + single-task ModernBERT / legacy BERT NER (`events_pipeline.ner_model_path`), optional OpenRouter LLM incident routing, and hardened NER-only mode (`events_pipeline.ner_only: true`).
- **Frontend:** React + Vite + Tailwind compiled into [`app/frontend/dist/`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/dist/).

---

## 2. Active Gotchas & Environment Notes

- **NER-Only Mode & Monitors:** `span_store.monitor_id` has an FK to `monitors.id` — at least one enabled `Monitor` matching the talkgroup must exist in the DB for NER-only ingest to persist spans. `extract_entities()` raises `RuntimeError` if `_pipeline` is unloaded/failing on non-empty transcripts.
- **Ubuntu Live DB Alembic Stamp:** The live node's schema was created via app table init and lacks an `alembic_version` table. Run a one-time `alembic stamp <current-head>` (with a backup copy of `data/scanscribe.db`) before applying any future Alembic revision.
- **CSS Layering (`audio-player.css`):** [`audio-player.css`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/styles/audio-player.css) is unlayered. Component overrides targeting embedded `.sc-audio-player*` inside [`database.css`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/styles/components/database.css) must remain outside `@layer components`.
- **SQLite Soft-Delete Predicate:** Always use `LogEntry.is_deleted.is_not(True)` (`IS NOT 1`), never `is_(False)` or `== False`, to keep SQLite queries on `idx_timestamp`.
- **Frontend Tooling (Windows):** Run Vite builds via `npm.cmd --prefix app/frontend run build` (and stage updated `app/frontend/dist` when shipping frontend changes). Run Vitest from inside `app/frontend` via `npx.cmd vitest run ...`. Known pre-existing failure: [`DatePickers.test.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/test/DatePickers.test.tsx) (2 tests expecting Oct 2026 calendar cells against Nov 2026 clock). Do not stage untracked root `config-ui/` or `node_modules/`.

---

## 3. Next Objectives

- [ ] Validate live UI updates and `ner_only` ingestion on the Ubuntu Docker node.
- [ ] Run one-time `alembic stamp <current-head>` on the live Ubuntu database before introducing any new Alembic migrations.
- [ ] Promote verified `snapshot` changes to `main` and tag release when ready.

---

## 4. Model Handoff Log

### 2026-11-25 | Gemini 4 Neon (High) (Windows Dev Workstation)
- **Active `snapshot` Rollup (`43baf4b`..`c5f5262`):**
  - **NER-Only Hardening:** Propagated NER failures in `ner_service.py`, added shared `is_events_pipeline_active(cfg)` and startup monitor warnings, normalized rate-limited unmatched-talkgroup logging, updated `/api/events/llm-status`, and added SQLite acceptance coverage in [`tests/test_ner_only_mode.py`](file:///a:/Scanscribe_Projects/scanscribe/tests/test_ner_only_mode.py).
  - **Monitor Deletion Warning:** Added `GET /api/events/monitors/{monitor_id}/delete-impact` ([`monitors_router.py`](file:///a:/Scanscribe_Projects/scanscribe/app/routes/events/monitors_router.py)) + [`MonitorDeleteModal.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/pages/Events/components/MonitorDeleteModal.tsx) showing exact `ON DELETE CASCADE` row counts, a `Disable Monitor Instead` shortcut, and type-to-confirm deletion while preserving `log_entries`.
  - **Database Workbench Suite:** Unified `/data/*` (`Transmissions`, `Span Store`, `NER Entities`, `Events`, `Fine-Tuning Dataset`) into a full-bleed dark workbench ([`DataExplorerLayout.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/pages/DataExplorer/DataExplorerLayout.tsx), [`database.css`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/styles/components/database.css)) with left-rail live table counts/telemetry (`GET /api/maintenance/overview`), cross-page audio ZIP export, NER raw-values CSV exporter, drag-resizable persisted columns ([`useResizableColumns.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/pages/DataExplorer/hooks/useResizableColumns.tsx)), multi-select checkbox talkgroup filtering ([`TalkgroupMultiSelect.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/components/database/TalkgroupMultiSelect.tsx), [`logs.py`](file:///a:/Scanscribe_Projects/scanscribe/app/routes/logs.py)), compact expanded inspector drawer + single-row audio player ([`LogExpandedRow.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/pages/Database/components/LogExpandedRow.tsx)), and Refresh `+N` delta / relative timestamp status ([`WorkbenchRefreshControl.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/pages/DataExplorer/components/WorkbenchRefreshControl.tsx)).
  - **Search Results Polish:** Updated [`SearchPage.tsx`](file:///a:/Scanscribe_Projects/scanscribe/app/frontend/src/pages/Search/SearchPage.tsx) result cards with crisp `rounded-sm` surfaces, color-coded metadata/NER badges, threshold-colored ASR confidence indicators, and bolder transcript typography.
- **Latest Verified Checks (as of `c5f5262`):**
  - `.venv\Scripts\python.exe -m pytest tests/test_database_dashboard.py -v`: **5 passed**.
  - `npm.cmd --prefix app/frontend run build`: `tsc -b && vite build` passed (`built in 1.86s`).
  - Targeted Vitest (`DatabaseDashboard.test.tsx`, `App.test.tsx`, `TopNav.test.tsx`, `AdminMobileRestriction.test.tsx`): **4 test files passed (24 tests passed)**.

### 2026-11-29 | Gemini 4 Neon (High) (Windows Dev Workstation)
- **Work Performed (Installer ASR Model Selection Update):**
  - Updated [`install.ps1`](file:///a:/Scanscribe_Projects/scanscribe/install.ps1) and [`install.sh`](file:///a:/Scanscribe_Projects/scanscribe/install.sh) interactive menus, non-interactive defaults, Docker `config.yml` substitution, and Hugging Face pre-download resolution to restrict Whisper ASR model selection strictly to **`xxbubziexx/scanscribe-public-safety-radio-v1.0.0`** (default `[1]`) and **`openai/whisper-small`** (`[2]`). Incident NER (`xxbubziexx/incident_ner_v1`) remains unchanged.
  - Updated [`ModelConfig.name`](file:///a:/Scanscribe_Projects/scanscribe/app/config.py#L39), [`config.yml.example`](file:///a:/Scanscribe_Projects/scanscribe/config.yml.example#L13-L14), [`README.md`](file:///a:/Scanscribe_Projects/scanscribe/README.md), and [`TranscriptionEngine._resolve_model_target()`](file:///a:/Scanscribe_Projects/scanscribe/app/services/transcription_engine.py#L82-L108) (retaining legacy alias resolution for backwards compatibility).
  - Added default config and resolver coverage in [`tests/test_transcription_engine_alignment.py`](file:///a:/Scanscribe_Projects/scanscribe/tests/test_transcription_engine_alignment.py#L77-L90).
- **Verification Performed:**
  - PowerShell AST parser on `install.ps1`: **0 errors**; Git Bash `bash -n install.sh`: **OK**.
  - `.venv\Scripts\python.exe -m pytest tests/ -q`: **189 passed** (`31.38s`).
- **Next Tasks / Unfinished Work:**
  - Promote `snapshot` → `main` so public installer scripts (`main` branch one-liners) serve the new ASR model defaults when ready.

### 2026-12-05 | Gemini 4 Neon (High) (Windows Dev Workstation)
- **Work Performed (Multi-Task ModernBERT NER & Sequence Classification Support):**
  - Added [`ner_multitask_model.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/ner_multitask_model.py) (`ModernBertForMultiTask`, `ModernBertMultiTaskConfig`, `MultiTaskTokenSeqOutput`, `CANONICAL_NER_ENTITY_TYPES`, `CANONICAL_SEQ_LABELS`) matching `A:\Scanscribe_Projects\NLP\multitask_model.py` weight keys and `-100` head loss masking cleanly, with graceful top-level `ImportError` guards.
  - Upgraded [`ner_service.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/ner_service.py) with `UnifiedNerPredictor` and `analyze_transcript()` supporting Multi-Task ModernBERT (`NER` + 6-class `seq_label`), single-task ModernBERT, and legacy WordPiece BERT checkpoints via byte-level BPE offset whole-word grouping, outer-punctuation trimming, `NOISE_OR_GARBLED` suppression, and strict requested-model resolution (`_resolve_ner_target`).
  - Wired `seq_label` / `seq_score` / noise-suppression settings across [`app/config.py`](file:///a:/Scanscribe_Projects/scanscribe/app/config.py#L310-L316), [`config.yml.example`](file:///a:/Scanscribe_Projects/scanscribe/config.yml.example), [`pipeline.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/events/pipeline.py), [`events_router_engine.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/events_router_engine.py), [`events_debug.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/events_debug.py), and [`admin_router.py`](file:///a:/Scanscribe_Projects/scanscribe/app/routes/events/admin_router.py) (`model_type`, `is_multitask`, `seq_labels`).
  - Updated dependencies to `transformers>=4.48.0` and `huggingface-hub>=0.25.0` across [`requirements.txt`](file:///a:/Scanscribe_Projects/scanscribe/requirements.txt), [`pyproject.toml`](file:///a:/Scanscribe_Projects/scanscribe/pyproject.toml), [`docker/requirements.cpu.example`](file:///a:/Scanscribe_Projects/scanscribe/docker/requirements.cpu.example), [`docker/requirements.gpu.example`](file:///a:/Scanscribe_Projects/scanscribe/docker/requirements.gpu.example), [`install.ps1`](file:///a:/Scanscribe_Projects/scanscribe/install.ps1), and [`install.sh`](file:///a:/Scanscribe_Projects/scanscribe/install.sh) (removed deprecated `local_dir_use_symlinks=False` from `snapshot_download`), and upgraded local `.venv` (`transformers 5.26.0`, `huggingface-hub 2.6.0`).
  - Added [`tests/test_modernbert_ner.py`](file:///a:/Scanscribe_Projects/scanscribe/tests/test_modernbert_ner.py) and updated mocks in [`tests/test_ner_only_mode.py`](file:///a:/Scanscribe_Projects/scanscribe/tests/test_ner_only_mode.py) and [`tests/test_transcription_cuda_oom.py`](file:///a:/Scanscribe_Projects/scanscribe/tests/test_transcription_cuda_oom.py).
- **Live Ubuntu Ingestion Impact:**
  - Notice: Ubuntu live Docker image will need a rebuild (`scanscribe update` -> `docker compose up -d --build`) to upgrade `transformers` from `4.46.3` to `>=4.48.0` when deploying a ModernBERT NER checkpoint. Legacy BERT checkpoints continue working on both.
- **Verification Performed:**
  - Real `.venv` PyTorch + `transformers 5.26.0` `ModernBertForMultiTask` forward/loss check: **OK**.
  - `install.ps1` AST parse & `install.sh` `bash -n`: **OK**.
  - `.venv\Scripts\python.exe -m pytest tests/test_modernbert_ner.py tests/test_ner_only_mode.py tests/test_transcription_cuda_oom.py -v`: **35 passed** (`2.45s`).
  - `.venv\Scripts\python.exe -m pytest tests/ -q`: **195 passed** (`29.47s`).
- **Next Tasks / Unfinished Work:**
  - Train/point `events_pipeline.ner_model_path` to the trained `incident_modernbert_multitask` checkpoint when ready and rebuild Ubuntu container via `scanscribe update` so `transformers>=4.48.0` is installed inside the container.

### 2026-12-05 (Follow-up) | Gemini 4 Neon (High) (Windows Dev Workstation)
- **Work Performed (Real ModernBERT Checkpoint Verification & 7-Class Alignment Fix):**
  - Tested real trained checkpoint `A:\Scanscribe_Projects\NLP\models\incident_modernbert_multitask` end-to-end against `UnifiedNerPredictor`, `ner_service`, and an in-memory SQLite `process_transcript_for_monitor` pipeline using PyTorch `2.6.0+cu124` + `transformers 5.26.0` (142/142 tensors loaded cleanly).
  - Discovered the trained checkpoint emits 7 sequence classes (`DISPATCH_ACKNOWLEDGE` at index 0 alongside the previous 6). Added `"DISPATCH_ACKNOWLEDGE"` to `CANONICAL_SEQ_LABELS` in [`ner_multitask_model.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/ner_multitask_model.py#L44-L52), updated the empty acknowledgment chatter filter in [`pipeline.py`](file:///a:/Scanscribe_Projects/scanscribe/app/services/events/pipeline.py#L292), and added SQLite regression test [`test_pipeline_skips_empty_dispatch_ack_chatter_with_open_event`](file:///a:/Scanscribe_Projects/scanscribe/tests/test_modernbert_ner.py).
- **Verified Runtime Measurements (`incident_modernbert_multitask`):**
  - **CUDA (RTX 3060 `bfloat16`):** 4,099 ms cold load, 13.3–26.0 ms steady-state inference (311.6 ms first-call warmup), 319.3 MB VRAM allocated (reclaimed to 8.5 MB on unload).
  - **CPU (`float32`):** 457.9 ms load, 32.3–54.4 ms inference (40.3 ms avg), 100% prediction & span parity with CUDA `bfloat16`, 100% exact BPE character-offset slice match across all test transcripts.
  - **Full Pytest Suite:** `.venv\Scripts\python.exe -m pytest tests/ -q`: **196 passed** (`26.82s`).
- **Next Tasks / Unfinished Work:**
  - Point `events_pipeline.ner_model_path` to `incident_modernbert_multitask` on Ubuntu/Windows config when deploying and rebuild Docker image via `scanscribe update` (`transformers>=4.48.0`).
