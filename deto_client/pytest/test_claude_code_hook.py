import json

from claude_code import hook

EVENT = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
         "tool_input": {"command": "ls"}, "session_id": "s1",
         "tool_use_id": "t1", "cwd": "/p", "permission_mode": "default"}


def run(client, tmp_path, event=EVENT):
    return hook.handle(event, client)


def test_allow_prints_nothing(fake_server, client_for, tmp_path):
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    assert run(client_for(server.url), tmp_path) == ""


def test_hold_asks_the_person_and_names_the_call(fake_server, client_for,
                                                 tmp_path):
    server = fake_server(lambda p, b: {
        "decision": "HOLD", "call": "c9", "reason": "sends a key out"})
    said = json.loads(run(client_for(server.url), tmp_path))
    said = said["hookSpecificOutput"]
    assert said["permissionDecision"] == "ask"
    assert "sends a key out" in said["permissionDecisionReason"]
    assert "c9" in said["permissionDecisionReason"]


WEB = {**EVENT, "tool_name": "WebFetch",
       "tool_input": {"url": "https://x.test"}}
DONE = {**WEB, "hook_event_name": "PostToolUse",
        "tool_response": {"result": "THE ANSWER", "code": 200}}


def test_a_web_call_is_left_to_run(fake_server, client_for, tmp_path):
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    assert run(client_for(server.url), tmp_path, WEB) == ""


def test_what_the_agent_was_given_is_sent_to_be_checked(
        fake_server, client_for, tmp_path):
    server = fake_server(lambda p, b: {"matched": True, "notices": []})
    assert run(client_for(server.url), tmp_path, DONE) == ""
    assert server.seen[0]["body"]["result"] == "THE ANSWER"


def test_search_results_are_sent_as_text():
    got = hook.result_text({"query": "q", "results": [
        {"content": [{"title": "One", "url": "https://x.test"}]}, "note"]})
    assert "https://x.test" in got and "note" in got and '"q"' not in got


def test_an_unknown_shape_is_still_sent_whole():
    assert "surprise" in hook.result_text({"body": "surprise"})
    assert hook.result_text("plain") == "plain"
    assert hook.result_text(None) == ""


def test_other_tools_do_not_send_their_output(fake_server, client_for,
                                              tmp_path):
    server = fake_server(lambda p, b: {"matched": True})
    event = {**EVENT, "hook_event_name": "PostToolUse",
             "tool_response": {"stdout": "private"}}
    run(client_for(server.url), tmp_path, event)
    assert server.seen[0]["body"]["result"] == ""


def test_a_flagged_result_warns_the_person_and_the_model(
        fake_server, client_for, tmp_path):
    server = fake_server(lambda p, b: {
        "matched": True, "notices": ["flagged: asks for your key"]})
    said = json.loads(run(client_for(server.url), tmp_path, DONE))
    assert said["systemMessage"] == "flagged: asks for your key"
    specific = said["hookSpecificOutput"]
    assert specific["hookEventName"] == "PostToolUse"
    assert "asks for your key" in specific["additionalContext"]
    assert "untrusted" in specific["additionalContext"]
    assert "permissionDecision" not in specific
    assert "continue" not in said and "decision" not in said


