<#
.SYNOPSIS
    ScanScribe Native Windows One-Liner Installer
.DESCRIPTION
    Installs ScanScribe natively on Windows with isolated virtual environment,
    bundled FFmpeg, automated Whisper model download, CLI shims, and background service.
.EXAMPLE
    irm https://raw.githubusercontent.com/xxbubziexx/scanscribe/main/install.ps1 | iex
.EXAMPLE
    & .\install.ps1 -InstallDir "C:\ScanScribe" -IngestDir "D:\SDRTrunk\recordings" -Mode cuda -Ram 16
#>

[CmdletBinding()]
param(
    [string]$InstallDir = "C:\ScanScribe",
    [string]$IngestDir = "",
    [string]$Mode = "",
    [int]$Ram = 0,
    [string]$Model = "",
    [int]$Workers = 0,
    [int]$Port = 0,
    [Nullable[bool]]$AutoStart = $null,
    [string]$CustomModelUrl = "",
    [string]$NerModel = "",
    [string]$OpenRouterApiKey = "",
    [string]$Branch = "main",
    [string]$DeployMethod = "native",
    [switch]$Docker,
    [switch]$Native,
    [switch]$NonInteractive
)

if ($Docker) { $DeployMethod = "docker" }
if ($Native) { $DeployMethod = "native" }

$ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "         ScanScribe Native Windows Station Installer       " -ForegroundColor Cyan
Write-Host "       AI-Powered Public Safety Radio Transcription         " -ForegroundColor DarkCyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# Hardware Auto-detection for intelligent recommendations
$detectedGpu = $false
try {
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $detectedGpu = $true
    } elseif (Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object { $_.Name -like "*NVIDIA*" }) {
        $detectedGpu = $true
    }
} catch {
    $detectedGpu = $false
}

$detectedRam = 8
try {
    $totalMemoryBytes = (Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue).TotalPhysicalMemory
    if ($totalMemoryBytes) {
        $detectedRam = [math]::Round($totalMemoryBytes / 1GB)
    }
} catch {
    $detectedRam = 8
}

$detectedCores = $env:NUMBER_OF_PROCESSORS
if (-not $detectedCores) { $detectedCores = 4 }
$recommendedWorkers = [math]::Min([math]::Max(2, [int]$detectedCores), 8)
$recommendedMode = if ($detectedGpu) { "cuda" } else { "cpu" }

function Prompt-Setting {
    param(
        [string]$PromptText,
        [string]$DefaultVal,
        [string]$DefaultHint = ""
    )
    $hint = if ($DefaultHint) { "$DefaultVal ($DefaultHint)" } else { "$DefaultVal" }
    Write-Host "$PromptText" -ForegroundColor White
    Write-Host "   [Default: $hint] -> Press ENTER to keep default" -ForegroundColor DarkGray
    $inputVal = Read-Host "   Selection"
    if ([string]::IsNullOrWhiteSpace($inputVal)) {
        Write-Host "   -> Kept default: $DefaultVal" -ForegroundColor Green
        return $DefaultVal
    }
    Write-Host "   -> Selected: $($inputVal.Trim())" -ForegroundColor Cyan
    return $inputVal.Trim()
}

function Validate-DirectoryPath {
    param(
        [string]$PathValue,
        [string]$DefaultPath
    )
    if ([string]::IsNullOrWhiteSpace($PathValue)) {
        return $DefaultPath
    }
    $trimmed = $PathValue.Trim()
    if ($trimmed.StartsWith("irm") -or $trimmed.StartsWith("iex") -or $trimmed.StartsWith("http") -or $trimmed.Contains("|") -or $trimmed.Contains('"')) {
        Write-Host "    [!] Notice: Invalid path or accidental command paste detected." -ForegroundColor DarkYellow
        Write-Host "        Using default path: $DefaultPath" -ForegroundColor DarkYellow
        return $DefaultPath
    }
    try {
        $null = [System.IO.Path]::GetFullPath($trimmed)
        return $trimmed
    } catch {
        Write-Host "    [!] Notice: Invalid path syntax. Using default path: $DefaultPath" -ForegroundColor DarkYellow
        return $DefaultPath
    }
}

$isInteractive = (-not $NonInteractive) -and [Environment]::UserInteractive

