"""ScanScribe server lifecycle commands (start/stop/restart/status/logs/open).

Used by app.cli; split out so the maintenance CLI stays small.
"""
import argparse
import os
import sys
import time
import subprocess
import signal
import shutil
from pathlib import Path
import urllib.request
import urllib.error
import json
import webbrowser
import logging

from . import db_backup

logger = logging.getLogger("scanscribe.server_control")

if sys.platform == "win32":
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            try:
                _s.reconfigure(encoding="utf-8", errors="backslashreplace")
            except Exception:
                pass

BASE_DIR = Path(__file__).resolve().parent.parent
PID_FILE = BASE_DIR / ".scanscribe.pid"
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "scanscribe.log"
DEFAULT_PORT = 8000
DEFAULT_HOST = "0.0.0.0"


def _resolve_python_executable() -> str:
    """Resolve Python binary: prefer workspace .venv python if present, else sys.executable."""
    venv_py = BASE_DIR / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if venv_py.exists():
        return str(venv_py)
    return sys.executable


def _is_pid_running(pid: int) -> bool:
    """Check if process with PID is running."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            SYNCHRONIZE = 0x00100000
            STILL_ACTIVE = 259
            process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
            if process != 0:
                exit_code = ctypes.c_ulong()
                success = kernel32.GetExitCodeProcess(process, ctypes.byref(exit_code))
                kernel32.CloseHandle(process)
                if success:
                    return exit_code.value == STILL_ACTIVE
                return False
            return False
        except Exception:
            # Fallback using tasklist
            try:
                out = subprocess.check_output(
                    ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                    stderr=subprocess.DEVNULL,
                    text=True
                )
                return str(pid) in out
            except Exception:
                return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False


def _find_pid_listening_on_port(port: int) -> int | None:
    """Find PID of process listening on port."""
    if sys.platform == "win32":
        try:
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "tcp"],
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
            )
            for line in out.splitlines():
                parts = line.strip().split()
                if len(parts) >= 5 and parts[3].upper() == "LISTENING":
                    if parts[1].endswith(f":{port}"):
                        pid = int(parts[4])
                        if pid > 0 and _is_pid_running(pid):
                            return pid
        except Exception:
            pass
    else:
        try:
            out = subprocess.check_output(
                ["lsof", "-t", "-i", f":{port}"],
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
            )
            for line in out.strip().splitlines():
                if line.strip().isdigit():
                    pid = int(line.strip())
                    if pid > 0 and _is_pid_running(pid):
                        return pid
        except Exception:
            pass
        try:
            out = subprocess.check_output(
                ["ss", "-lptn", f"sport = :{port}"],
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
            )
            import re
            m = re.search(r"pid=(\d+)", out)
            if m:
                pid = int(m.group(1))
                if pid > 0 and _is_pid_running(pid):
                    return pid
        except Exception:
            pass
    return None


def _get_stored_pid(fallback_port: int | None = None) -> tuple[int | None, int]:
    """Return (pid, port) from PID file if valid, or fall back to port listener."""
    port = fallback_port or DEFAULT_PORT
    if PID_FILE.is_file():
        try:
            content = PID_FILE.read_text().strip().split(":")
            pid = int(content[0])
            port = int(content[1]) if len(content) > 1 else port
            if _is_pid_running(pid):
                return pid, port
            # Stale PID file
            try:
                PID_FILE.unlink(missing_ok=True)
            except Exception:
                pass
        except Exception:
            pass

    # Fallback: discover process listening on target port
    discovered_pid = _find_pid_listening_on_port(port)
    if discovered_pid:
        _save_pid(discovered_pid, port)
        return discovered_pid, port

    return None, port


def _save_pid(pid: int, port: int):
    """Write PID and port to file."""
    try:
        PID_FILE.write_text(f"{pid}:{port}")
    except Exception as e:
        print(f"Warning: Could not write PID file: {e}", file=sys.stderr)


def _remove_pid():
    """Remove PID file."""
    try:
        PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def _check_health(port: int, timeout: float = 1.0) -> bool:
    """Check if server is responding on /health."""
    url = f"http://127.0.0.1:{port}/health"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ScanScribe-CLI"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


SYSTEMD_UNIT = "scanscribe.service"


def systemd_manages_service() -> bool:
    """True when a systemd unit owns this install.

    On a native/server install the unit is the supervisor. Spawning our own detached
    process, or killing the unit's main process, would leave two managers fighting over
    one service — and the CLI's SIGTERM would race the unit's restart policy. When the
    unit exists every lifecycle command delegates to systemctl instead.
    """
    if sys.platform == "win32":
        return False
    try:
        result = subprocess.run(
            ["systemctl", "list-unit-files", SYSTEMD_UNIT],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and SYSTEMD_UNIT in result.stdout


def _run_systemctl(action: str) -> int:
    """Run a lifecycle action against the unit.

    Non-interactive sudo is tried first: a plain `systemctl stop` makes polkit open a
    text auth agent on the terminal and prompt for a password even when the user has
    passwordless sudo, which looks like the command needs escalating. When sudo is not
    available without a password we fall back to the plain call, which can still satisfy
    polkit interactively.
    """
    command = ["systemctl", action, SYSTEMD_UNIT]
    attempts = []
    if os.geteuid() != 0:
        attempts.append((["sudo", "-n", *command], True))
    attempts.append((command, False))

    last_detail = "no output"
    for argv, is_elevated in attempts:
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            last_detail = str(exc)
            continue
        if result.returncode == 0:
            return 0
        detail = (result.stderr or result.stdout or "").strip()
        if not is_elevated:
            last_detail = detail or last_detail
        elif detail:
            # Keep the sudo failure only until a better one shows up.
            last_detail = detail

    print(
        f"[X] could not {action} {SYSTEMD_UNIT}: {last_detail or 'unknown error'}\n"
        f"    Try: sudo systemctl {action} {SYSTEMD_UNIT}",
        file=sys.stderr,
    )
    return 1


def current_branch(default: str = "main") -> str:
    """Branch this checkout is on, so update checks compare like with like."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(BASE_DIR),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip()
        return out or default
    except (OSError, subprocess.SubprocessError):
        return default


