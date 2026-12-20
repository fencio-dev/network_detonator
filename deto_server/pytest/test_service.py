import json

import pytest
from fastapi.testclient import TestClient

from fakes import FakeDecisionService, read_traces
from service.app import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DETONATOR_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DETONATOR_TOKEN", raising=False)
    monkeypatch.delenv("DETONATOR_CONNECTORS", raising=False)
    with TestClient(app) as c:
        yield c


def test_judging_and_reporting_are_written_to_the_session_file(client,
                                                              tmp_path):
    body = {"tool": "Read", "input": {"file_path": "/etc/hosts"},
            "cwd": "/home/ann/my_shop", "session": "sess-1",
            "tool_use": "t1"}
    verdict = client.post("/judge", json=body).json()
    assert verdict["decision"] == "ALLOW" and verdict["call"]
    assert verdict["context"] and verdict["effects"] == []
    ack = client.post("/report", json={
        "stage": "executed", "tool": "Read", "tool_use": "t1",
        "input": body["input"], "session": "sess-1"}).json()
    assert ack == {"matched": True, "notices": []}
    file = tmp_path / "traces" / "-home-ann-my-shop" / "sess-1.jsonl"
    call, ran = [json.loads(x) for x in file.read_text().splitlines()]
    assert (call["type"], ran["type"]) == ("call", "executed")
    assert call["call"] == ran["call"] == verdict["call"]
    assert call["tool_use_id"] == ran["tool_use_id"] == "t1"
    assert call["decision"] == "ALLOW"
    assert call["action"]["target"] == "/etc/hosts"
    assert call["tag"] == {"identity": "A", "status": "allowed"}
    assert set(call["timings"]) == {"total_ms", "context_ms",
                                    "connectors_ms"}


def test_there_is_no_ui_or_ledger_route(client):
    for path in ("/", "/ledger", "/events", "/events/all"):
        assert client.get(path).status_code == 404
    assert client.get("/health").status_code == 200


def test_a_token_is_required_when_one_is_set(tmp_path, monkeypatch):
    monkeypatch.setenv("DETONATOR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DETONATOR_TOKEN", "s3cret")
    with TestClient(app) as c:
        body = {"tool": "Read", "input": {"file_path": "/x"}}
        assert c.post("/judge", json=body).status_code == 401
        ok = c.post("/judge", json=body,
                    headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200
        assert c.post("/report", json={
            "stage": "executed", "tool": "Read",
            "input": {}}).status_code == 401


def connect(monkeypatch, tmp_path, config):
    monkeypatch.setenv("DETONATOR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DETONATOR_CONNECTORS", json.dumps(config))
    return TestClient(app)


READ = {"tool": "Read", "input": {"file_path": "/etc/hosts"}}


def test_a_decision_service_over_http_can_hold_a_call(tmp_path, monkeypatch):
    service = FakeDecisionService({"decision": "HOLD",
                                   "reasons": ["it sends a key out"]})
    config = [{"name": "reviewer", "url": service.url, "role": "decider"}]
    with connect(monkeypatch, tmp_path, config) as c:
        verdict = c.post("/judge", json=READ).json()
    service.close()
    [line] = read_traces(tmp_path)
    assert verdict["decision"] == "HOLD"
    assert "reviewer: it sends a key out" in verdict["reason"]
    assert line["tag"]["status"] == "held"
    assert line["connectors"][0]["source"] == "reviewer"
    assert service.seen[0]["format"] == "detonator.evidence/v1"
    assert (service.seen[0]["tool"], service.seen[0]["kind"]) == (
        "Read", "file")


def test_a_deny_from_a_decision_service_is_a_hold(tmp_path, monkeypatch):
    service = FakeDecisionService({"decision": "DENY", "reasons": ["no"]})
    config = [{"name": "reviewer", "url": service.url, "role": "decider"}]
    with connect(monkeypatch, tmp_path, config) as c:
        verdict = c.post("/judge", json=READ).json()
    service.close()
    assert verdict["decision"] == "HOLD"


def test_an_observer_is_recorded_but_never_holds(tmp_path, monkeypatch):
    service = FakeDecisionService({"decision": "HOLD", "reasons": ["x"]})
    config = [{"name": "watcher", "url": service.url, "role": "observer"}]
    with connect(monkeypatch, tmp_path, config) as c:
        verdict = c.post("/judge", json=READ).json()
    service.close()
    assert verdict["decision"] == "ALLOW"
    assert verdict["external"][0]["decision"] == "HOLD"


def test_a_decision_service_that_is_down_is_allowed_and_recorded(
        tmp_path, monkeypatch):
    config = [{"name": "reviewer", "url": "http://127.0.0.1:9/evidence",
               "role": "decider", "timeout_s": 2}]
    with connect(monkeypatch, tmp_path, config) as c:
        verdict = c.post("/judge", json=READ).json()
    assert verdict["decision"] == "ALLOW"
    assert "unavailable, recorded" in verdict["reason"]
    assert verdict["external"][0]["error"] is True


def test_prepare_starts_a_copy_and_returns_at_once(client, monkeypatch,
                                                   tmp_path):
    asked = []
    monkeypatch.setattr(client.app.state.detonator.snapshots, "prepare",
                        asked.append)
    project = tmp_path / "shop"
    project.mkdir()
    reply = client.post("/prepare", json={"cwd": str(project)})
    assert reply.status_code == 202
    assert asked == [project.resolve()]


def test_a_web_result_is_checked_and_only_its_size_is_kept(client, tmp_path):
    call = {"tool": "WebFetch", "input": {"url": "https://x.test"},
            "cwd": "/home/ann/shop", "session": "w1", "tool_use": "t9"}
    client.post("/judge", json=call)
    client.post("/report", json={**call, "stage": "executed",
                                 "result": "SECRETIVE TEXT"})
    lines = read_traces(tmp_path)
    assert [x["type"] for x in lines] == ["call", "executed", "result"]
    checked = lines[-1]
    assert (checked["stage"], checked["decision"]) == ("after", "ALLOW")
    assert checked["web"]["content_chars"] == len("SECRETIVE TEXT")
    assert checked["call"] == lines[0]["call"]
    assert "SECRETIVE" not in json.dumps(lines)
