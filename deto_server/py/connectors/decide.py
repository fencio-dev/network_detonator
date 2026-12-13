"""Turn the connectors' answers into one verdict.

The detonator has no opinion of its own. Only a connector configured as a
decider can cause a HOLD; observers are recorded and ignored. With no
decider connected, every call is allowed (and recorded).
"""

from connectors.models import ConnectorAnswer, Decision


def decide(answers: list[ConnectorAnswer]) -> tuple[Decision, str]:
    """Combine the answers of the deciders.

    Args:
        answers (list[ConnectorAnswer]): What each consulted connector said.

    Returns:
        tuple[Decision, str]: HOLD with the holding sources' reasons if any
            decider said HOLD, otherwise ALLOW with the reason it is let
            through.
    """
    holds = [a for a in answers if a.role == "decider" and a.decision == "HOLD"]
    if holds:
        return "HOLD", " | ".join(
            f"{a.source}: " + ("; ".join(a.reasons) or "HOLD") for a in holds)
    down = [a for a in answers if a.role == "decider" and a.error]
    if down:
        return "ALLOW", "decision service unavailable, recorded: " + "; ".join(
            r for a in down for r in a.reasons)
    if any(a.role == "decider" for a in answers):
        return "ALLOW", "no decision service objected"
    return "ALLOW", "no decision service connected; recorded only"