if ($isInteractive) {
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "               Interactive Installation Setup               " -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Tip: Press ENTER on any prompt to accept the recommended default." -ForegroundColor Yellow
    Write-Host ""

    # 1. Deployment Architecture
    Write-Host "1. Deployment Architecture:" -ForegroundColor White
    Write-Host "   [1] Native Windows Station (Recommended: bare-metal Python venv, Task Scheduler service, native CLI)" -ForegroundColor Gray
    Write-Host "   [2] Docker Compose Stack (Containerized: auto-managed containers, self-migrating, isolated volumes)" -ForegroundColor Gray
    $deployChoice = Prompt-Setting -PromptText "   Choose deployment method [1-2]" -DefaultVal "1" -DefaultHint "Native Windows Station"
    if ($deployChoice -eq "2" -or $deployChoice.ToLower() -eq "docker") {
        $DeployMethod = "docker"
    } else {
        $DeployMethod = "native"
    }
    Write-Host ""

    # 2. Install Directory
    $rawInstall = Prompt-Setting -PromptText "2. Installation Directory" -DefaultVal $InstallDir
    $InstallDir = Validate-DirectoryPath -PathValue $rawInstall -DefaultPath $InstallDir
    Write-Host ""

    # 2. Ingest Directory
    $defaultIngest = if ($IngestDir) { $IngestDir } else { Join-Path $InstallDir "ingest" }
    $rawIngest = Prompt-Setting -PromptText "2. Scanner Audio Ingest Directory (SDRTrunk/ProScan recordings)" -DefaultVal $defaultIngest
    $IngestDir = Validate-DirectoryPath -PathValue $rawIngest -DefaultPath $defaultIngest
    Write-Host ""

    # 3. Compute Mode
    $defaultMode = if ($Mode) { $Mode.ToLower() } else { $recommendedMode }
    $modeHint = if ($detectedGpu) { "NVIDIA GPU detected" } else { "CPU mode detected" }
    $modeChoice = Prompt-Setting -PromptText "3. Hardware Acceleration Mode (cpu / cuda)" -DefaultVal $defaultMode -DefaultHint $modeHint
    $Mode = if ($modeChoice.ToLower() -eq "cuda") { "cuda" } else { "cpu" }
    Write-Host ""

    # 4. Whisper Model
    Write-Host "4. Whisper Speech-to-Text Model:" -ForegroundColor White
    Write-Host "   [1] xxbubziexx/scanscribe-public-safety-radio-v1.0.0  (ScanScribe Public Safety Radio v1.0.0 - Recommended Default)" -ForegroundColor Green
    Write-Host "   [2] sepiaapps/whisper-small.en-police-radio           (Police Radio Fine-Tune)"
    Write-Host "   [3] openai/whisper-small.en                           (OpenAI Whisper Small English)"
    $modelChoice = Prompt-Setting -PromptText "   Choose model [1-3]" -DefaultVal "1" -DefaultHint "xxbubziexx/scanscribe-public-safety-radio-v1.0.0"

    switch ($modelChoice.ToLower()) {
        { $_ -in "2", "whisper-small.en-police-radio", "sepiaapps/whisper-small.en-police-radio" } {
            $Model = "whisper-small.en-police-radio"
            $CustomModelUrl = "sepiaapps/whisper-small.en-police-radio"
        }
        { $_ -in "3", "whisper-small.en", "openai/whisper-small.en" } {
            $Model = "whisper-small.en"
            $CustomModelUrl = "openai/whisper-small.en"
        }
        { $_ -in "whisper-small", "openai/whisper-small" } {
            $Model = "whisper-small"
            $CustomModelUrl = "openai/whisper-small"
        }
        default {
            if ($_ -notin "1", "scanscribe-public-safety-radio-v1.0.0", "xxbubziexx/scanscribe-public-safety-radio-v1.0.0") {
                Write-Host "    [!] Unrecognized model choice '$modelChoice'; using default xxbubziexx/scanscribe-public-safety-radio-v1.0.0." -ForegroundColor Yellow
            }
            $Model = "scanscribe-public-safety-radio-v1.0.0"
            $CustomModelUrl = "xxbubziexx/scanscribe-public-safety-radio-v1.0.0"
        }
    }
    Write-Host ""

    # 5. Incident NER Model
    Write-Host "5. Public Safety Incident Entity Extraction (NER):" -ForegroundColor White
    Write-Host "   [1] xxbubziexx/incident_NER_public-safety_v1.0.0  (Recommended Default: Multi-Task ModernBERT NER)" -ForegroundColor Green
    Write-Host "   [2] xxbubziexx/incident_ner_v1                    (Legacy BERT NER)"
    Write-Host "   [3] Custom Hugging Face model ID or path"
    Write-Host "   [4] None (Disable NER)"
    $nerChoice = Prompt-Setting -PromptText "   Choose NER option [1-4]" -DefaultVal "1" -DefaultHint "xxbubziexx/incident_NER_public-safety_v1.0.0"

    switch ($nerChoice) {
        "1" {
            $NerModel = "xxbubziexx/incident_NER_public-safety_v1.0.0"
        }
        "2" {
            $NerModel = "xxbubziexx/incident_ner_v1"
        }
        "3" {
            $NerModel = Prompt-Setting -PromptText "   Enter NER model repository ID or path" -DefaultVal "xxbubziexx/incident_NER_public-safety_v1.0.0"
        }
        "4" {
            $NerModel = ""
        }
        default {
            $NerModel = $nerChoice
        }
    }
    Write-Host ""

    # 6. OpenRouter LLM API Key (Optional)
    Write-Host "6. OpenRouter LLM API Key (Optional for Incident Intelligence Pipeline):" -ForegroundColor White
    Write-Host "   Powers real-time dispatch incident routing, clustering, and thread summaries." -ForegroundColor DarkGray
    Write-Host "   Leave blank and press ENTER to skip (can be configured anytime in Settings)." -ForegroundColor DarkGray
    $openRouterInput = Read-Host "   OpenRouter API Key (Optional)"
    if (-not [string]::IsNullOrWhiteSpace($openRouterInput)) {
        $OpenRouterApiKey = $openRouterInput.Trim()
        Write-Host "   -> Configured OpenRouter API Key" -ForegroundColor Green
    } else {
        $OpenRouterApiKey = ""
        Write-Host "   -> Skipped (can be configured later in Web Dashboard)" -ForegroundColor DarkGray
    }
    Write-Host ""

    # 7. Worker Threads
    $defaultWorkers = if ($Workers -gt 0) { $Workers } else { $recommendedWorkers }
    $workersHint = "Auto-detected $detectedCores CPU cores"
    $workersInput = Prompt-Setting -PromptText "7. Parallel Worker Threads (transcription concurrency)" -DefaultVal "$defaultWorkers" -DefaultHint $workersHint
    $parsedWorkers = 0
    if (-not [int]::TryParse($workersInput, [ref]$parsedWorkers) -or $parsedWorkers -le 0) {
        $parsedWorkers = $defaultWorkers
    }
    $Workers = $parsedWorkers
    Write-Host ""

    # 8. Web Port
    $defaultPort = if ($Port -gt 0) { $Port } else { 8000 }
    $portInput = Prompt-Setting -PromptText "8. Web Dashboard Port" -DefaultVal "$defaultPort"
    $parsedPort = 0
    if (-not [int]::TryParse($portInput, [ref]$parsedPort) -or $parsedPort -le 0) {
        $parsedPort = $defaultPort
    }
    $Port = $parsedPort
    Write-Host ""

    # 9. Autostart
    $defaultAuto = if ($AutoStart -ne $null) { if ($AutoStart) { "Y" } else { "N" } } else { "Y" }
    $autoInput = Prompt-Setting -PromptText "9. Start ScanScribe silently in background at Windows logon? (Y/N)" -DefaultVal $defaultAuto
    $AutoStart = ($autoInput.ToUpper() -eq "Y" -or $autoInput.ToUpper() -eq "YES")

    # Confirmation Summary
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "              Installation Profile Confirmation            " -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Deployment Target : $(if ($DeployMethod -eq "docker") { "Docker Compose Stack" } else { "Native Windows Station" })"
    Write-Host "  Install Directory : $InstallDir"
    Write-Host "  Ingest Directory  : $IngestDir"
    Write-Host "  Compute Mode      : $($Mode.ToUpper())"
    Write-Host "  Whisper Model     : $Model"
    Write-Host "  Incident NER      : $(if ($NerModel) { $NerModel } else { 'Disabled' })"
    Write-Host "  OpenRouter API    : $(if ($OpenRouterApiKey) { 'Configured' } else { 'Skipped / None' })"
    Write-Host "  Worker Threads    : $Workers"
    Write-Host "  Web Port          : $Port"
    Write-Host "  Autostart at Logon: $(if ($AutoStart) { 'Yes' } else { 'No' })"
    Write-Host "============================================================" -ForegroundColor Cyan
    $confirm = Prompt-Setting -PromptText "Proceed with installation? (Y/N)" -DefaultVal "Y" -DefaultHint "Proceed with installation"
    if ($confirm.ToUpper() -ne "Y" -and $confirm.ToUpper() -ne "YES") {
        Write-Host "[-] Installation cancelled by user." -ForegroundColor Yellow
        exit 0
    }
    Write-Host ""
} else {
    # Non-interactive fallback
    if (-not $Mode) { $Mode = $recommendedMode }
    switch ($Model.ToLower()) {
        { $_ -in "whisper-small.en-police-radio", "sepiaapps/whisper-small.en-police-radio" } {
            $Model = "whisper-small.en-police-radio"
            $CustomModelUrl = "sepiaapps/whisper-small.en-police-radio"
        }
        { $_ -in "whisper-small.en", "openai/whisper-small.en" } {
            $Model = "whisper-small.en"
            $CustomModelUrl = "openai/whisper-small.en"
        }
        { $_ -in "whisper-small", "openai/whisper-small" } {
            $Model = "whisper-small"
            $CustomModelUrl = "openai/whisper-small"
        }
        default {
            $Model = "scanscribe-public-safety-radio-v1.0.0"
            $CustomModelUrl = "xxbubziexx/scanscribe-public-safety-radio-v1.0.0"
        }
    }
    if (-not $NerModel) { $NerModel = "xxbubziexx/incident_NER_public-safety_v1.0.0" }
    if ($Workers -le 0) { $Workers = $recommendedWorkers }
    if ($Port -le 0) { $Port = 8000 }
    if ($AutoStart -eq $null) { $AutoStart = $true }
    if (-not $IngestDir) { $IngestDir = Join-Path $InstallDir "ingest" }
}

