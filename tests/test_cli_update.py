from pathlib import Path
import sqlite3
import subprocess
from unittest.mock import MagicMock, patch
import pytest
from app import db_backup
from app import server_control as sc


def test_check_for_updates_detects_difference():
    with patch("subprocess.check_output") as mock_check:
        mock_check.side_effect = [
            "abc1234\n",  # local_sha
            "def5678\trefs/heads/main\n",  # ls-remote
        ]
        info = sc.check_for_updates(target_branch="main", timeout=1.0)
        assert info is not None
        assert info["local_sha"] == "abc1234"
        assert info["remote_sha"] == "def5678"
        assert info["branch"] == "main"


def test_check_for_updates_none_when_equal():
    with patch("subprocess.check_output") as mock_check:
        mock_check.side_effect = [
            "abc1234\n",  # local_sha
            "abc1234\trefs/heads/main\n",  # ls-remote
        ]
        info = sc.check_for_updates(target_branch="main", timeout=1.0)
        assert info is None


def test_check_for_updates_exception_returns_none():
    with patch("subprocess.check_output", side_effect=Exception("network down")):
        info = sc.check_for_updates(target_branch="main", timeout=1.0)
        assert info is None


def test_print_update_banner(capsys):
    sc.print_update_banner(None)
    captured = capsys.readouterr()
    assert captured.out == ""

    sc.print_update_banner({"local_sha": "abc1234", "remote_sha": "def5678", "branch": "main"})
    captured = capsys.readouterr()
    assert "New ScanScribe update available on 'main'!" in captured.out
    assert "abc1234" in captured.out
    assert "def5678" in captured.out
    assert "scanscribe update" in captured.out


def test_cmd_update_already_up_to_date(capsys):
    args = MagicMock()
    args.branch = "main"
    args.force = False
    args.yes = True
    args.restart = False

    with patch("subprocess.run") as mock_run, \
         patch("subprocess.check_output") as mock_out, \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False):
        mock_out.side_effect = ["abc1234\n", "abc1234\n"]
        rc = sc.cmd_update(args)
        assert rc == 0
        captured = capsys.readouterr()
        assert "already up to date" in captured.out


def test_cmd_update_aborts_when_instance_running(capsys):
    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False

    with patch("subprocess.run") as mock_run, \
         patch.object(sc, "_get_stored_pid", return_value=(9999, 8000)), \
         patch.object(sc, "_is_pid_running", return_value=True):
        rc = sc.cmd_update(args)
        assert rc == 1
        captured = capsys.readouterr()
        assert "Error: ScanScribe is currently running on port 8000 (PID: 9999)" in captured.out
        assert "The instance must be stopped before executing the update" in captured.out
        assert "scanscribe stop" in captured.out
        # Subprocess (git fetch/pull) must NOT be called
        mock_run.assert_not_called()


def test_cmd_update_aborts_when_port_listener_running(capsys):
    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False

    with patch("subprocess.run") as mock_run, \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=8888), \
         patch.object(sc, "_is_pid_running", return_value=True):
        rc = sc.cmd_update(args)
        assert rc == 1
        captured = capsys.readouterr()
        assert "Error: ScanScribe is currently running on port 8000 (PID: 8888)" in captured.out
        assert "scanscribe stop" in captured.out
        mock_run.assert_not_called()


def test_cmd_update_aborts_when_health_check_responds(capsys):
    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False

    with patch("subprocess.run") as mock_run, \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=True):
        rc = sc.cmd_update(args)
        assert rc == 1
        captured = capsys.readouterr()
        assert "Error: ScanScribe is currently running on port 8000" in captured.out
        assert "scanscribe stop" in captured.out
        mock_run.assert_not_called()


def test_cmd_update_restarts_when_requested():
    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = True

    with patch("subprocess.run"), \
         patch("subprocess.check_output", return_value="abc1234\n"), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False), \
         patch.object(sc, "cmd_start", return_value=0) as mock_start:
        rc = sc.cmd_update(args)
        assert rc == 0
        mock_start.assert_called_once_with(args)


def _setup_fake_install(root: Path, *, db_text: str = "original", cfg_text: str = "mode: orig\n", env_text: str = "SECRET_KEY=orig\n") -> dict[str, Path]:
    (root / ".git").mkdir(parents=True, exist_ok=True)
    db_path = root / "data" / "scanscribe.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE items (val TEXT);")
    conn.execute("INSERT INTO items (val) VALUES (?);", (db_text,))
    conn.commit()
    conn.close()

    cfg_path = root / "config.yml"
    cfg_path.write_text(cfg_text, encoding="utf-8")
    env_path = root / ".env"
    env_path.write_text(env_text, encoding="utf-8")
    return {"db": db_path, "cfg": cfg_path, "env": env_path}


