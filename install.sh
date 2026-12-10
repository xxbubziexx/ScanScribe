#!/usr/bin/env bash
# ==============================================================================
# ScanScribe Native Linux / macOS Installer
# ==============================================================================
set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-$HOME/scanscribe}"
INGEST_DIR="${INGEST_DIR:-$INSTALL_DIR/ingest}"
MODE="${MODE:-cpu}"
RAM="${RAM:-8}"
WORKERS="${WORKERS:-0}"
PORT="${PORT:-8000}"
MODEL="${MODEL:-}"
AUTOSTART="${AUTOSTART:-true}"
CUSTOM_MODEL_URL="${CUSTOM_MODEL_URL:-}"
NER_MODEL="${NER_MODEL:-xxbubziexx/incident_NER_public-safety_v1.0.0}"
OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-}"
BRANCH="${BRANCH:-main}"
NON_INTERACTIVE="${NON_INTERACTIVE:-false}"
DEPLOY_METHOD="${DEPLOY_METHOD:-native}"

# Parse command line flags if passed
while [[ $# -gt 0 ]]; do
  case $1 in
    --docker) DEPLOY_METHOD="docker"; shift ;;
    --native) DEPLOY_METHOD="native"; shift ;;
    --install-dir) INSTALL_DIR="$2"; shift 2 ;;
    --ingest-dir) INGEST_DIR="$2"; shift 2 ;;
    --mode) MODE="$2"; shift 2 ;;
    --ram) RAM="$2"; shift 2 ;;
    --workers) WORKERS="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --ner-model) NER_MODEL="$2"; shift 2 ;;
    --openrouter-key) OPENROUTER_API_KEY="$2"; shift 2 ;;
    --autostart) AUTOSTART="$2"; shift 2 ;;
    --custom-model-url) CUSTOM_MODEL_URL="$2"; shift 2 ;;
    --branch) BRANCH="$2"; shift 2 ;;
    --non-interactive|--silent|-y) NON_INTERACTIVE="true"; shift ;;
    *) shift ;;
  esac
done

echo ""
echo "============================================================"
echo "          ScanScribe Native Linux Station Installer         "
echo "        AI-Powered Public Safety Radio Transcription        "
echo "============================================================"
echo ""

# Hardware Auto-detection for intelligent recommendations
DETECTED_GPU="false"
if command -v nvidia-smi &>/dev/null; then
  DETECTED_GPU="true"
fi

DETECTED_CORES=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)
RECOMMENDED_WORKERS=$(( DETECTED_CORES > 8 ? 8 : (DETECTED_CORES < 2 ? 2 : DETECTED_CORES) ))
RECOMMENDED_MODE=$([ "$DETECTED_GPU" = "true" ] && echo "cuda" || echo "cpu")

prompt_user() {
  local prompt_text="$1"
  local default_val="$2"
  local default_hint="${3:-}"
  local hint="$default_val"
  if [ -n "$default_hint" ]; then
    hint="$default_val ($default_hint)"
  fi
  echo -e "\033[1;37m$prompt_text\033[0m" >&2
  echo -e "   \033[0;90m[Default: $hint] -> Press ENTER to keep default\033[0m" >&2
  local user_val=""
  read -r -p "   Selection: " user_val
  if [ -z "$user_val" ]; then
    echo -e "   \033[0;32m-> Kept default: $default_val\033[0m" >&2
    echo "$default_val"
  else
    echo -e "   \033[0;36m-> Selected: $user_val\033[0m" >&2
    echo "$user_val"
  fi
}