$script:PreInstallBackupDir = ""
$script:InstallRestoreArmed = $false
$script:ExistingSecretKey = ""
$script:ExistingOpenRouterKey = ""

function Read-ExistingEnvKeys {
    param([string]$TargetDir)
    $envFile = Join-Path $TargetDir ".env"
    if (-not (Test-Path $envFile)) { return }
    foreach ($rawLine in (Get-Content -Path $envFile -ErrorAction SilentlyContinue)) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { continue }
        $idx = $line.IndexOf("=")
        $k = $line.Substring(0, $idx).Trim()
        $v = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
        if ($k -eq "SECRET_KEY" -and $v -and $v -ne "changeme-generate-secret-key") {
            $script:ExistingSecretKey = $v
        } elseif ($k -eq "OPENROUTER_API_KEY" -and $v) {
            $script:ExistingOpenRouterKey = $v
        }
    }
}

function Resolve-PythonForBackup {
    param([string]$TargetDir)
    $venvPy = Join-Path $TargetDir ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) { return $venvPy }
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -and ($cmd.Source -notlike "*\WindowsApps\python*.exe")) {
            return $cmd.Source
        }
    }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $resolved = & py -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $resolved -and (Test-Path $resolved.Trim())) {
                return $resolved.Trim()
            }
        } catch {
            # Ignore py launcher lookup errors
        }
    }
    return $null
}