def cmd_start(args):
    """Start ScanScribe server."""
    port = getattr(args, "port", None) or DEFAULT_PORT
    host = getattr(args, "host", None) or DEFAULT_HOST
    silent = getattr(args, "silent", False)
    foreground = getattr(args, "foreground", False)
    no_update_check = getattr(args, "no_update_check", False)

    if not foreground and systemd_manages_service():
        if not silent:
            print(f"[*] ScanScribe is managed by systemd ({SYSTEMD_UNIT}); using systemctl.")
        rc = _run_systemctl("start")
        if rc == 0 and not silent:
            active_pid, active_port = _get_stored_pid(fallback_port=port)
            where = f"http://localhost:{active_port}"
            pid_text = f" (PID: {active_pid})" if active_pid else ""
            print(f"[✓] ScanScribe running at {where}{pid_text}")
        return rc

    if not silent and not no_update_check:
        try:
            update_info = check_for_updates(target_branch=current_branch(), timeout=3.0)
            print_update_banner(update_info)
        except Exception as ex:
            logger.debug(f"Update check failed on start: {ex}")

    existing_pid, existing_port = _get_stored_pid()
    if existing_pid:
        if not silent:
            print(f"[!] ScanScribe is already running (PID: {existing_pid}) at http://localhost:{existing_port}")
        return 0

    paths = db_backup.resolve_install_paths(BASE_DIR)
    try:
        startup_mig = db_backup.get_db_migration_state(paths["db_path"], BASE_DIR)
    except db_backup.BackupError as exc:
        print(f"[X] Could not inspect database migration state: {exc}", file=sys.stderr)
        return 1

    if startup_mig["state"] == "pending" or (
        startup_mig["state"] == "unstamped_legacy" and startup_mig.get("inferred_revision")
    ):
        mig_rc = db_backup.run_safe_migration(
            reason="pre-startup",
            base_dir=BASE_DIR,
            db_path=paths["db_path"],
            config_path=paths["config_path"],
            env_path=paths["env_path"],
            python_executable=_resolve_python_executable(),
        )
        if mig_rc != 0:
            print(
                "[X] Automatic database migration failed; aborting startup to protect data integrity.",
                file=sys.stderr,
            )
            return 1

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    if foreground:
        if not silent:
            print(f"[*] Starting ScanScribe in foreground on http://localhost:{port}...")
        _save_pid(os.getpid(), port)
        try:
            import uvicorn
            os.chdir(str(BASE_DIR))
            uvicorn.run("app.main:app", host=host, port=port, log_level="info")
        finally:
            _remove_pid()
        return 0

    # Background / Daemon spawn
    cmd = [
        _resolve_python_executable(),
        "-m", "uvicorn",
        "app.main:app",
        "--host", host,
        "--port", str(port),
    ]

    boot_log_file = LOG_DIR / "scanscribe-boot.log"
    boot_fh = open(boot_log_file, "a", encoding="utf-8", buffering=1)

    if not silent:
        print(f"[*] Spawning ScanScribe in background on port {port}...")

    os.chdir(str(BASE_DIR))

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BASE_DIR) + (os.pathsep + env["PYTHONPATH"] if "PYTHONPATH" in env else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["SCANSCRIBE_DAEMON"] = "1"

    if sys.platform == "win32":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(
            cmd,
            stdout=boot_fh,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            cwd=str(BASE_DIR),
            env=env,
            close_fds=True,
        )
    else:
        proc = subprocess.Popen(
            cmd,
            stdout=boot_fh,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            cwd=str(BASE_DIR),
            env=env,
            close_fds=True,
        )

    boot_fh.close()

    _save_pid(proc.pid, port)

    # Wait for server to become healthy (give models up to 24s to load on CPU)
    started = False
    for _ in range(60):
        time.sleep(0.4)
        if _check_health(port, timeout=0.5):
            started = True
            break
        if proc.poll() is not None:
            break

    if not started and proc.poll() is not None:
        print(f"[X] ScanScribe failed to start (exit code {proc.returncode}). Check logs at: {LOG_FILE}", file=sys.stderr)
        _remove_pid()
        return 1

    if not silent:
        print("\n========================================================")
        print("  ScanScribe is running in the background!")
        print(f"  PID:    {proc.pid}")
        print(f"  Web UI: http://localhost:{port}")
        print(f"  Logs:   {LOG_FILE}")
        print("========================================================")
        print("  Useful CLI commands:")
        print("    scanscribe logs     - View live transcription logs")
        print("    scanscribe status   - Check health & system stats")
        print("    scanscribe stop     - Gracefully stop ScanScribe")
        print("========================================================\n")
        try:
            webbrowser.open(f"http://localhost:{port}")
        except Exception:
            pass

    return 0


def cmd_stop(args):
    """Stop ScanScribe server."""
    target_port = getattr(args, "port", None) or DEFAULT_PORT

    if systemd_manages_service():
        print(f"[*] ScanScribe is managed by systemd ({SYSTEMD_UNIT}); using systemctl.")
        rc = _run_systemctl("stop")
        if rc == 0:
            _remove_pid()
            print("[✓] ScanScribe stopped.")
        return rc

    pid, port = _get_stored_pid(fallback_port=target_port)
    if not pid:
        pid = _find_pid_listening_on_port(target_port)
        if pid:
            port = target_port

    if not pid:
        print("[!] ScanScribe does not appear to be running.")
        _remove_pid()
        return 0

    print(f"[*] Stopping ScanScribe (PID: {pid})...")

    stopped = False
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            print(f"Error stopping process: {e}", file=sys.stderr)

        for _ in range(25):
            time.sleep(0.2)
            if not _is_pid_running(pid):
                stopped = True
                break

        if not stopped and _is_pid_running(pid):
            try:
                import ctypes
                PROCESS_TERMINATE = 0x0001
                handle = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
                if handle:
                    ctypes.windll.kernel32.TerminateProcess(handle, 1)
                    ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(20):
                time.sleep(0.25)
                if not _is_pid_running(pid):
                    stopped = True
                    break
            if _is_pid_running(pid):
                os.kill(pid, signal.SIGKILL)
        except Exception as e:
            print(f"Error stopping process: {e}", file=sys.stderr)

    _remove_pid()

    # Clean up any remaining process still binding the port
    remaining_pid = _find_pid_listening_on_port(port)
    if remaining_pid and remaining_pid != pid:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(remaining_pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.kill(remaining_pid, signal.SIGKILL)
        except Exception:
            pass

    print("[✓] ScanScribe stopped.")
    return 0


def cmd_restart(args):
    """Restart ScanScribe server."""
    if systemd_manages_service():
        print(f"[*] ScanScribe is managed by systemd ({SYSTEMD_UNIT}); using systemctl.")
        rc = _run_systemctl("restart")
        if rc == 0:
            print("[✓] ScanScribe restarted.")
        return rc
    cmd_stop(args)
    time.sleep(1)
    return cmd_start(args)


def cmd_status(args):
    """Check ScanScribe status."""
    target_port = getattr(args, "port", None) or DEFAULT_PORT

    if systemd_manages_service():
        try:
            probe = subprocess.run(
                ["systemctl", "is-active", SYSTEMD_UNIT],
                capture_output=True,
                text=True,
                timeout=5,
            )
            print(f"[i] systemd: {SYSTEMD_UNIT} is {probe.stdout.strip() or 'unknown'}")
        except (OSError, subprocess.SubprocessError):
            pass

    pid, port = _get_stored_pid(fallback_port=target_port)
    if not pid:
        print("[X] ScanScribe is NOT running.")
        try:
            update_info = check_for_updates(target_branch=current_branch(), timeout=2.0)
            print_update_banner(update_info)
        except Exception as ex:
            logger.debug(f"Update check failed on status: {ex}")
        return 1

    is_healthy = _check_health(port)
    health_str = "Healthy (HTTP 200)" if is_healthy else "Starting / Unresponsive"

    print("\n--------------------------------------------------------")
    print(f"  ScanScribe Status: RUNNING")
    print(f"  PID:        {pid}")
    print(f"  URL:        http://localhost:{port}")
    print(f"  Health:     {health_str}")
    print(f"  Log File:   {LOG_FILE}")
    print("--------------------------------------------------------\n")
    try:
        update_info = check_for_updates(target_branch="main", timeout=2.0)
        print_update_banner(update_info)
    except Exception as ex:
        logger.debug(f"Update check failed on status: {ex}")
    return 0


def cmd_logs(args):
    """View / tail ScanScribe log file."""
    if not LOG_FILE.is_file():
        print(f"[!] No log file found at {LOG_FILE}. Has ScanScribe been started?")
        return 1

    num_lines = args.lines or 50
    follow = not args.no_follow

    print(f"[*] Reading logs from {LOG_FILE} (Ctrl+C to exit)...")
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
            enc = getattr(sys.stdout, "encoding", "ascii") or "ascii"
            for line in lines[-num_lines:]:
                try:
                    sys.stdout.write(line)
                except UnicodeEncodeError:
                    sys.stdout.write(line.encode(enc, errors="backslashreplace").decode(enc, errors="replace"))
            sys.stdout.flush()

            if not follow:
                return 0

            # Follow mode
            f.seek(0, os.SEEK_END)
            while True:
                line = f.readline()
                if line:
                    try:
                        sys.stdout.write(line)
                        sys.stdout.flush()
                    except UnicodeEncodeError:
                        sys.stdout.write(line.encode(enc, errors="backslashreplace").decode(enc, errors="replace"))
                        sys.stdout.flush()
                else:
                    time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n[*] Exited log viewer.")
    return 0


def cmd_open(args):
    """Open ScanScribe in default browser."""
    _, port = _get_stored_pid()
    url = f"http://localhost:{port}"
    print(f"[*] Opening {url} in your browser...")
    webbrowser.open(url)
    return 0


def cmd_uninstall(args):
    """Uninstall ScanScribe: stop server, remove autostart, clean PATH, clear caches and venv."""
    force = getattr(args, "yes", False)
    purge = getattr(args, "purge", False)

    print("\n========================================================")
    print("                ScanScribe Uninstaller                  ")
    print("========================================================")
    print("This will:")
    print("  1. Stop any running ScanScribe background service")
    print("  2. Remove background tasks (Task Scheduler / systemd)")
    print("  3. Remove ScanScribe from user PATH and /usr/local/bin")
    print("  4. Clear all Python bytecode caches (__pycache__, *.pyc)")
    print("  5. Remove isolated virtual environment (.venv) & dependencies")
    if purge:
        print("\n  [!] PURGE ENABLED: Will permanently delete database, audio storage,")
        print("      logs, and local configurations (.env, config.yml)!")
    else:
        print("\n  [i] User database (data/), recordings (audio_storage/),")
        print("      models, and config will be PRESERVED.")
    print("========================================================\n")

    if not force:
        try:
            resp = input("Are you sure you want to proceed? [y/N]: ").strip().lower()
            if resp not in ("y", "yes"):
                print("Uninstall cancelled.")
                return 0
        except (KeyboardInterrupt, EOFError):
            print("\nUninstall cancelled.")
            return 0

    # 1. Stop server
    cmd_stop(args)

    # 2. Remove Task Scheduler (Windows) or systemd (Linux)
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["schtasks", "/delete", "/tn", "ScanScribe", "/f"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print("[✓] Removed Windows Task Scheduler task (ScanScribe).")
        except Exception as e:
            print(f"[!] Note: Could not remove Task Scheduler task: {e}")
    else:
        # System-level unit written by the native installer when --autostart true.
        system_unit = Path("/etc/systemd/system/scanscribe.service")
        if system_unit.is_file():
            try:
                subprocess.run(
                    ["sudo", "-n", "systemctl", "disable", "--now", SYSTEMD_UNIT],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=120,
                )
                subprocess.run(
                    ["sudo", "-n", "rm", "-f", str(system_unit)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
                subprocess.run(
                    ["sudo", "-n", "systemctl", "daemon-reload"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
                print("[✓] Removed system-level systemd service.")
            except (OSError, subprocess.SubprocessError) as e:
                print(f"[!] Note: Could not remove system service: {e}")

        systemd_unit = Path.home() / ".config" / "systemd" / "user" / "scanscribe.service"
        if systemd_unit.is_file():
            try:
                subprocess.run(
                    ["systemctl", "--user", "disable", "--now", "scanscribe"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                systemd_unit.unlink(missing_ok=True)
                subprocess.run(
                    ["systemctl", "--user", "daemon-reload"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                print("[✓] Removed systemd user service.")
            except Exception as e:
                print(f"[!] Note: Could not remove systemd service: {e}")

    # 3. Remove the /usr/local/bin symlink, then clean user PATH on Windows
    if sys.platform != "win32":
        cli_link = Path("/usr/local/bin/scanscribe")
        if cli_link.is_symlink() or cli_link.exists():
            try:
                subprocess.run(
                    ["sudo", "-n", "rm", "-f", str(cli_link)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
                print(f"[✓] Removed {cli_link}.")
            except (OSError, subprocess.SubprocessError) as e:
                print(f"[!] Note: Could not remove {cli_link}: {e}")

    if sys.platform == "win32":
        bin_dir = str(BASE_DIR / "bin")
        try:
            ps_script = (
                f'$p = [Environment]::GetEnvironmentVariable("PATH", "User"); '
                f'if ($p) {{ $new = ($p -split ";" | Where-Object {{ $_ -and $_.Trim() -ne "{bin_dir}" }}) -join ";"; '
                f'[Environment]::SetEnvironmentVariable("PATH", $new, "User") }}'
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print("[✓] Cleaned ScanScribe bin directory from user PATH.")
        except Exception as e:
            print(f"[!] Note: Could not clean PATH: {e}")

    # 4. Clear Python caches
    pycache_count = 0
    pyc_count = 0
    for root, dirs, files in os.walk(BASE_DIR):
        if ".git" in root or ".venv" in root:
            continue
        for d in list(dirs):
            if d == "__pycache__":
                pycache_dir = Path(root) / d
                try:
                    shutil.rmtree(pycache_dir, ignore_errors=True)
                    pycache_count += 1
                except Exception as ex:
                    logger.warning("Could not clear pycache folder %s: %s", pycache_dir, ex)
        for f in files:
            if f.endswith((".pyc", ".pyo")):
                try:
                    (Path(root) / f).unlink(missing_ok=True)
                    pyc_count += 1
                except Exception as ex:
                    logger.warning("Could not unlink bytecode file %s: %s", f, ex)

    print(f"[✓] Cleared Python cache ({pycache_count} __pycache__ folders, {pyc_count} .pyc files).")

    # 5. Optional Purge
    if purge:
        for folder_name in ["data", "audio_storage", "models", "logs"]:
            f_path = BASE_DIR / folder_name
            if f_path.is_dir():
                try:
                    shutil.rmtree(f_path, ignore_errors=True)
                except Exception as ex:
                    logger.warning("Could not purge directory %s: %s", f_path, ex)
        for conf_file in [".env", "config.yml"]:
            c_path = BASE_DIR / conf_file
            if c_path.is_file():
                try:
                    c_path.unlink(missing_ok=True)
                except Exception as ex:
                    logger.warning("Could not delete config file %s: %s", c_path, ex)
        print("[✓] Purged database, audio storage, models, and local configuration.")

    # 6. Remove .venv and dependencies
    venv_dir = BASE_DIR / ".venv"
    if venv_dir.is_dir():
        is_inside_venv = False
        try:
            is_inside_venv = venv_dir.resolve() in Path(sys.executable).resolve().parents
        except Exception as ex:
            logger.warning("Could not determine if executing inside venv: %s", ex)

        if is_inside_venv and sys.platform == "win32":
            del_cmd = f'timeout /t 1 /nobreak >nul & rmdir /s /q "{venv_dir}"'
            DETACHED = 0x00000008 | 0x00000200
            subprocess.Popen(
                f'cmd.exe /c "{del_cmd}"',
                shell=True,
                creationflags=DETACHED,
            )
            print("[✓] Virtual environment (.venv) scheduled for deletion.")
        else:
            try:
                shutil.rmtree(venv_dir, ignore_errors=True)
                print("[✓] Removed virtual environment (.venv) and all dependencies.")
            except Exception as e:
                print(f"[!] Warning: Could not completely remove .venv: {e}")

    # Remove PID file
    _remove_pid()

    print("\n[✓] ScanScribe has been uninstalled successfully.\n")
    return 0


def check_for_updates(target_branch: str = "main", timeout: float = 3.0) -> dict | None:
    """Check if the remote repository has newer commits on target_branch.

    Returns a dict with 'local_sha', 'remote_sha', and 'branch' if an update is available,
    or None if up to date or network unreachable.
    """
    git_dir = BASE_DIR / ".git"
    if not git_dir.is_dir():
        return None

    try:
        local_sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(BASE_DIR),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
        ).strip()

        out = subprocess.check_output(
            ["git", "ls-remote", "origin", f"refs/heads/{target_branch}"],
            cwd=str(BASE_DIR),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
        ).strip()

        if not out:
            return None

        remote_sha = out.split()[0][:7]
        if local_sha and remote_sha and local_sha != remote_sha:
            return {
                "local_sha": local_sha,
                "remote_sha": remote_sha,
                "branch": target_branch,
            }
        return None
    except Exception as ex:
        logger.debug("Update check skipped or timed out: %s", ex)
        return None


def print_update_banner(update_info: dict | None) -> None:
    """Print an eye-catching informational banner when an update is available."""
    if not update_info:
        return
    local = update_info.get("local_sha", "unknown")
    remote = update_info.get("remote_sha", "unknown")
    branch = update_info.get("branch", "main")

    banner = (
        "\n"
        "====================================================================\n"
        f"  [*] New ScanScribe update available on '{branch}'!\n"
        f"      Current commit: {local}  -->  Latest: {remote}\n"
        "      Run 'scanscribe update' to upgrade and apply migrations.\n"
        "====================================================================\n"
    )
    print(banner)


def _is_instance_running(target_port: int) -> tuple[bool, int | None, int]:
    """Return (is_running, pid, port) for any running ScanScribe instance."""
    pid, port = _get_stored_pid(fallback_port=target_port)
    if not pid:
        pid = _find_pid_listening_on_port(target_port)
        if pid:
            port = target_port

    is_running = bool(pid and _is_pid_running(pid))
    if not is_running and _check_health(port, timeout=0.5):
        is_running = True

    return is_running, pid, port


def _capture_git_rollback_state(repo_dir: Path) -> tuple[str | None, bool]:
    """Return (full_head_sha, working_tree_clean) for safe rollback on failed updates."""
    try:
        full_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_dir),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None, False

    try:
        porcelain = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(repo_dir),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return full_sha or None, (porcelain == "")
    except (OSError, subprocess.SubprocessError):
        return full_sha or None, False


def _print_backup_summary(manifest: dict | None) -> None:
    if not manifest:
        print("[i] No existing database or config files found to back up.")
        return
    files = manifest.get("files") or {}
    items = []
    if files.get("db", {}).get("backed_up"):
        size_mb = files["db"].get("size_bytes", 0) / (1024 * 1024)
        items.append(f"scanscribe.db ({size_mb:.1f} MB)")
    if files.get("config", {}).get("backed_up"):
        items.append("config.yml")
    if files.get("env", {}).get("backed_up"):
        items.append(".env")
    print(f"[✓] Backup created: {manifest['snapshot_dir']}")
    if items:
        print(f"    Included: {', '.join(items)}")


def cmd_backup(args) -> int:
    """Create a verified backup snapshot of scanscribe.db, config.yml, and .env."""
    reason = getattr(args, "reason", "manual")
    if not isinstance(reason, str) or not reason.strip():
        reason = "manual"
    raw_keep = getattr(args, "keep", db_backup.DEFAULT_KEEP_BACKUPS)
    keep = raw_keep if isinstance(raw_keep, int) and not isinstance(raw_keep, bool) else db_backup.DEFAULT_KEEP_BACKUPS

    git_sha, _ = _capture_git_rollback_state(BASE_DIR) if (BASE_DIR / ".git").is_dir() else (None, False)
    try:
        manifest = db_backup.create_backup(
            reason=reason,
            base_dir=BASE_DIR,
            keep=keep,
            git_sha=git_sha,
            git_branch=current_branch() if git_sha else None,
        )
    except db_backup.BackupError as exc:
        print(f"[X] Backup failed: {exc}", file=sys.stderr)
        return 1

    _print_backup_summary(manifest)
    return 0


def cmd_backups(args) -> int:
    """List available ScanScribe database and configuration backup snapshots."""
    items = db_backup.list_backups(base_dir=BASE_DIR)
    if not items:
        paths = db_backup.resolve_install_paths(BASE_DIR)
        print(f"[i] No backups found in {paths['backup_root']}.")
        return 0

    print("\n========================================================")
    print("               ScanScribe Backup Snapshots              ")
    print("========================================================")
    for item in items:
        files = item.get("files") or {}
        parts = []
        if files.get("db", {}).get("backed_up"):
            db_mb = files["db"].get("size_bytes", 0) / (1024 * 1024)
            parts.append(f"db ({db_mb:.1f} MB)")
        if files.get("config", {}).get("backed_up"):
            parts.append("config.yml")
        if files.get("env", {}).get("backed_up"):
            parts.append(".env")
        sha = (item.get("git_sha") or "")[:7]
        sha_txt = f"  sha={sha}" if sha else ""
        print(
            f"  {item.get('snapshot_id')}\n"
            f"    created={item.get('created_at')}  reason={item.get('reason')}{sha_txt}\n"
            f"    files={', '.join(parts) if parts else 'none'}"
        )
    print("========================================================\n")
    return 0


def cmd_restore(args) -> int:
    """Restore scanscribe.db and/or config files from a backup snapshot."""
    target_port = getattr(args, "port", None)
    if not isinstance(target_port, int) or isinstance(target_port, bool):
        target_port = DEFAULT_PORT

    is_running, pid, port = _is_instance_running(target_port)
    if is_running:
        pid_info = f" (PID: {pid})" if pid else ""
        print(f"[X] Error: ScanScribe is currently running on port {port}{pid_info}.")
        print("[X] Stop ScanScribe before restoring to prevent file locking and database corruption.")
        print("[!] Please run 'scanscribe stop' before running 'scanscribe restore'.\n")
        return 1

    snapshot = getattr(args, "snapshot", None)
    if not isinstance(snapshot, str):
        snapshot = None
    latest = getattr(args, "latest", False) is True
    db_only = getattr(args, "db_only", False) is True
    config_only = getattr(args, "config_only", False) is True
    auto_yes = getattr(args, "yes", False) is True

    if not snapshot and not latest:
        print("[!] Specify a snapshot ID/path or pass --latest.", file=sys.stderr)
        cmd_backups(args)
        return 1

    paths = db_backup.resolve_install_paths(BASE_DIR)
    try:
        if latest:
            available = db_backup.list_backups(backup_root=paths["backup_root"])
            if not available:
                print(f"[X] No backups found in {paths['backup_root']}.", file=sys.stderr)
                return 1
            snap_label = available[0]["snapshot_id"]
        else:
            snap_label = str(snapshot)

        if not auto_yes:
            targets = "scanscribe.db" if db_only else ("config.yml and .env" if config_only else "scanscribe.db, config.yml, and .env")
            try:
                resp = input(f"Restore {targets} from '{snap_label}'? [y/N]: ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                print("\nRestore cancelled.")
                return 0
            if resp not in ("y", "yes"):
                print("Restore cancelled.")
                return 0

        res = db_backup.restore_backup(
            snapshot=snapshot,
            latest=latest,
            restore_db=not config_only,
            restore_config=not db_only,
            restore_env=not db_only,
            base_dir=BASE_DIR,
        )
    except db_backup.RestoreError as exc:
        print(f"[X] Restore failed: {exc}", file=sys.stderr)
        return 1

    print(f"[✓] Restored {', '.join(res['restored_files'])} from snapshot '{res['snapshot_id']}'.")
    return 0


def cmd_update(args) -> int:
    """Update ScanScribe codebase, sync packages, and run database migrations."""
    branch = getattr(args, "branch", "main") or "main"
    force = getattr(args, "force", False) is True
    auto_restart = getattr(args, "restart", False) is True
    no_backup = getattr(args, "no_backup", False) is True
    raw_keep = getattr(args, "keep_backups", db_backup.DEFAULT_KEEP_BACKUPS)
    keep_backups = (
        raw_keep
        if isinstance(raw_keep, int) and not isinstance(raw_keep, bool)
        else db_backup.DEFAULT_KEEP_BACKUPS
    )

    print(f"\n========================================================")
    print(f"               ScanScribe Update Manager                ")
    print(f"========================================================")
    print(f"  Target Branch : {branch}")
    print(f"  Install Root  : {BASE_DIR}\n")

    # Check if instance is running before executing any update operations
    target_port = getattr(args, "port", None)
    if not isinstance(target_port, int) or isinstance(target_port, bool):
        target_port = DEFAULT_PORT

    is_running, pid, port = _is_instance_running(target_port)

    if is_running:
        pid_info = f" (PID: {pid})" if pid else ""
        print(f"[X] Error: ScanScribe is currently running on port {port}{pid_info}.")
        print("[X] The instance must be stopped before executing the update to prevent file locking and database corruption.")
        print("[!] Please run 'scanscribe stop' before running 'scanscribe update'.\n")
        return 1

    paths = db_backup.resolve_install_paths(BASE_DIR)
    try:
        mig_state = db_backup.get_db_migration_state(paths["db_path"], BASE_DIR)
    except db_backup.BackupError as exc:
        print(f"[X] Could not inspect database before update: {exc}", file=sys.stderr)
        return 1

    git_dir = BASE_DIR / ".git"
    is_git = git_dir.is_dir()
    pre_update_sha: str | None = None
    was_clean = False
    snapshot: dict | None = None

    def _ensure_pre_update_backup(commit_sha: str | None = None) -> bool:
        nonlocal snapshot
        if no_backup or snapshot is not None:
            return True
        print("[*] Creating pre-update backup (scanscribe.db, config.yml, .env)...")
        try:
            snapshot = db_backup.create_backup(
                reason="update",
                base_dir=BASE_DIR,
                keep=keep_backups,
                git_sha=commit_sha,
                git_branch=branch,
            )
        except db_backup.BackupError as exc:
            print(f"[X] Pre-update backup failed; aborting update: {exc}", file=sys.stderr)
            return False
        _print_backup_summary(snapshot)
        return True

    if is_git:
        try:
            print(f"[*] Fetching updates from origin/{branch}...")
            subprocess.run(
                ["git", "fetch", "origin", branch],
                cwd=str(BASE_DIR),
                check=True,
            )

            local_sha = subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(BASE_DIR),
                text=True,
            ).strip()

            remote_sha = subprocess.check_output(
                ["git", "rev-parse", "--short", f"origin/{branch}"],
                cwd=str(BASE_DIR),
                text=True,
            ).strip()

            if local_sha == remote_sha and not force:
                print(f"[✓] ScanScribe is already up to date ({local_sha} on {branch}).")
                if mig_state["state"] == "pending" or (
                    mig_state["state"] == "unstamped_legacy" and mig_state.get("inferred_revision")
                ):
                    if not _ensure_pre_update_backup(commit_sha=local_sha):
                        return 1
            else:
                pre_update_sha, was_clean = _capture_git_rollback_state(BASE_DIR)
                if not _ensure_pre_update_backup(commit_sha=pre_update_sha or local_sha):
                    return 1
                print(f"[*] Updating from {local_sha} -> {remote_sha}...")
                subprocess.run(
                    ["git", "pull", "origin", branch],
                    cwd=str(BASE_DIR),
                    check=True,
                )
                print(f"[✓] Codebase updated successfully to commit {remote_sha}.")
        except subprocess.CalledProcessError as e:
            print(f"[X] Git update failed: {e}")
            return 1
    else:
        if not _ensure_pre_update_backup():
            return 1
        print(f"[*] Non-git installation detected. Downloading archive from GitHub...")
        zip_url = f"https://github.com/xxbubziexx/scanscribe/archive/refs/heads/{branch}.zip"
        temp_zip = Path(os.environ.get("TEMP", "/tmp")) / f"scanscribe-{branch}.zip"
        temp_extract = Path(os.environ.get("TEMP", "/tmp")) / "scanscribe-update-extract"
        try:
            urllib.request.urlretrieve(zip_url, str(temp_zip))
            import zipfile
            with zipfile.ZipFile(temp_zip, "r") as zf:
                zf.extractall(temp_extract)

            extracted_subdirs = [p for p in temp_extract.iterdir() if p.is_dir()]
            if extracted_subdirs:
                src_dir = extracted_subdirs[0]
                for item in src_dir.iterdir():
                    if item.name in (".venv", "data", "audio_storage", "logs", "models", ".env", "config.yml"):
                        continue
                    dest = BASE_DIR / item.name
                    if item.is_dir():
                        shutil.copytree(item, dest, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dest)
                print(f"[✓] Files updated from release archive.")
            shutil.rmtree(temp_extract, ignore_errors=True)
            temp_zip.unlink(missing_ok=True)
        except Exception as e:
            print(f"[X] Archive update failed: {e}", file=sys.stderr)
            if snapshot is not None:
                print(f"[i] Pre-update backup is preserved at: {snapshot['snapshot_dir']}", file=sys.stderr)
            return 1

    # Locate Python runtime and uv
    venv_python = BASE_DIR / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not venv_python.exists():
        venv_python = Path(sys.executable)

    uv_exe = BASE_DIR / "bin" / ("uv.exe" if sys.platform == "win32" else "uv")
    if not uv_exe.exists():
        uv_cmd = shutil.which("uv")
        if uv_cmd:
            uv_exe = Path(uv_cmd)

    # Sync dependencies
    req_file = BASE_DIR / "requirements.txt"
    if uv_exe.exists() and req_file.exists():
        print(f"[*] Synchronizing Python dependencies with uv...")
        try:
            subprocess.run(
                [str(uv_exe), "pip", "install", "-r", str(req_file), "--python", str(venv_python)],
                cwd=str(BASE_DIR),
                check=True,
            )
            subprocess.run(
                [str(uv_exe), "pip", "install", "--no-deps", "-e", str(BASE_DIR), "--python", str(venv_python)],
                cwd=str(BASE_DIR),
                check=True,
            )
            print("[✓] Python dependencies synchronized.")
        except Exception as e:
            print(f"[!] Warning: Dependency sync warning: {e}")
    elif req_file.exists():
        print(f"[*] Verifying Python packages...")
        try:
            subprocess.run(
                [str(venv_python), "-m", "pip", "install", "-r", str(req_file)],
                cwd=str(BASE_DIR),
                check=False,
            )
        except Exception as e:
            logger.warning("pip install fallback warning: %s", e)

    # Refresh migration state after code pull (new revisions may have landed)
    try:
        post_mig_state = db_backup.get_db_migration_state(paths["db_path"], BASE_DIR)
    except db_backup.BackupError:
        post_mig_state = mig_state

    mig_env = os.environ.copy()
    mig_env["DB_PATH"] = str(paths["db_path"])
    mig_env["CONFIG_PATH"] = str(paths["config_path"])

    def _run_update_alembic() -> None:
        inferred_rev = (
            post_mig_state.get("inferred_revision")
            if post_mig_state["state"] == "unstamped_legacy"
            else None
        )
        if inferred_rev:
            print(
                f"[*] Unstamped legacy ScanScribe database detected (inferred revision: {inferred_rev}). "
                f"Stamping '{inferred_rev}'..."
            )
            subprocess.run(
                [str(venv_python), "-m", "alembic", "stamp", inferred_rev],
                cwd=str(BASE_DIR),
                env=mig_env,
                check=True,
            )
        print("[*] Running database migrations (alembic upgrade head)...")
        subprocess.run(
            [str(venv_python), "-m", "alembic", "upgrade", "head"],
            cwd=str(BASE_DIR),
            env=mig_env,
            check=True,
        )
        print("[✓] Database schema is up to date.")

    if post_mig_state["state"] == "unstamped_legacy" and not post_mig_state.get("inferred_revision"):
        print(
            "[!] Database has existing tables without an alembic_version table and does not match "
            "a known ScanScribe schema.\n"
            "[!] Skipping automatic 'alembic upgrade head' to avoid colliding with existing tables.\n"
            f"[!] Back up {paths['db_path']} and inspect schema revisions manually before running Alembic."
        )
    else:
        if post_mig_state["state"] == "unstamped_legacy" and not _ensure_pre_update_backup(
            commit_sha=pre_update_sha
        ):
            return 1
        try:
            _run_update_alembic()
        except (subprocess.CalledProcessError, OSError) as exc:
            print(f"[X] Database migration failed: {exc}", file=sys.stderr)
            if snapshot is not None:
                print(
                    f"[*] Failsafe: restoring database and config from {snapshot['snapshot_dir']}...",
                    file=sys.stderr,
                )
                try:
                    res = db_backup.restore_backup(
                        snapshot=snapshot["snapshot_dir"],
                        base_dir=BASE_DIR,
                    )
                    print(
                        f"[✓] Restored {', '.join(res['restored_files'])} from {res['snapshot_id']}.",
                        file=sys.stderr,
                    )
                except db_backup.RestoreError as r_exc:
                    print(f"[X] CRITICAL: Failsafe restore failed: {r_exc}", file=sys.stderr)

            if is_git and pre_update_sha:
                current_sha, _ = _capture_git_rollback_state(BASE_DIR)
                if current_sha and current_sha != pre_update_sha:
                    if was_clean:
                        try:
                            subprocess.run(
                                ["git", "reset", "--hard", pre_update_sha],
                                cwd=str(BASE_DIR),
                                check=True,
                            )
                            print(
                                f"[✓] Rolled back git repository to pre-update commit {pre_update_sha[:7]}.",
                                file=sys.stderr,
                            )
                        except (subprocess.CalledProcessError, OSError) as g_exc:
                            print(
                                f"[!] Could not roll back git automatically ({g_exc}). "
                                f"Run: git reset --hard {pre_update_sha}",
                                file=sys.stderr,
                            )
                    else:
                        print(
                            "[!] Working tree had local modifications before update; "
                            f"skipping automatic 'git reset --hard {pre_update_sha[:7]}'. "
                            f"Review changes or reset manually: git reset --hard {pre_update_sha}",
                            file=sys.stderr,
                        )
            elif snapshot is not None:
                print(
                    "[!] Please inspect the error before restarting ScanScribe.",
                    file=sys.stderr,
                )

            return 1

    if auto_restart:
        print("\n[*] Restarting updated ScanScribe service...")
        # Restart, not start: on a systemd-managed install, `start` on an already-running
        # unit is a no-op and would leave the old code serving.
        return cmd_restart(args)

    print("\n[✓] Update complete! Start ScanScribe anytime with: scanscribe start\n")
    return 0