if [ -t 0 ] && [ "$NON_INTERACTIVE" != "true" ]; then
  echo "============================================================"
  echo "               Interactive Installation Setup               "
  echo "============================================================"
  echo "  Tip: Press ENTER on any prompt to accept the recommended default."
  echo ""

  # 1. Deployment Architecture
  echo "1. Deployment Architecture:"
  echo "   [1] Native Linux Station (Recommended: bare-metal Python venv, systemd service, native CLI)"
  echo "   [2] Docker Compose Stack (Containerized: auto-managed containers, self-migrating, isolated volumes)"
  DEPLOY_CHOICE=$(prompt_user "   Choose deployment method [1-2]" "1" "Native Linux Station")
  if [ "$DEPLOY_CHOICE" = "2" ] || [ "$DEPLOY_CHOICE" = "docker" ]; then
    DEPLOY_METHOD="docker"
  else
    DEPLOY_METHOD="native"
  fi
  echo ""

  # 2. Install Directory
  INSTALL_DIR=$(prompt_user "2. Installation Directory" "$INSTALL_DIR")
  echo ""

  # 2. Ingest Directory
  DEFAULT_INGEST="${INGEST_DIR:-$INSTALL_DIR/ingest}"
  INGEST_DIR=$(prompt_user "2. Scanner Audio Ingest Directory (SDRTrunk/ProScan recordings)" "$DEFAULT_INGEST")
  echo ""

  # 3. Compute Mode
  DEFAULT_MODE="${MODE:-$RECOMMENDED_MODE}"
  MODE_HINT=$([ "$DETECTED_GPU" = "true" ] && echo "NVIDIA GPU detected" || echo "CPU mode detected")
  MODE_CHOICE=$(prompt_user "3. Hardware Acceleration Mode (cpu / cuda)" "$DEFAULT_MODE" "$MODE_HINT")
  MODE=$([ "$MODE_CHOICE" = "cuda" ] && echo "cuda" || echo "cpu")
  echo ""

  # 4. Whisper Model
  echo "4. Whisper Speech-to-Text Model:"
  echo "   [1] xxbubziexx/scanscribe-public-safety-radio-v1.0.0  (ScanScribe Public Safety Radio v1.0.0 - Recommended Default)"
  echo "   [2] sepiaapps/whisper-small.en-police-radio           (Police Radio Fine-Tune)"
  echo "   [3] openai/whisper-small.en                           (OpenAI Whisper Small English)"
  MODEL_CHOICE=$(prompt_user "   Choose model [1-3]" "1" "xxbubziexx/scanscribe-public-safety-radio-v1.0.0")

  case "$MODEL_CHOICE" in
    2|whisper-small.en-police-radio|sepiaapps/whisper-small.en-police-radio)
      MODEL="whisper-small.en-police-radio"
      CUSTOM_MODEL_URL="sepiaapps/whisper-small.en-police-radio"
      ;;
    3|whisper-small.en|openai/whisper-small.en)
      MODEL="whisper-small.en"
      CUSTOM_MODEL_URL="openai/whisper-small.en"
      ;;
    whisper-small|openai/whisper-small)
      MODEL="whisper-small"
      CUSTOM_MODEL_URL="openai/whisper-small"
      ;;
    *)
      MODEL="scanscribe-public-safety-radio-v1.0.0"
      CUSTOM_MODEL_URL="xxbubziexx/scanscribe-public-safety-radio-v1.0.0"
      ;;
  esac
  echo ""

  # 5. Incident NER Model
  echo "5. Public Safety Incident Entity Extraction (NER):"
  echo "   [1] xxbubziexx/incident_NER_public-safety_v1.0.0  (Recommended Default: Multi-Task ModernBERT NER)"
  echo "   [2] xxbubziexx/incident_ner_v1                    (Legacy BERT NER)"
  echo "   [3] Custom Hugging Face model ID or path"
  echo "   [4] None (Disable NER)"
  NER_CHOICE=$(prompt_user "   Choose NER option [1-4]" "1" "xxbubziexx/incident_NER_public-safety_v1.0.0")

  case "$NER_CHOICE" in
    1)
      NER_MODEL="xxbubziexx/incident_NER_public-safety_v1.0.0"
      ;;
    2)
      NER_MODEL="xxbubziexx/incident_ner_v1"
      ;;
    3)
      NER_MODEL=$(prompt_user "   Enter NER model repository ID or path" "xxbubziexx/incident_NER_public-safety_v1.0.0")
      ;;
    4)
      NER_MODEL=""
      ;;
    *)
      NER_MODEL="$NER_CHOICE"
      ;;
  esac
  echo ""

  # 6. OpenRouter API Key (Optional)
  echo "6. OpenRouter LLM API Key (Optional for Incident Intelligence Pipeline):"
  echo "   Powers real-time dispatch incident routing, clustering, and thread summaries."
  echo "   Leave blank and press ENTER to skip (can be configured anytime in Settings)."
  read -r -p "   OpenRouter API Key (Optional): " OPENROUTER_INPUT || true
  if [ -n "${OPENROUTER_INPUT:-}" ]; then
    OPENROUTER_API_KEY="$(echo "$OPENROUTER_INPUT" | tr -d ' ')"
    echo "   -> Configured OpenRouter API Key"
  else
    OPENROUTER_API_KEY=""
    echo "   -> Skipped (can be configured later in Web Dashboard)"
  fi
  echo ""

  # 7. Worker Threads
  DEFAULT_WORKERS=$([ "$WORKERS" -gt 0 ] && echo "$WORKERS" || echo "$RECOMMENDED_WORKERS")
  WORKERS=$(prompt_user "7. Parallel Worker Threads (transcription concurrency)" "$DEFAULT_WORKERS" "Auto-detected $DETECTED_CORES CPU cores")
  echo ""

  # 8. Web Port
  DEFAULT_PORT=$([ "$PORT" -gt 0 ] && echo "$PORT" || echo "8000")
  PORT=$(prompt_user "8. Web Dashboard Port" "$DEFAULT_PORT")
  echo ""

  # Confirmation Summary
  echo ""
  echo "============================================================"
  echo "              Installation Profile Confirmation            "
  echo "============================================================"
  echo "  Deployment Target : $([ "$DEPLOY_METHOD" = "docker" ] && echo 'Docker Compose Stack' || echo 'Native Linux Station')"
  echo "  Install Directory : $INSTALL_DIR"
  echo "  Ingest Directory  : $INGEST_DIR"
  echo "  Compute Mode      : $MODE"
  echo "  Whisper Model     : $MODEL"
  echo "  Incident NER      : ${NER_MODEL:-Disabled}"
  echo "  OpenRouter API    : $([ -n "$OPENROUTER_API_KEY" ] && echo 'Configured' || echo 'Skipped / None')"
  echo "  Worker Threads    : $WORKERS"
  echo "  Web Port          : $PORT"
  echo "============================================================"
  CONFIRM=$(prompt_user "Proceed with installation? (Y/N)" "Y")
  if [[ "$CONFIRM" =~ ^[Nn] ]]; then
    echo "[-] Installation cancelled by user."
    exit 0
  fi
  echo ""