function Backup-ExistingInstall {
    param([string]$TargetDir)
    $dbFile = Join-Path $TargetDir "data\scanscribe.db"
    $cfgFile = Join-Path $TargetDir "config.yml"
    $envFile = Join-Path $TargetDir ".env"

    if (-not (Test-Path $dbFile) -and -not (Test-Path $cfgFile) -and -not (Test-Path $envFile)) {
        return
    }

    Read-ExistingEnvKeys -TargetDir $TargetDir
    Write-Host "[*] Existing ScanScribe data/config detected; creating pre-install backup..." -ForegroundColor Cyan

    $pyExe = Resolve-PythonForBackup -TargetDir $TargetDir
    $dbBackupModule = Join-Path $TargetDir "app\db_backup.py"

    if ($pyExe -and (Test-Path $dbBackupModule)) {
        $prevPyPath = $env:PYTHONPATH
        try {
            $env:PYTHONPATH = $TargetDir
            $jsonOut = & $pyExe -m app.db_backup backup --reason install --install-dir $TargetDir --json
            if ($LASTEXITCODE -ne 0) {
                throw "Pre-install backup via app.db_backup failed (exit $LASTEXITCODE)."
            }
            $parsed = ($jsonOut -join "`n") | ConvertFrom-Json
            if ($parsed -and $parsed.snapshot_dir) {
                $script:PreInstallBackupDir = [string]$parsed.snapshot_dir
            }
        } finally {
            $env:PYTHONPATH = $prevPyPath
        }
    } elseif ($pyExe) {
        $inlineBackupPy = @'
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
'@
        $snapOut = $inlineBackupPy | & $pyExe - $TargetDir
        if ($LASTEXITCODE -ne 0) {
            throw "Pre-install SQLite/config backup failed (exit $LASTEXITCODE)."
        }
        $script:PreInstallBackupDir = ($snapOut | Select-Object -Last 1).Trim()
    } elseif (-not (Test-Path $dbFile)) {
        $stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMdd-HHmmss")
        $snapDir = Join-Path $TargetDir "data\backups\pre-install-$stamp"
        New-Item -ItemType Directory -Path $snapDir -Force | Out-Null
        if (Test-Path $cfgFile) { Copy-Item $cfgFile (Join-Path $snapDir "config.yml") -Force }
        if (Test-Path $envFile) { Copy-Item $envFile (Join-Path $snapDir ".env") -Force }
        $script:PreInstallBackupDir = $snapDir
    } else {
        throw "Existing database found at '$dbFile' but no Python runtime is available to perform a safe WAL backup. Aborting."
    }

    if ($script:PreInstallBackupDir -and (Test-Path $script:PreInstallBackupDir)) {
        Write-Host "[+] Pre-install backup created: $($script:PreInstallBackupDir)" -ForegroundColor Green
        $script:InstallRestoreArmed = $true
    }
}

function Restore-InstallBackup {
    param([string]$TargetDir)
    if (-not $script:InstallRestoreArmed -or -not $script:PreInstallBackupDir -or -not (Test-Path $script:PreInstallBackupDir)) {
        return
    }
    $script:InstallRestoreArmed = $false
    Write-Host ""
    Write-Host "[*] Failsafe: restoring database and configuration from $($script:PreInstallBackupDir)..." -ForegroundColor Yellow

    $pyExe = Resolve-PythonForBackup -TargetDir $TargetDir
    $dbBackupModule = Join-Path $TargetDir "app\db_backup.py"
    if ($pyExe -and (Test-Path $dbBackupModule)) {
        $prevPyPath = $env:PYTHONPATH
        try {
            $env:PYTHONPATH = $TargetDir
            & $pyExe -m app.db_backup restore $script:PreInstallBackupDir --install-dir $TargetDir
            if ($LASTEXITCODE -eq 0) { return }
        } finally {
            $env:PYTHONPATH = $prevPyPath
        }
    }

    $snapDb = Join-Path $script:PreInstallBackupDir "scanscribe.db"
    if (Test-Path $snapDb) {
        $dataDir = Join-Path $TargetDir "data"
        New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
        $liveDb = Join-Path $dataDir "scanscribe.db"
        foreach ($suffix in @("-wal", "-shm", "-journal")) {
            $sidecar = "$liveDb$suffix"
            if (Test-Path $sidecar) { Remove-Item -Path $sidecar -Force -ErrorAction SilentlyContinue }
        }
        Copy-Item -Path $snapDb -Destination $liveDb -Force
    }
    $snapCfg = Join-Path $script:PreInstallBackupDir "config.yml"
    if (Test-Path $snapCfg) {
        Copy-Item -Path $snapCfg -Destination (Join-Path $TargetDir "config.yml") -Force
    }
    $snapEnv = Join-Path $script:PreInstallBackupDir ".env"
    if (Test-Path $snapEnv) {
        Copy-Item -Path $snapEnv -Destination (Join-Path $TargetDir ".env") -Force
    }
    Write-Host "[+] Failsafe restore completed from $($script:PreInstallBackupDir)" -ForegroundColor Green
}

