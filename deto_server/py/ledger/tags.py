"""Who is a call attributed to? One function answers, from recorded facts.

    A  the agent. It asked for the call and it was let through, or it was
       held and never approved.
    U  the user. The call was held, a person was shown a permission prompt,
       and the call then ran. A held call only runs if it was approved.

The agent does not tell the detonator that a person said yes. What it can
see is that a prompt was shown and that the call ran afterwards. Without
the prompt, a held call that ran was let through by something else (auto
mode, a settings rule), so it stays A and is marked unconfirmed.

The tag is never stored; it is derived from the entry each time, so there
is one rule and it cannot drift from the facts.

    judged ALLOW                                  A  allowed
    judged HOLD, prompted, ran                    U  approved
    judged HOLD, prompted, did not run            A  held
    judged HOLD, not prompted, ran                A  unconfirmed
    judged HOLD, not prompted, did not run        A  held
    not judged (detonator unreachable)            A  not_judged
"""

from ledger.models import Entry, Tag

PROMPTING_MODES = {"", "default", "acceptEdits", "plan"}


def tag_for(entry: Entry) -> Tag:
    """Work out who a call is attributed to.

    Args:
        entry (Entry): The recorded facts about the call.

    Returns:
        Tag: The identity and the status that explains it.
    """
    if entry.decision is None:
        return Tag(identity="A", status="not_judged")
    if entry.decision == "ALLOW":
        return Tag(identity="A", status="allowed")
    if not entry.executed:
        return Tag(identity="A", status="held")
    if entry.prompted and entry.mode in PROMPTING_MODES:
        return Tag(identity="U", status="approved")
    return Tag(identity="A", status="unconfirmed")