else
  # Non-interactive defaults
  case "${MODEL:-}" in
    whisper-small.en-police-radio|sepiaapps/whisper-small.en-police-radio)
      MODEL="whisper-small.en-police-radio"
      CUSTOM_MODEL_URL="sepiaapps/whisper-small.en-police-radio"
      ;;
    whisper-small.en|openai/whisper-small.en)
      MODEL="whisper-small.en"
      CUSTOM_MODEL_URL="openai/whisper-small.en"
      ;;
    whisper-small|openai/whisper-small)
      MODEL="whisper-small"
      CUSTOM_MODEL_URL="openai/whisper-small"
      ;;
    *)
      MODEL="scanscribe-public-safety-radio-v1.0.0"
      CUSTOM_MODEL_URL="xxbubziexx/scanscribe-public-safety-radio-v1.0.0"
      ;;
  esac
  [ "$WORKERS" -le 0 ] && WORKERS=$RECOMMENDED_WORKERS
  [ -z "$INGEST_DIR" ] && INGEST_DIR="$INSTALL_DIR/ingest"
fi

PRE_INSTALL_BACKUP_DIR=""
INSTALL_RESTORE_ARMED="false"
EXISTING_SECRET_KEY=""
EXISTING_OPENROUTER_KEY=""

read_existing_env_keys() {
  local env_file="$INSTALL_DIR/.env"
  [ -f "$env_file" ] || return 0
  local line k v
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%%$'\r'}"
    case "$line" in
      \#*|"") continue ;;
      *=*)
        k="${line%%=*}"
        v="${line#*=}"
        v="${v#\"}"
        v="${v%\"}"
        v="${v#\'}"
        v="${v%\'}"
        if [ "$k" = "SECRET_KEY" ] && [ -n "$v" ] && [ "$v" != "changeme-generate-secret-key" ]; then
          EXISTING_SECRET_KEY="$v"
        elif [ "$k" = "OPENROUTER_API_KEY" ] && [ -n "$v" ]; then
          EXISTING_OPENROUTER_KEY="$v"
        fi
        ;;
    esac
  done < "$env_file"
}

restore_install_backup() {
  if [ "$INSTALL_RESTORE_ARMED" != "true" ] || [ -z "$PRE_INSTALL_BACKUP_DIR" ] || [ ! -d "$PRE_INSTALL_BACKUP_DIR" ]; then
    return 0
  fi
  INSTALL_RESTORE_ARMED="false"
  echo "" >&2
  echo "[*] Failsafe: restoring database and configuration from $PRE_INSTALL_BACKUP_DIR..." >&2

  local py_bin=""
  if [ -x "$INSTALL_DIR/.venv/bin/python" ]; then
    py_bin="$INSTALL_DIR/.venv/bin/python"
  elif command -v python3 &>/dev/null; then
    py_bin="python3"
  fi

  if [ -n "$py_bin" ] && [ -f "$INSTALL_DIR/app/db_backup.py" ]; then
    if PYTHONPATH="$INSTALL_DIR" "$py_bin" -m app.db_backup restore "$PRE_INSTALL_BACKUP_DIR" --install-dir "$INSTALL_DIR"; then
      return 0
    fi
  fi

  if [ -f "$PRE_INSTALL_BACKUP_DIR/scanscribe.db" ]; then
    mkdir -p "$INSTALL_DIR/data"
    rm -f "$INSTALL_DIR/data/scanscribe.db-wal" "$INSTALL_DIR/data/scanscribe.db-shm" "$INSTALL_DIR/data/scanscribe.db-journal"
    cp -f "$PRE_INSTALL_BACKUP_DIR/scanscribe.db" "$INSTALL_DIR/data/scanscribe.db"
  fi
  if [ -f "$PRE_INSTALL_BACKUP_DIR/config.yml" ]; then
    cp -f "$PRE_INSTALL_BACKUP_DIR/config.yml" "$INSTALL_DIR/config.yml"
  fi
  if [ -f "$PRE_INSTALL_BACKUP_DIR/.env" ]; then
    cp -f "$PRE_INSTALL_BACKUP_DIR/.env" "$INSTALL_DIR/.env"
    chmod 600 "$INSTALL_DIR/.env" || true
  fi
  echo "[✓] Failsafe restore completed from $PRE_INSTALL_BACKUP_DIR" >&2
}

