import json
import os
import stat
import time

from actions.models import Action
from core.detonator import action_line
from ledger.files import TraceFiles, project_name, session_name
from ledger.models import Judgement, Report
from ledger.store import Ledger, input_key
from ledger.tags import tag_for
from room.models import Profile


def action(target="rm -rf build"):
    return Action(tool="Bash", kind="shell", verb="execute", target=target)


def judged(ledger, decision, target="rm -rf build", tool_use="t1",
           session="s", cwd="/p/shop"):
    inp = {"command": target}
    ledger.judged("c" + tool_use, "Bash", session, cwd, tool_use, Judgement(
        user="ann", action=action_line(action(target)),
        input_sha256=input_key(inp), profile=Profile(), decision=decision,
        reason="r"))
    return inp


def report(ledger, stage, inp, session="s", tool_use="", mode="default",
           **extra):
    return ledger.report(
        Report(stage=stage, tool="Bash", input=inp, session=session,
               tool_use=tool_use, mode=mode, **extra),
        action_line(action(inp.get("command", ""))))


def tags(ledger):
    return [(tag_for(e).identity, tag_for(e).status)
            for e in ledger.entries()]


def lines(root):
    return [json.loads(x) for f in sorted(root.glob("*/*.jsonl"))
            for x in f.read_text().splitlines()]


def test_an_allowed_call_is_the_agent():
    ledger = Ledger()
    judged(ledger, "ALLOW")
    assert tags(ledger) == [("A", "allowed")]


def test_held_prompted_and_run_is_the_user():
    ledger = Ledger()
    inp = judged(ledger, "HOLD")
    report(ledger, "prompted", inp)
    report(ledger, "executed", inp, tool_use="t1")
    assert tags(ledger) == [("U", "approved")]


def test_held_and_prompted_but_not_run_stays_held():
    ledger = Ledger()
    inp = judged(ledger, "HOLD")
    report(ledger, "prompted", inp)
    assert tags(ledger) == [("A", "held")]


def test_held_and_run_with_no_prompt_is_unconfirmed():
    ledger = Ledger()
    inp = judged(ledger, "HOLD")
    report(ledger, "executed", inp, tool_use="t1")
    assert tags(ledger) == [("A", "unconfirmed")]


def test_a_prompt_does_not_count_in_a_mode_that_never_prompts():
    ledger = Ledger()
    inp = judged(ledger, "HOLD")
    report(ledger, "prompted", inp)
    report(ledger, "executed", inp, tool_use="t1", mode="bypassPermissions")
    assert tags(ledger) == [("A", "unconfirmed")]


def test_a_call_run_while_the_server_was_down_is_not_judged(tmp_path):
    ledger = Ledger(TraceFiles(tmp_path))
    report(ledger, "unjudged", {"command": "ls"}, error="down",
           cwd="/p/shop", at=1_700_000_000.0)
    assert tags(ledger) == [("A", "not_judged")]
    [line] = lines(tmp_path)
    assert line["type"] == "unjudged" and line["action"]["target"] == "ls"
    assert line["error"] == "down" and line["ts"].startswith("2023-11-14")


def test_identical_held_commands_are_matched_oldest_first():
    ledger = Ledger()
    inp = judged(ledger, "HOLD", tool_use="t1")
    judged(ledger, "HOLD", tool_use="t2")
    report(ledger, "prompted", inp)
    report(ledger, "executed", inp, tool_use="t1")
    assert tags(ledger) == [("U", "approved"), ("A", "held")]


def test_commands_differing_only_after_300_characters_are_told_apart():
    ledger = Ledger()
    judged(ledger, "HOLD", "echo " + "a" * 400 + " one", tool_use="t1")
    second = judged(ledger, "HOLD", "echo " + "a" * 400 + " two",
                    tool_use="t2")
    report(ledger, "prompted", second)
    report(ledger, "executed", second, tool_use="t2")
    assert tags(ledger) == [("A", "held"), ("U", "approved")]


def test_an_old_held_call_does_not_take_a_later_identical_prompt(
        monkeypatch):
    ledger = Ledger()
    inp = judged(ledger, "HOLD")
    later = time.time() + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    assert report(ledger, "prompted", inp) is None