def test_cmd_update_creates_backup_before_pull(tmp_path: Path, monkeypatch):
    files = _setup_fake_install(tmp_path)
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)

    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False
    args.no_backup = False
    args.keep_backups = 5

    run_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        run_cmds.append(cmd)
        # Verify backup already exists on disk before git pull executes
        if cmd[:2] == ["git", "pull"]:
            backups = db_backup.list_backups(base_dir=tmp_path)
            assert len(backups) == 1
            snap_dir = Path(backups[0]["snapshot_dir"])
            assert (snap_dir / "scanscribe.db").is_file()
            assert (snap_dir / "config.yml").is_file()
            assert (snap_dir / ".env").is_file()
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run), \
         patch("subprocess.check_output", side_effect=[
             "1111111\n",  # local short
             "2222222\n",  # remote short
             "1111111000000000\n",  # full pre-update SHA
             "",  # git status --porcelain (clean)
         ]), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False):
        rc = sc.cmd_update(args)

    assert rc == 0
    assert any(c[:2] == ["git", "pull"] for c in run_cmds)
    assert files["db"].is_file()


def test_cmd_update_aborts_before_pull_when_backup_fails(tmp_path: Path, monkeypatch, capsys):
    _setup_fake_install(tmp_path)
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)

    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False
    args.no_backup = False
    args.keep_backups = 5

    run_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        run_cmds.append(cmd)
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run), \
         patch("subprocess.check_output", side_effect=[
             "1111111\n",
             "2222222\n",
             "1111111000000000\n",
             "",
         ]), \
         patch.object(db_backup, "create_backup", side_effect=db_backup.InsufficientDiskSpaceError("disk full")), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False):
        rc = sc.cmd_update(args)

    assert rc == 1
    assert not any(c[:2] == ["git", "pull"] for c in run_cmds)
    captured = capsys.readouterr()
    assert "Pre-update backup failed; aborting update" in captured.err


def test_cmd_update_failsafe_restores_db_config_and_clean_git_on_migration_failure(tmp_path: Path, monkeypatch):
    files = _setup_fake_install(tmp_path, db_text="pre-update-good", cfg_text="mode: good\n", env_text="SECRET_KEY=good\n")
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)

    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = True
    args.no_backup = False
    args.keep_backups = 5

    # Give DB an alembic_version table so cmd_update executes alembic upgrade head
    conn = sqlite3.connect(str(files["db"]))
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('a95e5b291054');")
    conn.commit()
    conn.close()

    run_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        run_cmds.append(cmd)
        if "alembic" in cmd:
            # Corrupt DB, config, and .env before failing migration
            c = sqlite3.connect(str(files["db"]))
            c.execute("DELETE FROM items;")
            c.execute("INSERT INTO items (val) VALUES ('corrupted-after-update');")
            c.commit()
            c.close()
            files["cfg"].write_text("mode: broken\n", encoding="utf-8")
            files["env"].write_text("SECRET_KEY=broken\n", encoding="utf-8")
            raise subprocess.CalledProcessError(1, cmd)
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run), \
         patch("subprocess.check_output", side_effect=[
             "1111111\n",  # local short
             "2222222\n",  # remote short
             "1111111000000000\n",  # pre-update SHA
             "",  # clean working tree
             "2222222000000000\n",  # post-pull SHA during rollback check
             "",  # porcelain status
         ]), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False), \
         patch.object(sc, "cmd_restart") as mock_restart:
        rc = sc.cmd_update(args)

    assert rc == 1
    mock_restart.assert_not_called()

    # Verify DB, config.yml, and .env were automatically restored
    c = sqlite3.connect(str(files["db"]))
    rows = [r[0] for r in c.execute("SELECT val FROM items;").fetchall()]
    c.close()
    assert rows == ["pre-update-good"]
    assert files["cfg"].read_text(encoding="utf-8") == "mode: good\n"
    assert files["env"].read_text(encoding="utf-8") == "SECRET_KEY=good\n"
    assert ["git", "reset", "--hard", "1111111000000000"] in run_cmds


def test_cmd_update_skips_git_reset_when_tree_was_dirty(tmp_path: Path, monkeypatch, capsys):
    files = _setup_fake_install(tmp_path)
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)

    conn = sqlite3.connect(str(files["db"]))
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('a95e5b291054');")
    conn.commit()
    conn.close()

    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False
    args.no_backup = False
    args.keep_backups = 5

    run_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        run_cmds.append(cmd)
        if "alembic" in cmd:
            raise subprocess.CalledProcessError(1, cmd)
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run), \
         patch("subprocess.check_output", side_effect=[
             "1111111\n",
             "2222222\n",
             "1111111000000000\n",
             " M app/custom.py\n",  # dirty tree!
             "2222222000000000\n",
             " M app/custom.py\n",
         ]), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False):
        rc = sc.cmd_update(args)

    assert rc == 1
    assert not any(c[:3] == ["git", "reset", "--hard"] for c in run_cmds)
    captured = capsys.readouterr()
    assert "skipping automatic 'git reset --hard" in captured.err


