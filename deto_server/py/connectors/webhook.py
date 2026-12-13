"""A connector that posts the evidence to a web address."""

import time

import httpx

from connectors.models import (ConnectorAnswer, ConnectorConfig,
                                         Evidence)


class WebhookConnector:
    """Posts Evidence as JSON and reads a ConnectorAnswer back.

    Attributes:
        config: How this connector is set up.
    """

    def __init__(self, config: ConnectorConfig) -> None:
        """Keep the setup.

        Args:
            config (ConnectorConfig): How this connector is set up.
        """
        self.config = config

    def judge(self, evidence: Evidence) -> ConnectorAnswer:
        """Send the evidence to the source's address.

        Args:
            evidence (Evidence): What the detonator found about one call.

        Returns:
            ConnectorAnswer: The source's answer. Never raises: a source
                that fails gives an answer with error set, whose decision
                follows this connector's on_error setting.
        """
        cfg = self.config
        headers = {"Content-Type": "application/json"}
        if cfg.token:
            headers["Authorization"] = "Bearer " + cfg.token
        start = time.time()
        try:
            reply = httpx.post(cfg.url, content=evidence.model_dump_json(),
                               headers=headers, timeout=cfg.timeout_s,
                               trust_env=False)
            reply.raise_for_status()
            answer = ConnectorAnswer.model_validate(reply.json())
        except (httpx.HTTPError, ValueError) as error:
            return ConnectorAnswer(
                source=cfg.name, role=cfg.role, error=True,
                decision="HOLD" if cfg.on_error == "hold" else "ALLOW",
                reasons=[f"{cfg.name} unavailable: {error}"[:200]],
                ms=int((time.time() - start) * 1000))
        answer.source, answer.role = cfg.name, cfg.role
        answer.ms = int((time.time() - start) * 1000)
        return answer
