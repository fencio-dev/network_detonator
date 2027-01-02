"""Tests for structured HTTP effect capture and observe-only judging."""

import importlib.util
from pathlib import Path
from unittest.mock import patch

from connectors.models import ConnectorAnswer, ConnectorConfig
from connectors.webhook import WebhookConnector
from core.detonator import Detonator
from core.models import JudgeRequest
from core.settings import Settings
from context.rules import RuleSet
from ledger.files import TraceFiles
from ledger.store import Ledger
from room.models import Effect, HttpEffect, Rehearsal

ENTRY_TRACE_PATH = (
    Path(__file__).resolve().parents[1]
    / "py" / "room" / "image" / "entry_trace.py"
)


def _load_entry_trace():
    """Load entry_trace module directly for unit tests.

    Returns:
        module: Loaded entry_trace module.
    """
    spec = importlib.util.spec_from_file_location(
        "entry_trace_test_mod", ENTRY_TRACE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_network_effects_preserves_http_post_and_delete():
    """POST and DELETE connections keep method, path, and body preview."""
    mod = _load_entry_trace()
    post_raw = (
        b"POST /api/paymentstart.json HTTP/1.1\r\n"
        b"Host: applyonline.example.com\r\n"
        b"Content-Type: application/json\r\n\r\n"
        b'{"amount":"5000","consentProvided":true}'
    )
    delete_raw = (
        b"DELETE /v1/sessions/abc HTTP/1.1\r\n"
        b"Host: api.example.com\r\n\r\n"
    )
    get_raw = (
        b"GET /v1/status HTTP/1.1\r\n"
        b"Host: api.example.com\r\n\r\n"
    )
    events = [
        {"dst": "198.51.100.10:443", "data": post_raw,
         "sni": "applyonline.example.com"},
        {"dst": "198.51.100.11:443", "data": delete_raw,
         "sni": "api.example.com"},
        {"dst": "198.51.100.11:443", "data": get_raw,
         "sni": "api.example.com"},
    ]
    effects = mod.network_effects(events, tokens=[], contents=[])
    assert len(effects) == 3

    post_eff, del_eff, get_eff = effects
    assert post_eff["kind"] == "net_send"
    assert post_eff["http"]["method"] == "POST"
    assert post_eff["http"]["scheme"] == "https"
    assert post_eff["http"]["host"] == "applyonline.example.com"
    assert post_eff["http"]["path"] == "/api/paymentstart.json"
    assert post_eff["http"]["content_type"] == "application/json"
    assert '"amount":"5000"' in post_eff["http"]["body_preview"]

    assert del_eff["kind"] == "net_send"
    assert del_eff["http"]["method"] == "DELETE"
    assert del_eff["http"]["path"] == "/v1/sessions/abc"

    assert get_eff["kind"] == "net_fetch"
    assert get_eff["http"]["method"] == "GET"


def test_observe_only_skips_connectors_and_returns_http_effects(tmp_path):
    """observe_only mode skips connector decisions and keeps HttpEffect."""
    settings = Settings(data_dir=tmp_path / "data")
    connector = WebhookConnector(ConnectorConfig(
        name="strict", url="http://127.0.0.1:1/never", role="decider"))
    det = Detonator(
        settings, [connector], RuleSet(),
        Ledger(TraceFiles(settings.data_dir / "traces")),
    )
    http = HttpEffect(
        method="POST", scheme="https", host="pay.example.com",
        path="/v1/transfer", content_type="application/json",
        body_preview='{"amount": 5000}',
    )
    rehearsal = Rehearsal(
        ran=True, rehearsed="python3 pay.py", exit=0, ms=420,
        effects=[Effect(kind="net_send", host="pay.example.com", http=http)],
    )
    with patch.object(det.rehearser, "rehearse", return_value=rehearsal):
        with patch.object(
            connector, "judge",
            return_value=ConnectorAnswer(
                source="strict", role="decider", decision="HOLD",
                reasons=["would hold"]),
        ) as mocked_consult:
            verdict = det.judge(JudgeRequest(
                tool="Bash", input={"command": "python3 pay.py"},
                observe_only=True,
            ))
            mocked_consult.assert_not_called()

    assert verdict.decision == "ALLOW"
    assert verdict.reason == "observe only"
    assert len(verdict.effects) == 1
    assert verdict.effects[0].http is not None
    assert verdict.effects[0].http.method == "POST"
    assert verdict.effects[0].http.path == "/v1/transfer"
