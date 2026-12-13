import httpx

from connectors.decide import decide
from connectors.models import (ConnectorAnswer, ConnectorConfig,
                                         Evidence)
from connectors.webhook import WebhookConnector


def answer(decision="ALLOW", role="decider", error=False, reasons=None):
    return ConnectorAnswer(source="s", role=role, decision=decision,
                           error=error, reasons=reasons or [])


def test_no_connector_means_allow_and_recorded_only():
    decision, reason = decide([])
    assert decision == "ALLOW" and "recorded only" in reason


def test_a_decider_hold_holds():
    decision, reason = decide([answer("HOLD", reasons=["sends a key out"])])
    assert decision == "HOLD" and "sends a key out" in reason


def test_an_observer_never_holds():
    assert decide([answer("HOLD", role="observer")])[0] == "ALLOW"


def test_deny_from_a_source_is_read_as_hold():
    assert ConnectorAnswer(source="s", decision="DENY").decision == "HOLD"


def test_an_unavailable_decider_is_allowed_and_said_so():
    decision, reason = decide([answer(error=True, reasons=["s is down"])])
    assert decision == "ALLOW" and "unavailable" in reason


def evidence():
    return Evidence(call="c", tool="Bash", kind="shell", verb="execute",
                    target="ls")


def test_webhook_failure_follows_on_error(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(httpx, "post", boom)
    for on_error, expected in (("allow", "ALLOW"), ("hold", "HOLD")):
        cfg = ConnectorConfig(name="x", url="http://x", role="decider",
                              on_error=on_error)
        got = WebhookConnector(cfg).judge(evidence())
        assert (got.decision, got.error, got.role) == (expected, True,
                                                       "decider")


def test_webhook_reads_the_answer_and_stamps_name_and_role(monkeypatch):
    def fake(url, content, headers, timeout, trust_env):
        return httpx.Response(200, json={"source": "ignored",
                                         "decision": "HOLD",
                                         "reasons": ["r"]},
                              request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", fake)
    cfg = ConnectorConfig(name="rev", url="http://x", role="decider")
    got = WebhookConnector(cfg).judge(evidence())
    assert (got.source, got.role, got.decision) == ("rev", "decider", "HOLD")