on_install_error() {
  local line_no="${1:-unknown}"
  echo "[X] Installer failed at line $line_no." >&2
  restore_install_backup
  exit 1
}

backup_existing_install() {
  local db_file="$INSTALL_DIR/data/scanscribe.db"
  local cfg_file="$INSTALL_DIR/config.yml"
  local env_file="$INSTALL_DIR/.env"

  if [ ! -f "$db_file" ] && [ ! -f "$cfg_file" ] && [ ! -f "$env_file" ]; then
    return 0
  fi

  read_existing_env_keys
  echo "[*] Existing ScanScribe data/config detected; creating pre-install backup..."

  local py_bin=""
  if [ -x "$INSTALL_DIR/.venv/bin/python" ]; then
    py_bin="$INSTALL_DIR/.venv/bin/python"
  elif command -v python3 &>/dev/null; then
    py_bin="python3"
  fi

  if [ -n "$py_bin" ] && [ -f "$INSTALL_DIR/app/db_backup.py" ]; then
    local manifest_json=""
    if manifest_json=$(PYTHONPATH="$INSTALL_DIR" "$py_bin" -m app.db_backup backup --reason install --install-dir "$INSTALL_DIR" --json); then
      PRE_INSTALL_BACKUP_DIR=$("$py_bin" -c 'import json,sys; d=json.loads(sys.stdin.read()); print(d.get("snapshot_dir","") if d else "")' <<< "$manifest_json")
    else
      echo "[X] Pre-install backup failed; aborting without modifying installation." >&2
      exit 1
    fi
  elif [ -n "$py_bin" ]; then
    PRE_INSTALL_BACKUP_DIR=$("$py_bin" - "$INSTALL_DIR" <<'PYEOF'
import json, os, shutil, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1]).resolve()
db_path = root / "data" / "scanscribe.db"
cfg_path = root / "config.yml"
env_path = root / ".env"
backup_root = root / "data" / "backups"
backup_root.mkdir(parents=True, exist_ok=True)

total = 0
for p in (db_path, Path(f"{db_path}-wal"), cfg_path, env_path):
    if p.is_file():
        total += p.stat().st_size
if shutil.disk_usage(backup_root).free < int(total * 1.25) + 10 * 1024 * 1024:
    print("Insufficient disk space for pre-install backup", file=sys.stderr)
    sys.exit(1)

stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
snap = backup_root / f"pre-install-{stamp}"
idx = 2
while snap.exists():
    snap = backup_root / f"pre-install-{stamp}-{idx}"
    idx += 1
snap.mkdir(parents=True, exist_ok=False)
os.chmod(snap, 0o700)

files_meta = {"db": {"backed_up": False}, "config": {"backed_up": False}, "env": {"backed_up": False}}
try:
    if db_path.is_file():
        tmp = snap / "scanscribe.db.tmp"
        final = snap / "scanscribe.db"
        src = sqlite3.connect(str(db_path), timeout=15.0)
        dst = sqlite3.connect(str(tmp), timeout=15.0)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        chk = sqlite3.connect(str(tmp), timeout=15.0)
        try:
            rows = chk.execute("PRAGMA quick_check;").fetchall()
        finally:
            chk.close()
        if rows != [("ok",)]:
            raise RuntimeError(f"PRAGMA quick_check failed: {rows}")
        os.replace(tmp, final)
        files_meta["db"] = {"backed_up": True, "filename": "scanscribe.db", "size_bytes": final.stat().st_size, "quick_check": "ok"}
    if cfg_path.is_file():
        shutil.copy2(cfg_path, snap / "config.yml")
        files_meta["config"] = {"backed_up": True, "filename": "config.yml", "size_bytes": (snap / "config.yml").stat().st_size}
    if env_path.is_file():
        shutil.copy2(env_path, snap / ".env")
        os.chmod(snap / ".env", 0o600)
        files_meta["env"] = {"backed_up": True, "filename": ".env", "size_bytes": (snap / ".env").stat().st_size}
    manifest = {
        "snapshot_id": snap.name,
        "snapshot_dir": str(snap),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "reason": "install",
        "files": files_meta,
    }
    (snap / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
except Exception:
    shutil.rmtree(snap, ignore_errors=True)
    raise
print(str(snap))
PYEOF
)
  elif command -v sqlite3 &>/dev/null || [ ! -f "$db_file" ]; then
    local stamp
    stamp=$(date -u +%Y%m%d-%H%M%S)
    PRE_INSTALL_BACKUP_DIR="$INSTALL_DIR/data/backups/pre-install-$stamp"
    mkdir -p "$PRE_INSTALL_BACKUP_DIR"
    chmod 700 "$PRE_INSTALL_BACKUP_DIR" || true
    if [ -f "$db_file" ]; then
      sqlite3 "$db_file" ".backup '$PRE_INSTALL_BACKUP_DIR/scanscribe.db'"
      local qc
      qc=$(sqlite3 "$PRE_INSTALL_BACKUP_DIR/scanscribe.db" "PRAGMA quick_check;")
      if [ "$qc" != "ok" ]; then
        rm -rf "$PRE_INSTALL_BACKUP_DIR"
        echo "[X] SQLite backup integrity check failed ($qc); aborting." >&2
        exit 1
      fi
    fi
    [ -f "$cfg_file" ] && cp -p "$cfg_file" "$PRE_INSTALL_BACKUP_DIR/config.yml"
    if [ -f "$env_file" ]; then
      cp -p "$env_file" "$PRE_INSTALL_BACKUP_DIR/.env"
      chmod 600 "$PRE_INSTALL_BACKUP_DIR/.env" || true
    fi
    cat <<MANIFEST_EOF > "$PRE_INSTALL_BACKUP_DIR/manifest.json"
{
  "snapshot_id": "$(basename "$PRE_INSTALL_BACKUP_DIR")",
  "snapshot_dir": "$PRE_INSTALL_BACKUP_DIR",
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "reason": "install"
}
MANIFEST_EOF
  else
    echo "[X] Existing database found at $db_file but neither python3 nor sqlite3 CLI is available for a safe WAL backup." >&2
    exit 1
  fi

  if [ -n "$PRE_INSTALL_BACKUP_DIR" ] && [ -d "$PRE_INSTALL_BACKUP_DIR" ]; then
    echo "[✓] Pre-install backup created: $PRE_INSTALL_BACKUP_DIR"
    INSTALL_RESTORE_ARMED="true"
    trap 'on_install_error $LINENO' ERR
  fi
}