def test_cmd_restore_blocks_while_running_and_succeeds_when_stopped(tmp_path: Path, monkeypatch):
    files = _setup_fake_install(tmp_path, db_text="v1", cfg_text="v: 1\n", env_text="SECRET_KEY=1\n")
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)

    snap = db_backup.create_backup(reason="manual", base_dir=tmp_path)
    assert snap is not None

    # Mutate live files
    c = sqlite3.connect(str(files["db"]))
    c.execute("UPDATE items SET val = 'v2';")
    c.commit()
    c.close()
    files["cfg"].write_text("v: 2\n", encoding="utf-8")

    args = MagicMock()
    args.port = 8000
    args.snapshot = snap["snapshot_id"]
    args.latest = False
    args.db_only = False
    args.config_only = False
    args.yes = True

    with patch.object(sc, "_get_stored_pid", return_value=(4321, 8000)), \
         patch.object(sc, "_is_pid_running", return_value=True):
        assert sc.cmd_restore(args) == 1

    with patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False):
        assert sc.cmd_restore(args) == 0

    c = sqlite3.connect(str(files["db"]))
    assert [r[0] for r in c.execute("SELECT val FROM items;").fetchall()] == ["v1"]
    c.close()
    assert files["cfg"].read_text(encoding="utf-8") == "v: 1\n"


def test_cmd_update_stamps_and_upgrades_unstamped_legacy_scanscribe_db(tmp_path: Path, monkeypatch):
    files = _setup_fake_install(tmp_path)
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)

    # Replace synthetic DB with an unstamped v2.1.x ScanScribe schema (no alembic_version)
    c = sqlite3.connect(str(files["db"]))
    c.execute("CREATE TABLE log_entries (id INTEGER PRIMARY KEY, filename TEXT, timestamp TEXT, transcript TEXT);")
    c.execute("CREATE TABLE chat_threads (id INTEGER PRIMARY KEY);")
    c.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, thought TEXT, tool_calls TEXT);")
    c.commit()
    c.close()

    args = MagicMock()
    args.branch = "main"
    args.port = 8000
    args.force = False
    args.yes = True
    args.restart = False
    args.no_backup = False
    args.keep_backups = 5

    run_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        run_cmds.append(cmd)
        return MagicMock(returncode=0)

    with patch("subprocess.run", side_effect=fake_run), \
         patch("subprocess.check_output", side_effect=[
             "1111111\n",
             "2222222\n",
             "1111111000000000\n",
             "",
         ]), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(sc, "_find_pid_listening_on_port", return_value=None), \
         patch.object(sc, "_check_health", return_value=False), \
         patch.object(sc, "_is_pid_running", return_value=False):
        rc = sc.cmd_update(args)

    assert rc == 0
    stamp_cmds = [c for c in run_cmds if "stamp" in c]
    upgrade_cmds = [c for c in run_cmds if "upgrade" in c]
    assert stamp_cmds == [[str(Path(stamp_cmds[0][0])), "-m", "alembic", "stamp", "b7d41c9e2a15"]]
    assert upgrade_cmds == [[str(Path(upgrade_cmds[0][0])), "-m", "alembic", "upgrade", "head"]]
    assert run_cmds.index(stamp_cmds[0]) < run_cmds.index(upgrade_cmds[0])


def test_cmd_start_aborts_if_pending_startup_migration_fails(tmp_path: Path, monkeypatch):
    _setup_fake_install(tmp_path)
    monkeypatch.setattr(sc, "BASE_DIR", tmp_path)
    monkeypatch.setattr(sc, "LOG_DIR", tmp_path / "logs")

    args = MagicMock()
    args.port = 8000
    args.host = "127.0.0.1"
    args.silent = True
    args.foreground = False
    args.no_update_check = True

    with patch.object(sc, "systemd_manages_service", return_value=False), \
         patch.object(sc, "_get_stored_pid", return_value=(None, 8000)), \
         patch.object(db_backup, "get_db_migration_state", return_value={
             "state": "unstamped_legacy",
             "current_revisions": [],
             "head_revisions": ["d4f9a2b81c03"],
             "inferred_revision": "b7d41c9e2a15",
             "table_count": 5,
         }), \
         patch.object(db_backup, "run_safe_migration", return_value=1) as mock_mig, \
         patch("subprocess.Popen") as mock_popen:
        rc = sc.cmd_start(args)

    assert rc == 1
    mock_mig.assert_called_once()
    mock_popen.assert_not_called()
