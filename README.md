<p align="center">
  <img src="screenshots/scanscribe_logo.svg" alt="ScanScribe" width="360">
</p>

<p align="center">
  <img src="screenshots/command_center_map.png" alt="ScanScribe Command Center" width="100%">
</p>

<p align="center">
  <strong>Radio Transcription, Incident Intelligence &amp; Live Incident Mapping for SDR &amp; Scanner Operators</strong>
</p>

<p align="center">
  <a href="https://scanscribe.io"><img src="https://img.shields.io/badge/Website-scanscribe.io-0284c7.svg?style=flat-square" alt="ScanScribe Website"></a>
  <a href="https://github.com/xxbubziexx/ScanScribe/releases"><img src="https://img.shields.io/github/v/release/xxbubziexx/ScanScribe?style=flat-square&color=blue&label=Release" alt="Latest Release"></a>
  <a href="https://github.com/xxbubziexx/ScanScribe/stargazers"><img src="https://img.shields.io/github/stars/xxbubziexx/ScanScribe?style=flat-square&color=yellow" alt="GitHub Stars"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/Python-3.10%2B-blue.svg?style=flat-square" alt="Python 3.10+"></a>
  <a href="https://github.com/astral-sh/uv"><img src="https://img.shields.io/badge/Runtime-uv%20Isolated-purple.svg?style=flat-square" alt="Runtime uv"></a>
  <a href="https://pytorch.org"><img src="https://img.shields.io/badge/Inference-CPU%20%7C%20CUDA-green.svg?style=flat-square" alt="Inference CPU | CUDA"></a>
  <a href="https://huggingface.co"><img src="https://img.shields.io/badge/Whisper-Fine--Tuned-orange.svg?style=flat-square" alt="Fine-Tuned Whisper"></a>
  <a href="https://github.com/xxbubziexx/ScanScribe/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-Proprietary-red.svg?style=flat-square" alt="License"></a>
</p>

---

## Overview

**ScanScribe** is an end-to-end radio transcription and incident intelligence pipeline built for serious scanner hobbyists, SDR systems operators, and the RadioReference / r/policescanner communities. It ingests raw transmissions from SDR recorders (SDRTrunk, Trunk Recorder) or hardware scanners (ProScan), runs local speech-to-text with specialized public safety Whisper models, extracts entities and call classifications via ModernBERT NER, optionally routes transmissions into live incident threads via OpenRouter or Ollama, maps incidents on a Leaflet Command Center, and supports natural-language search across historical radio traffic via the Intel console.