def test_a_report_that_matches_nothing_is_still_written(tmp_path):
    ledger = Ledger(TraceFiles(tmp_path))
    assert report(ledger, "executed", {"command": "x"}, tool_use="z",
                  failed=True) is None
    [line] = lines(tmp_path)
    assert (line["type"], line["tag"], line["call"]) == ("executed", None, "")
    assert line["failed"] is True and line["tool_use_id"] == "z"


def test_one_file_per_session_named_like_claude_codes(tmp_path):
    ledger = Ledger(TraceFiles(tmp_path))
    inp = judged(ledger, "ALLOW", session="abc", cwd="/Users/ann/my_shop")
    judged(ledger, "ALLOW", session="def", tool_use="t2", cwd="/tmp/x")
    report(ledger, "executed", inp, session="abc", tool_use="t1")
    judged(ledger, "ALLOW", session="abc", tool_use="t3", cwd="/elsewhere")
    files = sorted(str(f.relative_to(tmp_path))
                   for f in tmp_path.glob("*/*.jsonl"))
    assert files == ["-Users-ann-my-shop/abc.jsonl", "-tmp-x/def.jsonl"]
    assert len((tmp_path / files[0]).read_text().splitlines()) == 3


def test_trace_files_are_private(tmp_path):
    root = tmp_path / "traces"
    judged(Ledger(TraceFiles(root)), "ALLOW")
    [file] = root.glob("*/*.jsonl")
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE(file.parent.stat().st_mode) == 0o700


def test_a_session_id_cannot_escape_the_traces_folder(tmp_path):
    root = tmp_path / "traces"
    judged(Ledger(TraceFiles(root)), "ALLOW", session="../../../evil",
           cwd="../..")
    [file] = root.glob("*/*.jsonl")
    assert file.resolve().is_relative_to(root.resolve())
    assert session_name("") == "_no-session"
    assert project_name("") == "_no-project"
    assert "/" not in session_name("a/b") and "." not in session_name("..")


def test_reports_still_match_after_a_restart(tmp_path):
    first = Ledger(TraceFiles(tmp_path))
    inp = judged(first, "HOLD")
    report(first, "prompted", inp)
    second = Ledger(TraceFiles(tmp_path))
    report(second, "executed", inp, tool_use="t1")
    assert tags(second) == [("U", "approved")]
    assert lines(tmp_path)[-1]["tag"] == {"identity": "U",
                                          "status": "approved"}


def test_old_files_are_deleted_and_zero_keeps_everything(tmp_path):
    files = TraceFiles(tmp_path)
    judged(Ledger(files), "ALLOW", session="old", cwd="/a")
    judged(Ledger(files), "ALLOW", session="new", cwd="/b")
    [old] = tmp_path.glob("*/old.jsonl")
    long_ago = time.time() - 40 * 86400
    os.utime(old, (long_ago, long_ago))
    assert files.purge(0) == 0 and old.exists()
    assert files.purge(30) == 1
    assert not old.exists() and not old.parent.exists()
    assert len(lines(tmp_path)) == 1


def test_long_text_is_cut_and_secret_file_contents_are_never_kept():
    long = action_line(action("echo " + "x" * 5000))
    assert len(long.target) == 2048 and long.truncated
    secret = action_line(Action(
        tool="Write", kind="file", verb="write", target="/p/.env",
        payload="API_KEY=hunter2"))
    assert secret.payload == "" and "hunter2" not in secret.model_dump_json()
    plain = action_line(Action(
        tool="Write", kind="file", verb="write", target="/p/a.txt",
        payload="hello"))
    assert plain.payload == "hello" and not plain.truncated


def test_the_agents_own_folder_name_wins_over_the_current_folder(tmp_path):
    files = TraceFiles(tmp_path)
    got = files.path_for("abc", "/proj/sub/dir", "-Users-ann-proj")
    assert got == tmp_path / "-Users-ann-proj" / "abc.jsonl"
    bad = files.path_for("zzz", "/p", "../../etc")
    assert bad.resolve().is_relative_to(tmp_path.resolve())
