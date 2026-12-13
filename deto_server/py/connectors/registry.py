"""Load the connectors the detonator is configured to use.

Connectors are optional. The setup is a JSON list, in DETONATOR_CONNECTORS
or in the file named by DETONATOR_CONNECTORS_FILE:

    [{"name": "reviewer", "url": "http://127.0.0.1:8810/evidence",
      "role": "decider", "on_error": "allow"}]
"""

import json
from pathlib import Path

from connectors.models import ConnectorConfig
from connectors.webhook import WebhookConnector
from core.settings import Settings

KINDS = {"webhook": WebhookConnector}


def load_connectors(settings: Settings) -> list[WebhookConnector]:
    """Build the configured connectors.

    Args:
        settings (Settings): Where the connector setup is.

    Returns:
        list[WebhookConnector]: The enabled connectors, possibly none.
    """
    raw = (Path(settings.connectors_file).read_text()
           if settings.connectors_file else settings.connectors)
    if not raw.strip():
        return []
    configs = [ConnectorConfig(**item) for item in json.loads(raw)]
    return [KINDS[c.kind](c) for c in configs if c.enabled]
