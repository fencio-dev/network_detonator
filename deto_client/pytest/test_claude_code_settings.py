import json
from pathlib import Path

import pytest

from claude_code import settings as s

HOOK = Path("/opt/detonator/deto_client/py/claude_code/hook.py")
COMMAND = s.hook_command("/opt/venv/bin/python", HOOK)


def test_the_hook_is_added_to_every_event_once():
    once = s.add_hooks({}, COMMAND)
    assert list(once["hooks"]) == s.EVENTS
    assert s.add_hooks(once, COMMAND) == once


def test_other_settings_and_other_hooks_are_left_alone():
    theirs = {"type": "command", "command": "echo mine"}
    before = {"model": "sonnet", "permissions": {"allow": ["Bash(ls)"]},
              "hooks": {"PreToolUse": [{"matcher": "Bash",
                                        "hooks": [theirs]}],
                        "Stop": [{"matcher": "*", "hooks": [theirs]}]}}
    after = s.add_hooks(before, COMMAND)
    assert after["model"] == "sonnet"
    assert after["permissions"] == before["permissions"]
    assert after["hooks"]["Stop"] == before["hooks"]["Stop"]
    assert after["hooks"]["PreToolUse"][0] == before["hooks"]["PreToolUse"][0]
    assert len(after["hooks"]["PreToolUse"]) == 2
    assert s.remove_hooks(after) == before


def test_removing_from_settings_with_no_hook_changes_nothing():
    assert s.remove_hooks({"model": "sonnet"}) == {"model": "sonnet"}


def test_a_moved_install_replaces_the_old_entry_not_duplicates_it():
    first = s.add_hooks({}, COMMAND)
    moved = s.add_hooks(first, s.hook_command("/new/python", HOOK))
    assert len(moved["hooks"]["PreToolUse"]) == 1
    assert "/new/python" in moved["hooks"]["PreToolUse"][0]["hooks"][0][
        "command"]


def test_only_our_commands_are_recognised_as_ours():
    assert s.is_ours(COMMAND)
    assert not s.is_ours('"/usr/bin/python3" "/x/other_tool/hook.py"')
    assert not s.is_ours("echo claude_code/hook.py now")
    assert not s.is_ours(None)


def test_install_writes_the_file_backs_up_the_old_one_and_is_idempotent(
        tmp_path):
    file = tmp_path / ".claude" / "settings.json"
    first = s.install(file, COMMAND)
    assert (first.changed, first.backup) == (True, "")
    assert s.installed_events(file) == s.EVENTS
    assert s.install(file, COMMAND).changed is False
    moved = s.install(file, s.hook_command("/else/python", HOOK))
    assert moved.changed and Path(moved.backup).exists()


def test_uninstall_removes_only_the_detonator_and_keeps_a_backup(tmp_path):
    file = tmp_path / "settings.json"
    file.write_text(json.dumps({"model": "sonnet"}))
    s.install(file, COMMAND)
    done = s.uninstall(file)
    assert done.changed and Path(done.backup).exists()
    assert json.loads(file.read_text()) == {"model": "sonnet"}
    assert s.uninstall(file).changed is False
    assert s.uninstall(tmp_path / "none.json").changed is False


def test_a_settings_file_that_is_not_json_is_never_overwritten(tmp_path):
    file = tmp_path / "settings.json"
    file.write_text("{ not json")
    with pytest.raises(s.SettingsError, match="not valid JSON"):
        s.install(file, COMMAND)
    assert file.read_text() == "{ not json"


def test_user_and_project_scopes_point_at_the_right_files():
    assert s.settings_path("user", Path("/proj"), Path("/home/ann")) == Path(
        "/home/ann/.claude/settings.json")
    assert s.settings_path("project", Path("/proj"), Path("/home/ann")) == (
        Path("/proj/.claude/settings.json"))


def test_a_managed_policy_that_allows_only_managed_hooks_is_detected(
        tmp_path):
    file = tmp_path / "managed.json"
    assert s.hooks_only_managed(file) is False
    file.write_text(json.dumps({"allowManagedHooksOnly": True}))
    assert s.hooks_only_managed(file) is True
    file.write_text(json.dumps({"env": {}}))
    assert s.hooks_only_managed(file) is False