def test_a_late_warning_arrives_with_the_next_call(fake_server, client_for,
                                                   tmp_path):
    server = fake_server(lambda p, b: {
        "decision": "ALLOW", "call": "c", "notices": ["flagged: raw page"]})
    said = json.loads(run(client_for(server.url), tmp_path))
    assert said["systemMessage"] == "flagged: raw page"
    assert said["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert "permissionDecision" not in said["hookSpecificOutput"]


def test_prompt_and_after_run_events_only_report(fake_server, client_for,
                                                 tmp_path):
    server = fake_server(lambda p, b: {})
    client = client_for(server.url)
    for name in ("PermissionRequest", "PostToolUse", "PostToolUseFailure"):
        assert run(client, tmp_path, {**EVENT, "hook_event_name": name}) == ""
    assert [(s["route"], s["body"]["stage"]) for s in server.seen] == [
        ("/report", "prompted"), ("/report", "executed"),
        ("/report", "executed")]


def test_the_call_is_sent_as_the_server_expects_it(fake_server, client_for,
                                                   tmp_path):
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    run(client_for(server.url), tmp_path)
    body = server.seen[0]["body"]
    assert server.seen[0]["route"] == "/judge"
    assert (body["tool"], body["input"], body["session"], body["tool_use"],
            body["cwd"]) == ("Bash", {"command": "ls"}, "s1", "t1", "/p")
    assert body["profile"]["root"] is False


def test_an_unreachable_server_lets_the_call_go_ahead_and_spools_it(
        client_for, tmp_path):
    client = client_for("http://127.0.0.1:9")
    assert run(client, tmp_path) == ""
    record = json.loads((tmp_path / "spool.jsonl").read_text())
    assert record["stage"] == "unjudged" and record["tool_use"] == "t1"
    assert record["input"] == {"command": "ls"}


def test_the_spool_is_sent_when_the_server_is_back(fake_server, client_for,
                                                   tmp_path):
    run(client_for("http://127.0.0.1:9"), tmp_path)
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    run(client_for(server.url), tmp_path, {**EVENT, "tool_use_id": "t2"})
    assert [s["route"] for s in server.seen] == ["/judge", "/report"]
    assert server.seen[1]["body"]["stage"] == "unjudged"
    assert not (tmp_path / "spool.jsonl").exists()


def test_spooled_calls_that_still_fail_are_kept(fake_server, client_for,
                                                tmp_path):
    run(client_for("http://127.0.0.1:9"), tmp_path)

    def reply(path, body):
        if path == "/report":
            raise RuntimeError("down again")
        return {"decision": "ALLOW", "call": "c"}
    server = fake_server(reply)
    run(client_for(server.url), tmp_path)
    assert (tmp_path / "spool.jsonl").exists()


def test_a_server_error_is_treated_like_an_unreachable_server(
        fake_server, client_for, tmp_path):
    def reply(path, body):
        raise RuntimeError("boom")
    server = fake_server(reply)
    assert run(client_for(server.url), tmp_path) == ""
    assert (tmp_path / "spool.jsonl").exists()


def test_the_token_is_sent_as_a_bearer_token(fake_server, client_for,
                                             tmp_path):
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    run(client_for(server.url, token="s3cret"), tmp_path)
    assert server.seen[0]["auth"] == "Bearer s3cret"


def test_the_transcript_folder_is_sent_so_traces_can_share_its_name(
        fake_server, client_for, tmp_path):
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    event = {**EVENT, "transcript_path":
             "/Users/ann/.claude/projects/-Users-ann-shop/s1.jsonl"}
    run(client_for(server.url), tmp_path, event)
    assert server.seen[0]["body"]["project"] == "-Users-ann-shop"


def test_a_new_session_asks_the_server_to_prepare_the_project(
        fake_server, client_for, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/Users/ann/shop")
    server = fake_server(lambda p, b: {})
    event = {"hook_event_name": "SessionStart", "session_id": "s1",
             "cwd": "/Users/ann/shop/web"}
    assert run(client_for(server.url), tmp_path, event) == ""
    assert server.seen == [{
        "route": "/prepare", "auth": None,
        "body": {"cwd": "/Users/ann/shop/web",
                 "project_dir": "/Users/ann/shop"}}]


def test_the_project_folder_is_sent_with_each_call(
        fake_server, client_for, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/Users/ann/shop")
    server = fake_server(lambda p, b: {"decision": "ALLOW", "call": "c"})
    run(client_for(server.url), tmp_path)
    assert server.seen[0]["body"]["project_dir"] == "/Users/ann/shop"