backup_existing_install

# 2. Source Code Setup
echo "[1/7] Fetching application code..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/app/main.py" ] && [ "$SCRIPT_DIR" != "$INSTALL_DIR" ]; then
  mkdir -p "$INSTALL_DIR"
  for item in "$SCRIPT_DIR"/*; do
    base_item="$(basename "$item")"
    case "$base_item" in
      .venv|data|logs|models|audio_storage|.env|config.yml)
        continue
        ;;
    esac
    cp -r "$item" "$INSTALL_DIR/"
  done
elif [ ! -f "$INSTALL_DIR/app/main.py" ]; then
  if command -v git &>/dev/null; then
    if [ ! -d "$INSTALL_DIR" ] || [ -z "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ]; then
      git clone -b "$BRANCH" https://github.com/xxbubziexx/scanscribe.git "$INSTALL_DIR"
    else
      TEMP_CLONE=$(mktemp -d)
      git clone -b "$BRANCH" https://github.com/xxbubziexx/scanscribe.git "$TEMP_CLONE"
      cp -r "$TEMP_CLONE"/. "$INSTALL_DIR/"
      rm -rf "$TEMP_CLONE"
    fi
  else
    mkdir -p "$INSTALL_DIR"
    curl -fsSL "https://github.com/xxbubziexx/scanscribe/archive/refs/heads/$BRANCH.tar.gz" | tar -xz -C "$INSTALL_DIR" --strip-components=1
  fi
fi

cd "$INSTALL_DIR"

# 3. Directory Creation
echo "[2/7] Creating directories..."
mkdir -p "$INSTALL_DIR/bin" "$INSTALL_DIR/data" "$INSTALL_DIR/logs" "$INSTALL_DIR/models" "$INSTALL_DIR/audio_storage" "$INGEST_DIR"

# Docker Deployment Route
if [ "$DEPLOY_METHOD" = "docker" ]; then
  echo ""
  echo "============================================================"
  echo "         Configuring Docker Compose Deployment              "
  echo "============================================================"

  # Verify Docker and Docker Compose
  if ! command -v docker &>/dev/null; then
    echo "[-] Error: Docker is not installed or not in PATH."
    echo "    Please install Docker Engine (https://docs.docker.com/engine/install/) and retry."
    exit 1
  fi

  DOCKER_COMPOSE_CMD="docker compose"
  if ! docker compose version &>/dev/null; then
    if command -v docker-compose &>/dev/null; then
      DOCKER_COMPOSE_CMD="docker-compose"
    else
      echo "[-] Error: Docker Compose is not available."
      echo "    Please install the Docker Compose plugin and retry."
      exit 1
    fi
  fi

  # Check if docker daemon is accessible
  if ! docker info &>/dev/null; then
    echo "[-] Error: Docker daemon is not accessible or not running."
    echo "    Make sure the docker daemon is running and your user has permission (e.g. 'sudo usermod -aG docker \$USER')."
    exit 1
  fi

  # Copy Docker compose template
  if [ "$MODE" = "cuda" ]; then
    echo "[*] Selecting NVIDIA CUDA GPU Docker Compose profile..."
    cp "$INSTALL_DIR/docker/docker-compose.gpu.example" "$INSTALL_DIR/docker-compose.yml"
  else
    echo "[*] Selecting CPU-optimized Docker Compose profile..."
    cp "$INSTALL_DIR/docker/docker-compose.cpu.example" "$INSTALL_DIR/docker-compose.yml"
  fi

  # Generate SECRET_KEY (preserve existing key if re-installing)
  if [ -n "$EXISTING_SECRET_KEY" ]; then
    SECRET_KEY="$EXISTING_SECRET_KEY"
  else
    SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))" 2>/dev/null || od -vN 32 -An -tx1 /dev/urandom 2>/dev/null | tr -d ' \n' || echo "scanscribe-secret-$(date +%s)")
  fi
  if [ -z "$OPENROUTER_API_KEY" ] && [ -n "$EXISTING_OPENROUTER_KEY" ]; then
    OPENROUTER_API_KEY="$EXISTING_OPENROUTER_KEY"
  fi

  # Create .env
  cat <<EOF > "$INSTALL_DIR/.env"
SECRET_KEY=$SECRET_KEY
ACCESS_TOKEN_EXPIRE_MINUTES=1440
OPENROUTER_API_KEY=$OPENROUTER_API_KEY
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=google/gemini-2.5-flash
INGEST_DIR=/app/ingest
OUTPUT_DIR=/app/audio_storage
LOG_DIR=/app/logs
DB_PATH=/app/data/scanscribe.db
CONFIG_PATH=/app/config.yml
EOF
  chmod 600 "$INSTALL_DIR/.env"

  # Prepare initial config.yml if not existing
  if [ ! -f "$INSTALL_DIR/config.yml" ]; then
    cp "$INSTALL_DIR/config.yml.example" "$INSTALL_DIR/config.yml"
    sed -i "s/name: scanscribe-public-safety-radio-v1\.0\.0/name: $MODEL/g" "$INSTALL_DIR/config.yml" 2>/dev/null || true
    sed -i -E "s/^([[:space:]]*device:[[:space:]]*)(cpu|cuda)/\1$MODE/" "$INSTALL_DIR/config.yml" 2>/dev/null || true
    sed -i "s/port: 8000/port: $PORT/g" "$INSTALL_DIR/config.yml" 2>/dev/null || true
    sed -i "s/workers: [0-9]*/workers: $WORKERS/g" "$INSTALL_DIR/config.yml" 2>/dev/null || true
    if [ -n "$OPENROUTER_API_KEY" ]; then
      sed -i "s/api_key: \"\"/api_key: \"$OPENROUTER_API_KEY\"/g" "$INSTALL_DIR/config.yml" 2>/dev/null || true
    fi
  fi

  # Build and start container stack
  echo "[*] Building and starting ScanScribe Docker stack..."
  $DOCKER_COMPOSE_CMD up -d --build

  INSTALL_RESTORE_ARMED="false"
  trap - ERR

  echo ""
  echo "============================================================"
  echo "      ScanScribe Docker Stack Deployed Successfully!        "
  echo "============================================================"
  echo "  Dashboard URL     : http://localhost:$PORT"
  echo "  First-Time Setup  : Open the URL above and register your first account (granted admin automatically)."
  echo "  Container Name    : scanscribe"
  echo "  Compose Directory : $INSTALL_DIR"
  echo ""
  echo "  Management Commands:"
  echo "    View live logs  : cd $INSTALL_DIR && $DOCKER_COMPOSE_CMD logs -f"
  echo "    Restart stack   : cd $INSTALL_DIR && $DOCKER_COMPOSE_CMD restart"
  echo "    Stop stack      : cd $INSTALL_DIR && $DOCKER_COMPOSE_CMD down"
  echo "    Pull updates    : cd $INSTALL_DIR && git pull && $DOCKER_COMPOSE_CMD up -d --build"
  echo "============================================================"
  exit 0