try {
    Backup-ExistingInstall -TargetDir $InstallDir
} catch {
    Write-Host "[X] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

try {
# 2. Source Code Setup
Write-Host "[1/7] Preparing application code..." -ForegroundColor Green
$currentScriptDir = if ($PSScriptRoot) { 
    $PSScriptRoot 
} elseif ($MyInvocation -and $MyInvocation.MyCommand -and $MyInvocation.MyCommand.Path) { 
    Split-Path -Parent $MyInvocation.MyCommand.Path 
} else { 
    $null 
}

if ($currentScriptDir -and (Test-Path (Join-Path $currentScriptDir "app\main.py"))) {
    # Installing from local repository
    if ($currentScriptDir -ne $InstallDir) {
        Write-Host "    Copying files from local workspace to $InstallDir..."
        if (-not (Test-Path $InstallDir)) {
            New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
        }
        Copy-Item -Path "$currentScriptDir\*" -Destination $InstallDir -Recurse -Force -Exclude ".venv", "data", "logs", ".env", "config.yml", "models", "audio_storage"
    }
} else {
    # Installing via one-liner from remote
    Write-Host "    Fetching latest ScanScribe release from GitHub ($Branch branch)..."
    if (Get-Command git -ErrorAction SilentlyContinue) {
        if (-not (Test-Path (Join-Path $InstallDir "app\main.py"))) {
            $hasExistingFiles = (Test-Path $InstallDir) -and (Get-ChildItem -Path $InstallDir -Force | Select-Object -First 1)
            if (-not $hasExistingFiles) {
                git clone -b $Branch https://github.com/xxbubziexx/scanscribe.git $InstallDir
                if ($LASTEXITCODE -ne 0) { throw "git clone failed (exit $LASTEXITCODE)." }
            } else {
                $tempClone = Join-Path $env:TEMP "scanscribe-clone-$([System.Guid]::NewGuid().ToString().Substring(0,8))"
                git clone -b $Branch https://github.com/xxbubziexx/scanscribe.git $tempClone
                if ($LASTEXITCODE -ne 0) { throw "git clone failed (exit $LASTEXITCODE)." }
                Copy-Item -Path "$tempClone\*" -Destination $InstallDir -Recurse -Force -Exclude ".venv", "data", "logs", ".env", "config.yml", "models", "audio_storage"
                if (Test-Path "$tempClone\.git") {
                    Copy-Item -Path "$tempClone\.git" -Destination $InstallDir -Recurse -Force
                }
                Remove-Item -Path $tempClone -Recurse -Force -ErrorAction SilentlyContinue
            }
        } else {
            Write-Host "    Existing install found. Pulling updates..."
            Set-Location $InstallDir
            git pull
            if ($LASTEXITCODE -ne 0) { throw "git pull failed (exit $LASTEXITCODE)." }
        }
    } else {
        # Fallback to ZIP download
        $zipUrl = "https://github.com/xxbubziexx/scanscribe/archive/refs/heads/$Branch.zip"
        $zipPath = Join-Path $env:TEMP "scanscribe-$Branch.zip"
        $extractPath = Join-Path $env:TEMP "scanscribe-extract"
        Invoke-WebRequest -Uri $zipUrl -OutFile $zipPath -UseBasicParsing
        Expand-Archive -Path $zipPath -DestinationPath $extractPath -Force
        $extractedRoot = Get-ChildItem -Path $extractPath -Directory | Select-Object -First 1
        if ($extractedRoot) {
            Copy-Item -Path "$($extractedRoot.FullName)\*" -Destination $InstallDir -Recurse -Force -Exclude ".venv", "data", "logs", ".env", "config.yml", "models", "audio_storage"
        }
        Remove-Item -Path $zipPath, $extractPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Set-Location $InstallDir

# 3. Directory Creation
Write-Host "[2/7] Creating application directories..." -ForegroundColor Green
$directories = @(
    $InstallDir,
    (Join-Path $InstallDir "bin"),
    (Join-Path $InstallDir "data"),
    (Join-Path $InstallDir "logs"),
    (Join-Path $InstallDir "models"),
    (Join-Path $InstallDir "audio_storage"),
    $IngestDir
)
foreach ($dir in $directories) {
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
}

# Docker Deployment Route
if ($DeployMethod -eq "docker") {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "         Configuring Docker Compose Deployment              " -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan

    # Verify Docker Desktop
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host "[-] Error: Docker is not installed or not in PATH." -ForegroundColor Red
        Write-Host "    Please install Docker Desktop (https://www.docker.com/products/docker-desktop/) and ensure Docker is running." -ForegroundColor Yellow
        exit 1
    }

    try {
        $dockerInfo = docker info 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[-] Error: Docker daemon is not responding." -ForegroundColor Red
            Write-Host "    Please start Docker Desktop and ensure the Linux container engine is running." -ForegroundColor Yellow
            exit 1
        }
    } catch {
        Write-Host "[-] Error accessing Docker daemon: $_" -ForegroundColor Red
        exit 1
    }

    # Copy Docker compose template
    if ($Mode -eq "cuda") {
        Write-Host "[*] Selecting NVIDIA CUDA GPU Docker Compose profile..." -ForegroundColor Green
        Copy-Item (Join-Path $InstallDir "docker\docker-compose.gpu.example") (Join-Path $InstallDir "docker-compose.yml") -Force
    } else {
        Write-Host "[*] Selecting CPU-optimized Docker Compose profile..." -ForegroundColor Green
        Copy-Item (Join-Path $InstallDir "docker\docker-compose.cpu.example") (Join-Path $InstallDir "docker-compose.yml") -Force
    }

    # Generate SECRET_KEY (preserve existing key if re-installing)
    if ($script:ExistingSecretKey) {
        $secretKey = $script:ExistingSecretKey
    } else {
        $secretBytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($secretBytes)
        $secretKey = -join ($secretBytes | ForEach-Object { "{0:x2}" -f $_ })
    }
    $dockerOpenRouterKey = if ($OpenRouterApiKey) { $OpenRouterApiKey } else { $script:ExistingOpenRouterKey }

    # Create .env
    $envContent = @"
SECRET_KEY=$secretKey
ACCESS_TOKEN_EXPIRE_MINUTES=1440
OPENROUTER_API_KEY=$dockerOpenRouterKey
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=google/gemini-2.5-flash
INGEST_DIR=/app/ingest
OUTPUT_DIR=/app/audio_storage
LOG_DIR=/app/logs
DB_PATH=/app/data/scanscribe.db
CONFIG_PATH=/app/config.yml
"@
    Set-Content -Path (Join-Path $InstallDir ".env") -Value $envContent -Encoding utf8

    # Prepare initial config.yml if not existing
    $configFile = Join-Path $InstallDir "config.yml"
    if (-not (Test-Path $configFile)) {
        Copy-Item (Join-Path $InstallDir "config.yml.example") $configFile -Force
        (Get-Content $configFile) -replace 'name: scanscribe-public-safety-radio-v1\.0\.0', "name: $Model" `
                                  -replace 'device: (cpu|cuda)', "device: $Mode" `
                                  -replace 'port: 8000', "port: $Port" `
                                  -replace 'workers: \d+', "workers: $Workers" | Set-Content $configFile -Encoding utf8
        if ($OpenRouterApiKey) {
            (Get-Content $configFile) -replace 'api_key: ""', "api_key: `"$OpenRouterApiKey`"" | Set-Content $configFile -Encoding utf8
        }
    }

    # Build and start container stack
    Write-Host "[*] Building and starting ScanScribe Docker stack..." -ForegroundColor Green
    Set-Location $InstallDir
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)." }

    $script:InstallRestoreArmed = $false

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "      ScanScribe Docker Stack Deployed Successfully!        " -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Dashboard URL     : http://localhost:$Port" -ForegroundColor Green
    Write-Host "  First-Time Setup  : Open the URL above and register your first account (granted admin automatically)." -ForegroundColor White
    Write-Host "  Container Name    : scanscribe" -ForegroundColor White
    Write-Host "  Compose Directory : $InstallDir" -ForegroundColor White
    Write-Host ""
    Write-Host "  Management Commands:" -ForegroundColor Yellow
    Write-Host "    View live logs  : cd `"$InstallDir`"; docker compose logs -f" -ForegroundColor White
    Write-Host "    Restart stack   : cd `"$InstallDir`"; docker compose restart" -ForegroundColor White
    Write-Host "    Stop stack      : cd `"$InstallDir`"; docker compose down" -ForegroundColor White
    Write-Host "    Pull updates    : cd `"$InstallDir`"; git pull; docker compose up -d --build" -ForegroundColor White
    Write-Host "============================================================" -ForegroundColor Cyan
    exit 0
}

