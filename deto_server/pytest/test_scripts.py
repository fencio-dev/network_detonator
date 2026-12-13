"""The scripts behind `make setup`: run.sh, autostart.sh and the Makefile."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "deto_server" / "run.sh"
AUTO = ROOT / "deto_server" / "autostart.sh"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def up(port: int) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(f"http://127.0.0.1:{port}/health", timeout=1)
        return True
    except OSError:
        return False


def wait_for(port: int, want: bool, seconds: float = 20) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if up(port) == want:
            return True
        time.sleep(0.3)
    return False


def clean_env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    env.update({"HOME": str(tmp_path), "PY": sys.executable,
                "DETONATOR_DATA_DIR": str(tmp_path / "data")})
    env.update({k: str(v) for k, v in extra.items()})
    return env


def test_run_script_starts_the_server_and_stops_it(tmp_path):
    port = free_port()
    proc = subprocess.Popen(["bash", str(RUN)],
                            env=clean_env(tmp_path, PORT=port),
                            start_new_session=True)
    try:
        assert wait_for(port, True)
        body = json.dumps({"tool": "Read",
                           "input": {"file_path": "/etc/hosts"}}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/judge", body,
            {"Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        assert json.load(opener.open(req, timeout=30))["decision"] == "ALLOW"
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=20)
    assert wait_for(port, False)


def test_the_login_service_text_points_at_run_script(tmp_path):
    done = subprocess.run(
        ["bash", str(AUTO), "print"], capture_output=True, text=True,
        env=clean_env(tmp_path, PORT=8899))
    assert done.returncode == 0, done.stderr
    assert str(RUN) in done.stdout
    assert "8899" in done.stdout
    assert "docker" in done.stdout.lower() or "/usr/local/bin" in done.stdout


def test_the_login_service_refuses_when_python_is_missing(tmp_path):
    env = clean_env(tmp_path, PY=tmp_path / "no-python",
                    LAUNCH_AGENTS_DIR=tmp_path / "agents",
                    UNIT_DIR=tmp_path / "units")
    done = subprocess.run(["bash", str(AUTO), "install"], env=env,
                          capture_output=True, text=True)
    assert done.returncode != 0
    assert "run make setup first" in done.stderr
    assert not (tmp_path / "agents").exists()
    assert not (tmp_path / "units").exists()


@pytest.mark.skipif(shutil.which("make") is None, reason="make is missing")
def test_a_dry_run_of_make_setup_changes_nothing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = clean_env(tmp_path, HOME=home)
    done = subprocess.run(["make", "-n", "setup"], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert list(home.rglob("*")) == []