fi

# 4. Bootstrap UV
echo "[3/7] Setting up isolated Python runtime with uv..."
BIN_DIR="$INSTALL_DIR/bin"
UV_EXE="$BIN_DIR/uv"

if ! command -v uv &>/dev/null && [ ! -f "$UV_EXE" ]; then
  echo "    Downloading standalone uv..."
  curl -fsSL https://astral.sh/uv/install.sh | env CARGO_DIST_FORCE_INSTALL_DIR="$BIN_DIR" sh
fi

if command -v uv &>/dev/null; then
  UV_CMD="uv"
else
  UV_CMD="$UV_EXE"
fi

"$UV_CMD" python install 3.11 --quiet
"$UV_CMD" venv "$INSTALL_DIR/.venv" --python 3.11 --quiet
VENV_PY="$INSTALL_DIR/.venv/bin/python"

# 5. Install PyTorch & Dependencies
echo "[4/7] Installing AI transcription dependencies..."
if [ "$MODE" = "cuda" ]; then
  echo "    Installing CUDA 12.4 PyTorch..."
  "$UV_CMD" pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124 --python "$VENV_PY"
else
  echo "    Installing CPU PyTorch..."
  "$UV_CMD" pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --python "$VENV_PY"
fi

if [ -f "$INSTALL_DIR/requirements.txt" ]; then
  echo "    Installing application packages from requirements.txt..."
  "$UV_CMD" pip install -r "$INSTALL_DIR/requirements.txt" --python "$VENV_PY"