# 4. Bootstrap UV (Astral's fast Python runtime & package manager)
Write-Host "[3/7] Setting up isolated Python environment with uv..." -ForegroundColor Green
$binDir = Join-Path $InstallDir "bin"
$uvExe = Join-Path $binDir "uv.exe"

if (-not (Test-Path $uvExe)) {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        $uvExe = (Get-Command uv).Source
    } else {
        Write-Host "    Downloading standalone uv binary..."
        $uvZipUrl = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
        $uvZip = Join-Path $env:TEMP "uv.zip"
        $uvTemp = Join-Path $env:TEMP "uv-extract"
        Invoke-WebRequest -Uri $uvZipUrl -OutFile $uvZip -UseBasicParsing
        Expand-Archive -Path $uvZip -DestinationPath $uvTemp -Force
        Copy-Item (Join-Path $uvTemp "uv.exe") $uvExe -Force
        Remove-Item -Path $uvZip, $uvTemp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# Install isolated Python 3.11 and create venv
Write-Host "    Configuring Python 3.11 runtime..."
& $uvExe python install 3.11 --quiet
& $uvExe venv (Join-Path $InstallDir ".venv") --python 3.11 --allow-existing --quiet

$venvPython = Join-Path $InstallDir ".venv\Scripts\python.exe"

# 5. Install PyTorch & Dependencies
Write-Host "[4/7] Installing AI transcription dependencies..." -ForegroundColor Green

# Verify Microsoft Visual C++ 2015-2022 Runtime prerequisite (Specifically vcruntime140_1.dll required by PyTorch c10.dll)
$vc140_1 = Join-Path $env:WINDIR "System32\vcruntime140_1.dll"
if (-not (Test-Path $vc140_1)) {
    Write-Host "    Visual C++ 2015-2022 Runtime (vcruntime140_1.dll) not found." -ForegroundColor DarkYellow
    Write-Host "    Installing Microsoft Visual C++ 2015-2022 Runtime (PyTorch requirement)..." -ForegroundColor Yellow
    $vcUrl = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
    $vcExe = Join-Path $env:TEMP "vc_redist.x64.exe"
    try {
        Invoke-WebRequest -Uri $vcUrl -OutFile $vcExe -UseBasicParsing
        Start-Process -FilePath $vcExe -ArgumentList "/install", "/quiet", "/norestart" -Wait
        Remove-Item -Path $vcExe -Force -ErrorAction SilentlyContinue
        Write-Host "    Visual C++ Runtime installed." -ForegroundColor Green
    } catch {
        Write-Host "    Notice: Could not automatically install Visual C++ Runtime ($($_.Exception.Message))." -ForegroundColor DarkYellow
    }
} else {
    Write-Host "    Visual C++ 2015-2022 Runtime verified." -ForegroundColor DarkGray
}

if ($Mode -eq "cuda") {
    Write-Host "    Installing CUDA 12.4 PyTorch wheels..."
    & $uvExe pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124 --python $venvPython
} else {
    Write-Host "    Installing CPU-optimized PyTorch wheels..."
    & $uvExe pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --python $venvPython
}

# Verify PyTorch DLL loading safely
$testTorch = & $venvPython -c "import torch; print('PyTorch initialized:', torch.__version__)" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "    Notice: Resolving PyTorch runtime dependencies..." -ForegroundColor Yellow
    $vcUrl = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
    $vcExe = Join-Path $env:TEMP "vc_redist.x64.exe"
    try {
        Invoke-WebRequest -Uri $vcUrl -OutFile $vcExe -UseBasicParsing
        Start-Process -FilePath $vcExe -ArgumentList "/install", "/quiet", "/norestart" -Wait
        Remove-Item -Path $vcExe -Force -ErrorAction SilentlyContinue
        $testTorch = & $venvPython -c "import torch; print('PyTorch initialized:', torch.__version__)" 2>&1
        if ($LASTEXITCODE -eq 0) {
            Write-Host "    PyTorch dynamic libraries resolved successfully." -ForegroundColor Green
        }
    } catch {
        Write-Host "    Please install Microsoft Visual C++ x64 Redistributable: https://aka.ms/vs/17/release/vc_redist.x64.exe" -ForegroundColor Yellow
    }
} else {
    Write-Host "    $testTorch" -ForegroundColor DarkGreen
}

