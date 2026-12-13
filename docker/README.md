# ScanScribe Docker Deployment

While ScanScribe is also distributed as a native station installer with an isolated `uv` environment, Docker Compose is the primary deployment path for 24/7 Ubuntu production/edge nodes, homelabs, TrueNAS SCALE, and Unraid.

---

## Key Features of ScanScribe Docker
- **Self-Migrating Startup:** `docker/entrypoint.sh` automatically runs `alembic upgrade head` on container boot.
- **Bind-Mounted Application Code (`./app`):** Application code and compiled frontend assets are bind-mounted alongside `./data`, `./config.yml`, `./models`, `./logs`, and `./ingest`, so code edits take effect cleanly on `docker compose restart`.
- **Frontend Asset Resilience:** Pre-built React command center assets in `/opt/frontend_dist` act as a container fallback if `./app/frontend/dist` is absent.
- **PyTorch Memory Guarding:** Configured with `shm_size: 2gb` and graceful stop timeouts (`stop_grace_period: 30s`) to prevent PyTorch CUDA OOM or bus errors and let in-flight transcriptions drain cleanly.
- **Unified Dependencies:** Builds directly from root `requirements.txt` with official PyTorch wheels (CPU or CUDA 12.4).

---

## v2.2.0 Operational Highlights
- **Sharded Audio Storage, DB Compaction & Clean Retention:** New recordings are saved under `audio_storage/YYYY/MM/DD/`, with unconditional path-traversal hardening on `POST /api/upload/audio`, collision-safe archival, and a configurable `storage.sanitize_audio_filenames` toggle in `Settings -> Storage & Retention`. Run `POST /api/maintenance/optimize-db` (`checkpoint`/`vacuum`/`optimize`) or `POST /api/maintenance/purge` (admin-only, supports `dry_run` and `vacuum`), or invoke retention directly inside the container:
  ```bash
  docker compose exec scanscribe python -m app.services.retention --days 30          # dry run
  docker compose exec scanscribe python -m app.services.retention --days 30 --apply  # execute
  ```
- **Operational Health Alerts:** Stateful Notification Center evaluators surface `disk_critical`, `watcher_fault`, `cuda_oom_streak`, `model_load_fail`, `openrouter_limit`, `queue_backlog`, `feed_silence`, `sqlite_bloat`, and post-purge summaries via `GET /api/notifications` (`Settings -> Notifications`).
- **Persistent Login Sessions:** `ACCESS_TOKEN_EXPIRE_MINUTES` now defaults to `0` (sessions do not time out automatically until explicit logout).
- **First-Run Web Onboarding:** Fresh installs boot without seeded default credentials; visit the web UI to claim the first admin account and complete setup before models load.
- **Multi-Task ModernBERT & NER-Only Mode:** Supports joint 7-class sequence classification + token NER, and `events_pipeline.ner_only: true` for running NER without an LLM router.
- **Alembic Upgrade Note (Existing Live Nodes):** Before pulling a release with new database migrations, take a copy of `data/scanscribe.db` (`cp data/scanscribe.db data/scanscribe.db.bak`). If upgrading an older pre-Alembic database that lacks an `alembic_version` table, stamp the current revision (`docker compose exec scanscribe alembic stamp head`) before running `alembic upgrade head`.

---

## Quick Start via Installer

You can deploy Docker automatically using the ScanScribe station installer:
- **Linux:** `curl -fsSL https://raw.githubusercontent.com/xxbubziexx/ScanScribe/main/install.sh | bash -s -- --docker`
- **Windows:** `irm https://raw.githubusercontent.com/xxbubziexx/ScanScribe/main/install.ps1 | iex` *(Select Docker)*

---

## Manual Deployment

### CPU Deployment

1. Copy the CPU compose template and initial configuration:
   ```bash
   cp docker/docker-compose.cpu.example docker-compose.yml
   cp config.yml.example config.yml
   cp .env.example .env
   ```
2. Generate a secure `SECRET_KEY` in `.env`:
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
3. Verify `model.device: cpu` in `config.yml`.
4. Start the stack:
   ```bash
   docker compose up -d --build
   ```

---

### GPU Deployment (NVIDIA CUDA)

Requires an NVIDIA GPU with the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html).

1. Copy the GPU compose template and initial configuration:
   ```bash
   cp docker/docker-compose.gpu.example docker-compose.yml
   cp config.yml.example config.yml
   cp .env.example .env
   ```
2. Set `model.device: cuda` in `config.yml`.
3. Start the stack:
   ```bash
   docker compose up -d --build
   ```

---

## Pulling Updates from GitHub

When a new ScanScribe release is published, back up your database and update your container stack:

```bash
cp data/scanscribe.db data/scanscribe.db.bak
git pull origin main
docker compose up -d --build
```

The multi-stage build recompiles any React frontend updates, and `docker/entrypoint.sh` applies Alembic database migrations on startup.

---

## Useful Docker Commands

- **View Live Logs:**
  ```bash
  docker compose logs -f scanscribe
  ```
- **Run ScanScribe CLI inside container:**
  ```bash
  docker compose exec scanscribe scanscribe --help
  docker compose exec scanscribe scanscribe status
  ```
- **Restart Container (picks up `./app` edits without rebuilding):**
  ```bash
  docker compose restart scanscribe
  ```
- **Stop Stack:**
  ```bash
  docker compose down
  ```
