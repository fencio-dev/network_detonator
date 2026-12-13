import json
import os
import stat
import subprocess
import sys
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "py" / "claude_code" / "cli.py"


def run(args, home, cwd, stdin=None, **extra):
    env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    env.update({"HOME": str(home), "DETONATOR_HOME": str(home / ".detonator"),
                "DETONATOR_URL": "http://127.0.0.1:9"})
    env.update(extra)
    return subprocess.run([sys.executable, str(CLI), *args], cwd=cwd,
                          env=env, input=stdin, capture_output=True,
                          text=True)


def test_install_status_and_uninstall_work_as_a_user_would_run_them(tmp_path):
    home, project = tmp_path / "home", tmp_path / "proj"
    home.mkdir(), project.mkdir()
    done = run(["install", "--project"], home, project)
    assert done.returncode == 0, done.stderr
    assert "Installed the hook in" in done.stdout
    file = project / ".claude" / "settings.json"
    hooks = json.loads(file.read_text())["hooks"]
    assert list(hooks) == ["SessionStart", "PreToolUse", "PermissionRequest",
                           "PostToolUse", "PostToolUseFailure"]
    command = hooks["PreToolUse"][0]["hooks"][0]["command"]
    assert command.startswith('"') and command.endswith('claude_code/hook.py"')
    assert "already installed" in run(
        ["install", "--project"], home, project).stdout
    status = run(["status"], home, project).stdout
    assert "project: installed" in status and "user: not installed" in status
    assert "not reachable" in status
    assert "Removed the hook" in run(
        ["uninstall", "--project"], home, project).stdout
    assert "hooks" not in json.loads(file.read_text())


def test_install_can_save_the_server_address_and_token_privately(tmp_path):
    home, project = tmp_path / "home", tmp_path / "proj"
    home.mkdir(), project.mkdir()
    run(["install", "--project", "--url", "http://detonator.example:8800",
         "--token", "s3cret"], home, project)
    saved = home / ".detonator" / "config.json"
    assert json.loads(saved.read_text()) == {
        "url": "http://detonator.example:8800", "token": "s3cret"}
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600


def test_a_broken_settings_file_is_reported_and_left_alone(tmp_path):
    home, project = tmp_path / "home", tmp_path / "proj"
    (project / ".claude").mkdir(parents=True), home.mkdir()
    file = project / ".claude" / "settings.json"
    file.write_text("{ nope")
    done = run(["install", "--project"], home, project)
    assert done.returncode == 1 and "not valid JSON" in done.stderr
    assert file.read_text() == "{ nope"


def test_the_installed_command_really_runs_as_claude_code_would_run_it(
        tmp_path):
    home, project = tmp_path / "home", tmp_path / "proj"
    home.mkdir(), project.mkdir()
    run(["install", "--project"], home, project)
    command = json.loads((project / ".claude" / "settings.json").read_text())[
        "hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    event = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                        "tool_input": {"command": "ls"},
                        "tool_use_id": "t1"})
    env = {**os.environ, "HOME": str(home),
           "DETONATOR_HOME": str(home / ".detonator"),
           "DETONATOR_URL": "http://127.0.0.1:9", "DETONATOR_TIMEOUT_S": "2"}
    done = subprocess.run(command, shell=True, input=event, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""
    assert (home / ".detonator" / "spool.jsonl").exists()