$reqFile = Join-Path $InstallDir "requirements.txt"
$pyprojectFile = Join-Path $InstallDir "pyproject.toml"

if (Test-Path $reqFile) {
    Write-Host "    Installing application packages from requirements.txt..."
    & $uvExe pip install -r $reqFile --python $venvPython
}

if (Test-Path $pyprojectFile) {
    Write-Host "    Registering ScanScribe package in virtual environment..."
    & $uvExe pip install --no-deps -e $InstallDir --python $venvPython
}

# Explicit safety guarantee: Ensure core web runtime is present
Write-Host "    Verifying core runtime dependencies (uvicorn, fastapi, slowapi, alembic, httpx)..."
& $uvExe pip install "uvicorn[standard]>=0.30.0" "fastapi>=0.115.0" "slowapi>=0.1.9" "alembic>=1.13.3" "httpx>=0.27.2" "transformers>=4.48.0" "huggingface-hub>=0.25.0" "pyyaml>=6.0" --python $venvPython --quiet



# 6. Bundled FFmpeg Check / Download
Write-Host "[5/7] Verifying FFmpeg audio processing engine..." -ForegroundColor Green
$ffmpegExe = Join-Path $binDir "ffmpeg.exe"
if (-not (Test-Path $ffmpegExe)) {
    if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
        Write-Host "    System FFmpeg detected on PATH."
    } else {
        Write-Host "    Downloading standalone FFmpeg binary..."
        $ffmpegZipUrl = "https://github.com/GyanD/codexffmpeg/releases/download/7.1/ffmpeg-7.1-essentials_build.zip"
        $ffmpegZip = Join-Path $env:TEMP "ffmpeg.zip"
        $ffmpegTemp = Join-Path $env:TEMP "ffmpeg-extract"
        try {
            Invoke-WebRequest -Uri $ffmpegZipUrl -OutFile $ffmpegZip -UseBasicParsing
            Expand-Archive -Path $ffmpegZip -DestinationPath $ffmpegTemp -Force
            $foundFfmpeg = Get-ChildItem -Path $ffmpegTemp -Filter "ffmpeg.exe" -Recurse | Select-Object -First 1
            if ($foundFfmpeg) {
                Copy-Item $foundFfmpeg.FullName $ffmpegExe -Force
            }
            Remove-Item -Path $ffmpegZip, $ffmpegTemp -Recurse -Force -ErrorAction SilentlyContinue
            Write-Host "    FFmpeg placed in $binDir"
        } catch {
            Write-Host "    Notice: Automatic FFmpeg download skipped. Install FFmpeg if audio conversion fails." -ForegroundColor DarkYellow
        }
    }
}

# 7. Model Pre-download
Write-Host "[6/7] Pre-loading Whisper model ($Model)..." -ForegroundColor Green
$modelDir = Join-Path $InstallDir "models\$Model"
if (-not (Test-Path $modelDir) -or -not (Get-ChildItem -Path $modelDir -File)) {
    Write-Host "    Downloading model weights from Hugging Face..."
    $hfRepo = if ($CustomModelUrl) {
        $CustomModelUrl
    } elseif ($Model -eq "whisper-small.en-police-radio") {
        "sepiaapps/whisper-small.en-police-radio"
    } elseif ($Model -eq "whisper-small.en") {
        "openai/whisper-small.en"
    } elseif ($Model -eq "whisper-small") {
        "openai/whisper-small"
    } else {
        "xxbubziexx/scanscribe-public-safety-radio-v1.0.0"
    }
    
    $downloadScript = @"
import os
import sys
from huggingface_hub import snapshot_download

target_dir = r'$modelDir'
repo_id = '$hfRepo'

print(f'[*] Fetching weights for {repo_id}...')
try:
    snapshot_download(
        repo_id=repo_id,
        local_dir=target_dir,
        ignore_patterns=['*.msgpack', '*.h5', '*.ot', '*.onnx']
    )
    print('[+] Model download complete!')
except Exception as e:
    print(f'[!] Model download warning: {e}', file=sys.stderr)
"@
    & $venvPython -c $downloadScript
} else {
    Write-Host "    Model $Model already present in models directory."
}

# Pre-load Incident NER model
if ($NerModel) {
    $nerDirName = if ($NerModel -like "*/*") { $NerModel.Split("/")[-1] } else { $NerModel }
    $nerDir = Join-Path $InstallDir "models\$nerDirName"
    if (-not (Test-Path $nerDir) -or -not (Get-ChildItem -Path $nerDir -File)) {
        Write-Host "    Downloading incident NER model from Hugging Face ($NerModel)..."
        $nerDownloadScript = @"
import os
import sys
from huggingface_hub import snapshot_download

target_dir = r'$nerDir'
repo_id = '$NerModel'

print(f'[*] Fetching weights for {repo_id}...')
try:
    snapshot_download(
        repo_id=repo_id,
        local_dir=target_dir,
        ignore_patterns=['*.msgpack', '*.h5', '*.ot']
    )
    print('[+] Incident NER model download complete!')
except Exception as e:
    print(f'[!] Incident NER model download warning: {e}', file=sys.stderr)
"@
        & $venvPython -c $nerDownloadScript
    } else {
        Write-Host "    Incident NER model already present in models directory."
    }
} else {
    $nerDirName = ""
}