Official Website & Documentation: **[https://scanscribe.io](https://scanscribe.io)**

---

## What's New in v2.2

- **Multi-Task ModernBERT NER & Local NER-Only Mode:** Extracts units, locations, addresses, event types, statuses, and timestamps locally with 7-class call classification—no LLM API key required.
- **File Metadata & Unit ID Engine:** Built-in SDRTrunk, ProScan, and Trunk Recorder parsing profiles with a Live Sample Tester and full `radio_id` / `radio_alias` / `system_name` searchability.
- **Guided Web Onboarding & Safer Updates:** First-run setup wizard at `/app/onboarding` (zero default creds), automated pre-update SQLite/config backups with fail-closed restore, and automatic legacy DB migration seeding.
- **Storage, Retention & Session Overhaul:** Sharded `YYYY/MM/DD` audio storage, Simple/Advanced Storage & Retention panel, filename sanitization, zero-leftover purges, and persistent login sessions.
- **Severity-Based Notification Center:** Top-bar bell with critical/warning/info escalation, pinned critical banners, live feed/disk/GPU/OpenRouter health checks, and direct Whisper error reporting.
- **Database Workbench & Mobile Polish:** Full-bleed sortable workbench with bulk exports and inline NER highlighting, handheld radio branding, `Lexend` transcript typography, and mobile-first Search/Insights layouts.

<details>
<summary><strong>Full v2.2.x Technical Details</strong> (click to expand)</summary>

### Pipeline & Intelligence
- **Multi-Task ModernBERT NER & 7-Class Call Classification:** Jointly extracts `UNIT`, `LOC`, `ADDRESS`, `EVT_TYPE`, `STATUS`, and `TIME` entities while classifying transmissions across 7 radio-traffic classes (`INITIAL_DISPATCH`, `DISPATCH_TO_UNIT`, `UNIT_TO_DISPATCH`, `UNIT_TO_UNIT`, `UNIT_ACKNOWLEDGE`, `DISPATCH_ACKNOWLEDGE`, `NOISE_OR_GARBLED`) with per-span confidence scoring and noise-gated NER suppression.
- **Hardened NER-Only Mode (`events_pipeline.ner_only: true`):** Run full ModernBERT entity extraction, span storage, and Insights analytics locally without requiring an external LLM router or API key.
- **File Metadata & Unit ID Engine:** Configurable parsing profiles for SDRTrunk, ProScan, and Trunk Recorder filenames/tags with field policies, an interactive Live Sample Tester in `Settings -> File Metadata & Unit IDs`, and full `radio_id` / `radio_alias` / `system_name` propagation across Search, Database Workbench, Insights, Intel agent tools, and CSV/ZIP exports.
- **Overhauled OpenRouter Router & Rate-Limit Controls:** Improved prompts, bounded reasoning token usage, automatic rate-limit cooldown resets on model/config changes, and mobile-safe rate-limit status banners.

### Setup, Storage & Reliability
- **First-Run Web Onboarding Wizard (`/app/onboarding`):** Claims the first administrator account with zero seeded default credentials, walks through radio source, metadata, and model selection, and defers ML model loading until onboarding completes.
- **Pre-Update Backup & Failsafe Restore:** Automated online SQLite WAL + `config.yml` + `.env` backup snapshots prior to updates and migrations with fail-closed rollback (`scanscribe backup` / `backups` / `restore`).
- **Sharded Audio Storage & Simple/Advanced UI:** Stores new recordings under `audio_storage/YYYY/MM/DD/`. `Settings -> Storage & Retention` provides a plain-English Simple view by default plus an **Advanced mode** toggle with SQLite/WAL/freelist telemetry, segmented allocation bar, `Optimize Database` / `Checkpoint WAL` / `VACUUM` (`POST /api/maintenance/optimize-db`), inline `config.yml` policy editing (`PUT /api/maintenance/retention-config`), dry-run cascade previews, and `InfoTooltip` helpers.
- **Audio Filename Sanitization & Collision-Safe Archival:** Unconditional path-traversal and control-character hardening on `POST /api/upload/audio`, Windows reserved-name and unsafe-character cleanup preserving SDR metadata delimiters (`storage.sanitize_audio_filenames`, enabled by default), and `_1` / `_2` collision-safe sharded archival.
- **Zero-Leftover Purge Engine:** Unlinks audio before removing DB rows, hard-deletes dependent `span_store`, `entity_observations`, `event_transcript_links`, closed `events`, `hour_summaries`, and `pipeline_debug_log` rows without nulling foreign keys, prunes empty directories, and enforces admin-only access plus concurrency locking (`409` on overlap).
- **Persistent Login Sessions:** Removed forced JWT session timeouts (`ACCESS_TOKEN_EXPIRE_MINUTES=0` default) so logins stay active until explicit logout and survive transient restarts.
- **Severity-Based Notification Center & Bell:** Top-right `NotificationBell` escalates badge severity (`critical` red -> `warning` amber -> `info` indigo) with severity filters, `Dismiss all`, internal SPA action links, pinned critical alert banners (`CriticalAlertBanner`), and a `Settings -> Notifications` rules matrix covering GitHub releases, disk space, watcher faults, transcription failure streaks, model load failures, OpenRouter cooldowns, queue backlogs, feed silence, SQLite bloat, and retention summaries.

### Frontend & Mobile Polish
- **Database Workbench & Entity Classification:** Full-bleed schema workbench with drag-resizable persisted columns, ascending/descending sorting on every table, multi-select talkgroup filtering, bulk audio ZIP download, NER CSV export, inline NER span highlighting (with legacy text-anchored matching and a **Highlight NER labels** toggle), and merged `Settings -> Users & Access`, `Storage & Retention`, and `Notifications` tabs.
- **Brand Identity & Mobile Ergonomics:** Handheld radio `ScanScribeLogo` marks across TopNav, Auth, Onboarding, and `README.md`, tightened `1-6px` squared corner scale, unified SVG line icons replacing emoji, `Lexend` transcript typography (`font-transcript`), handheld radio loader animation, mobile-first `/app/search` with collapsible Filters, portaled `< 768px` bottom-sheet date/time pickers, redesigned `/app/events/debug` outcome feed, monitor deletion impact warning modal, and mobile overflow fixes on `/app/insights`.

### v2.2.1 - v2.2.2 Maintenance Fixes
- **`transformers >= 5.0` Whisper Compatibility:** Removed deprecated `forced_decoder_ids` generation kwarg (passing `language="en"` / `task="transcribe"` for multilingual models while keeping `output_scores=True`) and surfaced real Whisper exceptions in logs and Notification Center alerts.
- **Automatic Legacy `alembic_version` Seeding & Upgrade:** Schema fingerprinting in `alembic/env.py` and `app/db_backup.py` detects missing or empty 0-row `alembic_version` tables on pre-Alembic databases, seeds the actual historical revision, and upgrades cleanly with fail-closed backup restore on error.

See [CHANGELOG.md](CHANGELOG.md) for the full version history (including upcoming `snapshot` changes) or [ScanScribe v2.2.2](https://github.com/xxbubziexx/ScanScribe/releases/tag/v2.2.2) on GitHub Releases.

</details>

---

## Visual Showcase

### Command Center & Live Map
*Interactive geospatial incident map with live incident pins, call feeds, and inline waveform audio playback.*
<p align="center">
  <img src="screenshots/command_center_map.png" alt="ScanScribe Command Center" width="95%">
</p>

### Audio Feed & Live System Telemetry
*Streaming audio ingestion feed with confidence scores, silence gate trimming, hardware telemetry, and live logs.*
<p align="center">
  <img src="screenshots/main_feed.png" alt="Live Audio Feed and System Telemetry" width="95%">
</p>

### Incident Tracker & Event Threads
*Automated incident thread aggregation powered by ModernBERT NER and optional LLM routing, showing unit callsigns, classifications, and linked spans.*
<p align="center">
  <img src="screenshots/events_dashboard.png" alt="Incident Tracker Dashboard" width="95%">
</p>

### Insights & Traffic Telemetry
*Hourly dispatch volume curves, talkgroup tracking, ASR confidence spectrum, RTF throughput, ModernBERT entity analytics, and 7x24 diurnal heatmaps.*
<p align="center">
  <img src="screenshots/insights_graph.png" alt="Analytics and Incident Insights" width="95%">
</p>

### Intel Console
*Natural language queries across indexed radio traffic, unit callouts, and incidents with time scoping, tool inspection, and synchronized Audio Deck playback.*
<p align="center">
  <img src="screenshots/LLM_chat.png" alt="Scanner Intelligence Console" width="95%">
</p>

### Database Workbench
*Full-bleed explorer for Transmissions, Entity Classification (`span_store` & `entity_observations`), Incidents, and Fine-Tuning Datasets with CSV/ZIP export.*
<p align="center">
  <img src="screenshots/database_manager.png" alt="Database Workbench" width="95%">
</p>

---

## Core Capabilities

### Specialized Public Safety Transcription
- **Pre-Tuned Foundation Models:** Ships configured for **`xxbubziexx/scanscribe-public-safety-radio-v1.0.0`** (with **`openai/whisper-small`** available as the standard Whisper option).
- **Voice Activity Detection (VAD) & Silence Gate:** Silero VAD removes radio dead-air and noise-floor squelch before transcription, saving compute time.
- **Hardware Acceleration & VRAM Safety:** Supports multi-threaded **CPU** and **NVIDIA GPU** (CUDA FP16) with unconditional VRAM reclamation on failure paths and deterministic decoding.
- **Exact Vocabulary Alignment:** Validates tokenizer vocabulary alignment to avoid token-shift corruption.

### Command Center & Live Mapping
- **Interactive Mapping:** Powered by Leaflet with OpenStreetMap Nominatim geocoding (zero external API keys required).
- **Draggable Pins & Reverse-Geocoding:** Reposition any incident marker directly on the map to recalculate coordinates and street addresses.
- **Type-Ahead Address Search & Highway Corridors:** Locate landmarks, intersections, and directional highway dispatches (e.g., *"Southbound US Highway 67"*) within jurisdictional boundaries.
- **Custom Landmark Aliases:** Map local dispatch slang (e.g., *"Walmart North"*, *"Mile Marker 112"*) to real street addresses in `config.yml`.
- **Inline Audio Playback:** Play the original radio transmission directly on map markers and feed cards.

### Incident NER & Optional LLM Routing
- **Multi-Task ModernBERT & Token NER:** Extracts units, locations, street addresses, event types, statuses, and time mentions alongside 7-class sequence classification.
- **Single-Pass LLM Router:** Optional routing via OpenRouter or local Ollama instances to execute `CREATE`, `ATTACH`, `CLOSE`, or `BROADCAST` lifecycle actions, or run in `ner_only: true` mode without an LLM.
- **Known Units & Rule Guards:** Enforces configured unit rosters and talkgroup monitoring rules to prevent hallucinated callsigns.

### Intel Console & Audio Deck
- **Natural Language Traffic Queries:** Query indexed transmissions in plain English (e.g., *"What did unit 112 do today?"*, *"List all pursuit calls from today"*).
- **Autonomous Time Scope Engine:** Constrains queries to explicit local time windows for fast retrieval.
- **Synchronized Audio Citations:** Responses link directly to transmission badges (`[TX #...]`) and scoped playlists in the slide-out Audio Deck.
- **Tool & Reasoning Inspection:** Expandable accordions inspect reasoning traces and database tool calls.

### Dataset Studio & Fine-Tuning Export
- **In-Browser Review Station:** Listen to original audio alongside ASR transcripts, edit corrections, and mark verified entries.
- **Hugging Face Dataset Export:** Exports reviewed audio clips and `metadata.csv` (including configured radio metadata columns) ready for Whisper fine-tuning.

### Unified Architecture
- **Single Consolidated SQLite Database:** Accounts, settings, transcripts, spans, observations, and incidents live in `data/scanscribe.db` in WAL mode, managed strictly via Alembic migrations.
- **Modern React SPA:** Built with React 19, TypeScript, Vite, and Tailwind CSS v4.
- **Real-Time WebSockets:** Pushes new transcriptions and incident updates to connected clients as soon as processing completes.
- **Role-Based Access & Persistent Sessions:** JWT authentication with automatic admin claim on first registration, SlowAPI rate limiting, and non-expiring sessions until explicit logout.

---

## 1-Minute Quick Start (Native Station)

ScanScribe runs natively on **Windows** and **Linux** with zero manual dependency configuration. An isolated Python environment is automatically bootstrapped using Astral `uv`.

### Option A: One-Line Automated Install

**Windows (PowerShell):**
```powershell
# Interactive (prompts for Native Station or Docker Compose):
irm https://raw.githubusercontent.com/xxbubziexx/ScanScribe/main/install.ps1 | iex

# Or non-interactive Docker Compose deployment:
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/xxbubziexx/ScanScribe/main/install.ps1))) -Docker -NonInteractive
```

**Linux / Ubuntu Server (Bash):**
```bash
# Interactive (prompts for Native Station or Docker Compose):
curl -fsSL https://raw.githubusercontent.com/xxbubziexx/ScanScribe/main/install.sh | bash

# Or direct Docker Compose deployment:
curl -fsSL https://raw.githubusercontent.com/xxbubziexx/ScanScribe/main/install.sh | bash -s -- --docker
```

### Option B: Clone & Run Interactively
```bash
git clone https://github.com/xxbubziexx/ScanScribe.git
cd ScanScribe

# On Windows (select Native Station or Docker):
.\install.ps1

# On Linux (select Native Station or Docker):
./install.sh
```

*(For manual Docker homelab, Unraid, or TrueNAS configuration, see [`docker/README.md`](docker/README.md).)*

### What the Installer Automates
- [x] Bootstraps isolated Python 3.11 runtime using Astral `uv` (never touches system Python).
- [x] Detects hardware capabilities and configures multi-threaded CPU or NVIDIA CUDA acceleration.
- [x] Prepares the web onboarding flow and downloads/verifies the Whisper ASR and Incident NER models.
- [x] Generates a cryptographic `SECRET_KEY` and initializes `data/scanscribe.db` (`alembic upgrade head`).
- [x] Publishes the cross-platform `scanscribe` CLI command onto `PATH`.
- [x] Registers an automated background service (Windows Task Scheduler or Linux `systemd` user service).

> **First-Time Web Setup:** No default administrator credentials are seeded. Open the web UI (`http://localhost:8000`) and complete the onboarding wizard — the first account registered is granted administrator privileges automatically.

---

## Service Management & CLI Palette

Once installed, manage ScanScribe from any terminal:

```bash
scanscribe start     # Start ScanScribe background service
scanscribe stop      # Gracefully stop running server and workers
scanscribe restart   # Restart server with updated configuration
scanscribe status    # Health check, active PID, port, and update notification
scanscribe logs      # Live tail consolidated system logs
scanscribe open      # Open Command Center in default browser (http://localhost:8000)
scanscribe update    # Create pre-update backup, pull latest release, and sync dependencies
scanscribe uninstall # Clean uninstall (preserves database, recordings, and models)
```

### Additional CLI Commands
```bash
# Automated non-interactive install
python -m app.cli setup --cpu --yes --start

# Database migration
python -m app.cli migrate

# Retention dry-run / apply from CLI
python -m app.services.retention --days 30
python -m app.services.retention --days 30 --apply --vacuum

# Complete purge (removes recordings, database, models, and configs)
scanscribe uninstall --purge
```

---

## System Architecture

```mermaid
flowchart TD
    subgraph Ingestion
        A[SDRTrunk / ProScan] -->|WAV / MP3| B[ingest/ Directory]
        C[Uploader Client] -->|HTTP POST| B
    end

    subgraph Audio Processing
        B --> D[Directory Watcher & Queue Worker]
        D --> E[Silero Voice Activity Detection]
        E -->|Silence Trimmed Audio| F[Transcription Engine]
        F -->|PyTorch / CUDA| G[Whisper STT Model]
    end

    subgraph Intelligence Pipeline
        G --> H[Incident NER & Classification Engine]
        H -->|Entities & 7-Class Label| I[Single-Pass LLM Router]
        I -->|OpenRouter / Ollama| J[Incident Thread Manager]
        J --> K[Nominatim Geocoder]
    end

    subgraph Storage & Presentation
        G --> L[(Unified DB: data/scanscribe.db)]
        J --> L
        K --> L
        L --> M[FastAPI Application]
        M -->|WebSocket & REST| N[React SPA]
    end
```

---

## Audio Ingestion & Scanner Setup

### 1. Ingest Directory
Point your SDR receiver or scanner software to save audio into the configured ingest folder (default: `C:\ScanScribe\ingest` on Windows, `~/scanscribe/ingest` on Linux).

### 2. Scanner Software Configurations

#### SDRTrunk & Trunk Recorder
Supported natively out of the box. Standard radio metadata tags (`talkgroup`, `radio_id`, `radio_alias`, `system_name`) are parsed automatically and can be customized in **Settings -> File Metadata & Unit IDs**.

#### ProScan
To maximize metadata capture (talkgroups, channel names, and timestamps), configure ProScan logging:
1. **Filename Format:** `%TT %D %C` *(enables precise timestamp extraction from filename)*
2. **Title (TIT2) Tag:** `%TG %G %C` *(enables talkgroup, system, and channel extraction)*

### 3. Remote Scanning via ScanScribe Uploader Client
If your radio scanner runs on a dedicated receiver PC, use the companion [ScanScribe Uploader Client](https://github.com/xxbubziexx/Scanscribe-Uploader-Client) to verify file stability and stream recordings over HTTP to your central ScanScribe node.

---

## Configuration Reference

### Environment Variables (`.env`)

| Variable | Description | Default |
|---|---|---|
| `SECRET_KEY` | Cryptographic secret for signing JWT auth tokens | *(Auto-generated)* |
| `TZ` | Server local timezone (e.g. `America/Chicago`, `UTC`) | `America/Chicago` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Session timeout in minutes (`0` = sessions do not expire) | `0` |
| `OPENROUTER_API_KEY` | API key for OpenRouter LLM routing | *(Optional)* |
| `OPENROUTER_BASE_URL` | Endpoint root for OpenRouter | `https://openrouter.ai/api/v1` |
| `OPENROUTER_MODEL` | Default model identifier for events routing | `google/gemini-2.5-flash` |
| `GEOCODE_PROVIDER` | Geocoding service (`nominatim`, `google`, `mapbox`) | `nominatim` |

*No default admin credentials are seeded in `.env`; the first account registered via the web UI is granted administrator rights automatically.*

### Key Settings in `config.yml`

```yaml
# Whisper Transcription
model:
  name: "scanscribe-public-safety-radio-v1.0.0"  # scanscribe-public-safety-radio-v1.0.0 or whisper-small
  device: "cpu"                                   # cpu or cuda
  workers: 4                                      # Concurrency threads for transcription

# Incident Intelligence Pipeline
events_pipeline:
  enabled: true
  ner_only: false                                 # true = run ModernBERT NER without LLM routing
  ner_model_path: "./models/incident_ner_v1"
  auto_close_stale_seconds: 3600                  # Close inactive threads after 1 hour

# LLM Routing
openrouter:
  api_key: ""                                     # Or specify in .env
  model_name: "google/gemini-2.5-flash"           # e.g. google/gemini-2.5-flash or nvidia/nemotron-3.5-super-vl:free

# Landmark Aliases (Local Slang Resolution)
landmarks:
  "walmart north": "2150 N Main St, Springfield, IL"
  "high school": "100 Eagle Way, Springfield, IL"

# Storage Retention
storage:
  retention_days: 0                               # 0 = keep all recordings forever
  sanitize_audio_filenames: true                  # Sanitize unsafe chars/reserved names on ingest & upload
```

---

## Containerized Deployment (Docker)

ScanScribe supports isolated container deployment with Docker & Docker Compose (run from the repository root):

```bash
# Copy compose profile (CPU or GPU) and starter config from repo root:
cp docker/docker-compose.cpu.example docker-compose.yml
# Or for NVIDIA GPU: cp docker/docker-compose.gpu.example docker-compose.yml
cp config.yml.example config.yml
cp .env.example .env

# Build and start container stack:
docker compose up -d --build
```

For complete instructions on Docker environment setup, GPU drivers, and volume mappings, see [`docker/README.md`](docker/README.md).

---

## Hardware Recommendations

| Component | Minimum (CPU) | Recommended (CPU) | Recommended (GPU) |
|---|---|---|---|
| **Processor** | 4-Core x86_64 | 8-Core Intel / AMD | 6+ Core CPU |
| **Memory** | 8 GB RAM | 16 GB RAM | 16 GB RAM |
| **Graphics** | N/A | N/A | NVIDIA GPU (6 GB+ VRAM, Pascal or newer) |
| **Disk Space** | 10 GB free | 50 GB+ SSD | 50 GB+ NVMe SSD |
| **OS** | Windows 10/11, Ubuntu 20.04+ | Windows 11, Ubuntu 22.04+ | Windows 11, Ubuntu 22.04+ |

---

## Contributing & Development

```bash
# Clone the repository
git clone https://github.com/xxbubziexx/ScanScribe.git
cd ScanScribe

# Install dev dependencies with uv
uv venv
uv pip install -r requirements.txt
uv pip install --no-deps -e .
uv pip install "pytest>=8.3.0" "pytest-asyncio>=0.24.0"

# Run backend test suite
pytest

# Frontend development (React SPA)
cd app/frontend
npm install
npm run dev
```

*(See [`app/frontend/README.md`](app/frontend/README.md) for frontend build and test commands.)*

---

## License

Proprietary — ScanScribe Project
All rights reserved.