fi

if [ -f "$INSTALL_DIR/pyproject.toml" ]; then
  echo "    Registering ScanScribe package in virtual environment..."
  "$UV_CMD" pip install --no-deps -e "$INSTALL_DIR" --python "$VENV_PY"
fi

# Explicit safety guarantee: Ensure core web runtime is present
echo "    Verifying core runtime dependencies (uvicorn, fastapi, slowapi, alembic, httpx)..."
"$UV_CMD" pip install "uvicorn[standard]>=0.30.0" "fastapi>=0.115.0" "slowapi>=0.1.9" "alembic>=1.13.3" "httpx>=0.27.2" "transformers>=4.48.0" "huggingface-hub>=0.25.0" "pyyaml>=6.0" --python "$VENV_PY" --quiet



# 6. Check FFmpeg
echo "[5/7] Verifying FFmpeg..."
if ! command -v ffmpeg &>/dev/null; then
  echo "    FFmpeg not found - audio decoding fails without it."
  if command -v apt-get &>/dev/null && sudo -n true 2>/dev/null; then
    echo "    Installing ffmpeg via apt..."
    if sudo -n apt-get update -qq && sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg; then
      echo "    [+] FFmpeg installed: $(ffmpeg -version 2>/dev/null | head -1)"
    else
      echo "    [!] FFmpeg install failed - run: sudo apt install -y ffmpeg"
    fi
  elif command -v dnf &>/dev/null && sudo -n true 2>/dev/null; then
    echo "    Installing ffmpeg via dnf..."
    sudo -n dnf install -y ffmpeg-free >/dev/null 2>&1 || sudo -n dnf install -y ffmpeg >/dev/null 2>&1 \
      || echo "    [!] FFmpeg install failed - run: sudo dnf install -y ffmpeg"
  else
    echo "    [!] Install it manually: sudo apt install -y ffmpeg (Debian/Ubuntu)"
  fi
fi

# 7. Model Pre-download
echo "[6/7] Pre-loading Whisper model ($MODEL)..."
MODEL_DIR="$INSTALL_DIR/models/$MODEL"
if [ ! -d "$MODEL_DIR" ] || [ -z "$(ls -A "$MODEL_DIR" 2>/dev/null)" ]; then
  if [ -n "$CUSTOM_MODEL_URL" ]; then
    HF_REPO="$CUSTOM_MODEL_URL"
  elif [ "$MODEL" = "whisper-small.en-police-radio" ]; then
    HF_REPO="sepiaapps/whisper-small.en-police-radio"
  elif [ "$MODEL" = "whisper-small.en" ]; then
    HF_REPO="openai/whisper-small.en"
  elif [ "$MODEL" = "whisper-small" ]; then
    HF_REPO="openai/whisper-small"
  else
    HF_REPO="xxbubziexx/scanscribe-public-safety-radio-v1.0.0"
  fi
  "$VENV_PY" - <<EOF
import sys
from huggingface_hub import snapshot_download
print("[*] Downloading $HF_REPO...")
try:
    snapshot_download(repo_id="$HF_REPO", local_dir="$MODEL_DIR", ignore_patterns=['*.msgpack', '*.h5', '*.ot', '*.onnx'])
    print("[+] Model download complete!")
except Exception as e:
    print(f"[!] Model download warning: {e}", file=sys.stderr)
EOF
fi

# Pre-load Incident NER model
if [ -n "$NER_MODEL" ]; then
  echo "    Pre-loading Incident NER model ($NER_MODEL)..."
  NER_DIR_NAME=$(basename "$NER_MODEL")
  NER_DIR="$INSTALL_DIR/models/$NER_DIR_NAME"
  if [ ! -d "$NER_DIR" ] || [ -z "$(ls -A "$NER_DIR" 2>/dev/null)" ]; then
    "$VENV_PY" - <<EOF
import sys
from huggingface_hub import snapshot_download
print("[*] Downloading $NER_MODEL...")
try:
    snapshot_download(repo_id="$NER_MODEL", local_dir="$NER_DIR", ignore_patterns=['*.msgpack', '*.h5', '*.ot'])
    print("[+] Incident NER model download complete!")
except Exception as e:
    print(f"[!] Incident NER model download warning: {e}", file=sys.stderr)
EOF
  fi
else
  NER_DIR_NAME=""
fi

# 8. Configuration & Secrets
echo "[7/7] Generating station configuration and secrets..."
if [ -n "$EXISTING_SECRET_KEY" ]; then
  SECRET_KEY="$EXISTING_SECRET_KEY"
else
  SECRET_KEY="$("$VENV_PY" -c "import secrets; print(secrets.token_hex(32))")"
fi
if [ -z "$OPENROUTER_API_KEY" ] && [ -n "$EXISTING_OPENROUTER_KEY" ]; then
  OPENROUTER_API_KEY="$EXISTING_OPENROUTER_KEY"