# 8. Generate .env and config.yml
Write-Host "[7/7] Generating station configuration and secrets..." -ForegroundColor Green
if ($script:ExistingSecretKey) {
    $secretKey = $script:ExistingSecretKey
} else {
    $secretBytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($secretBytes)
    $secretKey = -join ($secretBytes | ForEach-Object { "{0:x2}" -f $_ })
}

$effectiveOpenRouterKey = if ($OpenRouterApiKey) { $OpenRouterApiKey } else { $script:ExistingOpenRouterKey }
$openRouterEnvLine = if ($effectiveOpenRouterKey) { "OPENROUTER_API_KEY=$effectiveOpenRouterKey`n" } else { "" }

$envContent = @"
SECRET_KEY=$secretKey
PORT=$Port
INGEST_DIR=$($IngestDir -replace '\\', '/')
OUTPUT_DIR=$($InstallDir -replace '\\', '/')/audio_storage
LOG_DIR=$($InstallDir -replace '\\', '/')/logs
DB_PATH=$($InstallDir -replace '\\', '/')/data/scanscribe.db
CONFIG_PATH=$($InstallDir -replace '\\', '/')/config.yml
# No admin credentials are seeded. Claim the install by registering the first account
# in the web UI; it is granted administrator privileges automatically.
${openRouterEnvLine}PYTHONIOENCODING=utf-8
PYTHONUTF8=1
"@
Set-Content -Path (Join-Path $InstallDir ".env") -Value $envContent -Encoding UTF8

# Update or create config.yml
$configFile = Join-Path $InstallDir "config.yml"
$configExample = Join-Path $InstallDir "config.yml.example"

if (-not (Test-Path $configFile) -and (Test-Path $configExample)) {
    Copy-Item $configExample $configFile
}

# Tune config.yml with user selections
$configTunerScript = @"
import yaml

config_file = r'$configFile'
try:
    with open(config_file, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}
except Exception:
    data = {}

if 'model' not in data:
    data['model'] = {}

data['model']['name'] = '$Model'
data['model']['path'] = r'$InstallDir/models'.replace('\\', '/')
data['model']['device'] = '$Mode'
data['model']['workers'] = $Workers

if 'events_pipeline' not in data:
    data['events_pipeline'] = {}

ner_dir = '$nerDirName'
if ner_dir:
    data['events_pipeline']['ner_model_path'] = r'$InstallDir/models/' + ner_dir
    data['events_pipeline']['enabled'] = True
else:
    data['events_pipeline']['enabled'] = False

openrouter_key = '$OpenRouterApiKey'
if openrouter_key:
    if 'openrouter' not in data:
        data['openrouter'] = {}
    data['openrouter']['api_key'] = openrouter_key

with open(config_file, 'w', encoding='utf-8') as f:
    yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False)
"@
& $venvPython -c $configTunerScript
if ($LASTEXITCODE -ne 0) { throw "Configuration generation failed (exit $LASTEXITCODE)." }
$script:InstallRestoreArmed = $false
} catch {
    Write-Host "[X] Installation/update failed: $($_.Exception.Message)" -ForegroundColor Red
    Restore-InstallBackup -TargetDir $InstallDir
    exit 1
}

# Add bin to User PATH
$userPath = [Environment]::GetEnvironmentVariable("PATH", "User")
if ($userPath -notlike "*$binDir*") {
    [Environment]::SetEnvironmentVariable("PATH", "$binDir;$userPath", "User")
    $env:PATH = "$binDir;$env:PATH"
    Write-Host "    Added $binDir to user PATH."
}

# Configure Windows Task Scheduler (At Logon) for silent autostart
if ($AutoStart) {
    Write-Host "    Configuring silent background startup at logon..."
    $cmdPath = Join-Path $binDir "scanscribe.cmd"
    $action = "cmd.exe /c `"$cmdPath`" start --silent"
    try {
        schtasks /create /tn "ScanScribe" /tr $action /sc onlogon /f | Out-Null
        Write-Host "    Task Scheduler configured: ScanScribe starts automatically at logon."
    } catch {
        Write-Host "    Could not register scheduled task (skipping)." -ForegroundColor Yellow
    }
}

# Start ScanScribe
Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "               Installation Complete!                       " -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host ""
Write-Host "Starting ScanScribe service..." -ForegroundColor Cyan

& (Join-Path $binDir "scanscribe.cmd") start --port $Port

Write-Host ""
Write-Host "First-Time Web Setup:" -ForegroundColor Cyan
Write-Host "  URL : http://localhost:$Port"
Write-Host "  Open the URL above and register your first account — it is granted administrator privileges automatically."
Write-Host ""
Write-Host "All set! You can control ScanScribe anytime from any terminal:" -ForegroundColor Yellow
Write-Host "  scanscribe status    - Check health and queue statistics"
Write-Host "  scanscribe logs      - Live stream transcription logs"
Write-Host "  scanscribe stop      - Gracefully stop the background server"
Write-Host "  scanscribe start     - Start the background server"
Write-Host "  scanscribe update    - Pull updates, sync packages, and migrate database"
Write-Host "  scanscribe open      - Open dashboard in your browser"
Write-Host ""