fi
cat <<EOF > "$INSTALL_DIR/.env"
SECRET_KEY=$SECRET_KEY
PORT=$PORT
INGEST_DIR=$INGEST_DIR
OUTPUT_DIR=$INSTALL_DIR/audio_storage
LOG_DIR=$INSTALL_DIR/logs
DB_PATH=$INSTALL_DIR/data/scanscribe.db
CONFIG_PATH=$INSTALL_DIR/config.yml
# No admin credentials are seeded. Claim the install by registering the first account
# in the web UI; it is granted administrator rights automatically.
$([ -n "$OPENROUTER_API_KEY" ] && echo "OPENROUTER_API_KEY=$OPENROUTER_API_KEY")
PYTHONIOENCODING=utf-8
PYTHONUTF8=1
EOF
# The file holds the session-signing key and any API key: keep it to the owner.
chmod 600 "$INSTALL_DIR/.env"

if [ ! -f "$INSTALL_DIR/config.yml" ] && [ -f "$INSTALL_DIR/config.yml.example" ]; then
  cp "$INSTALL_DIR/config.yml.example" "$INSTALL_DIR/config.yml"
fi

"$VENV_PY" - <<EOF
import yaml
config_file = "$INSTALL_DIR/config.yml"
try:
    with open(config_file, "r") as f:
        data = yaml.safe_load(f) or {}
except Exception:
    data = {}
if "model" not in data:
    data["model"] = {}
data["model"]["name"] = "$MODEL"
data["model"]["path"] = "$INSTALL_DIR/models"
data["model"]["device"] = "$MODE"
data["model"]["workers"] = $WORKERS
if "events_pipeline" not in data:
    data["events_pipeline"] = {}
if "$NER_DIR_NAME":
    data["events_pipeline"]["ner_model_path"] = "$INSTALL_DIR/models/$NER_DIR_NAME"
    data["events_pipeline"]["enabled"] = True
else:
    data["events_pipeline"]["enabled"] = False
if "$OPENROUTER_API_KEY":
    if "openrouter" not in data:
        data["openrouter"] = {}
    data["openrouter"]["api_key"] = "$OPENROUTER_API_KEY"
with open(config_file, "w") as f:
    yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False)
EOF

chmod +x "$BIN_DIR/scanscribe"

# Publish the command system-wide. The .bashrc export below only reaches interactive
# login shells, so scripts, cron jobs and non-interactive SSH never saw `scanscribe`.
CLI_LINK="/usr/local/bin/scanscribe"
if sudo -n true 2>/dev/null; then
  if sudo -n ln -sf "$BIN_DIR/scanscribe" "$CLI_LINK"; then
    echo "[+] Installed command: $CLI_LINK"
  fi
else
  echo "[!] No passwordless sudo - skipping $CLI_LINK"
  echo "    Add it later with: sudo ln -sf \"$BIN_DIR/scanscribe\" $CLI_LINK"
fi

# Keep the export for this shell session and future interactive ones
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  echo "export PATH=\"$BIN_DIR:\$PATH\"" >> "$HOME/.bashrc"
  export PATH="$BIN_DIR:$PATH"
fi

echo ""
echo "============================================================"
echo "               Installation Complete!                       "
echo "============================================================"
echo ""

INSTALL_RESTORE_ARMED="false"
trap - ERR

# Autostart: install a system unit when asked for, otherwise start manually.
# This used to always spawn a detached process and never create a unit, so the installer
# advertised a systemd service it never wrote and nothing survived a reboot.
if [ "$AUTOSTART" = "true" ] && sudo -n true 2>/dev/null; then
  UNIT_PATH="/etc/systemd/system/scanscribe.service"
  sudo -n tee "$UNIT_PATH" >/dev/null <<UNIT_EOF
[Unit]
Description=ScanScribe - public safety radio transcription
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$(id -un)
Group=$(id -gn)
WorkingDirectory=$INSTALL_DIR
EnvironmentFile=$INSTALL_DIR/.env
ExecStart=$INSTALL_DIR/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips=*
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
UNIT_EOF
  sudo -n systemctl daemon-reload
  if sudo -n systemctl enable --now scanscribe.service; then
    echo "[+] systemd unit installed, enabled and started (survives reboot)"
  else
    echo "[!] Could not start scanscribe.service - check: journalctl -u scanscribe"
  fi
else
  if [ "$AUTOSTART" = "true" ]; then
    echo "[!] Autostart requested but no passwordless sudo - starting in the background."
    echo "    For boot persistence install a systemd unit for $INSTALL_DIR."
  fi
  "$BIN_DIR/scanscribe" start --port "$PORT"
fi

echo ""
echo "First-Time Web Setup:"
echo "  URL : http://localhost:$PORT"
echo "  Open the URL above and register your first account - it is granted administrator privileges automatically."
echo ""
echo "Commands:"
echo "  scanscribe status    - Check health and status"
echo "  scanscribe logs      - Live stream logs"
echo "  scanscribe stop      - Stop the background server"
echo "  scanscribe start     - Start the background server"
echo "  scanscribe update    - Pull updates, sync packages, and migrate database"

echo ""
