"""Rules the owner writes: what to tell the decision service about a call.

A rule never blocks anything. It says "when a call looks like this, add this
sentence to the evidence", so the decision service sees what the owner
knows: that a path holds credentials, that a host is production.

A rule has two parts:
    when    the tool or kind, a pattern in the call's target, what a
            rehearsal showed, or the kind of host it reached
    tell    the sentence to add; {target}, {hosts}, {kinds} and {effects}
            are filled in

The rules live in a JSON file chosen with DETONATOR_RULES, so the owner
changes them without touching code. Hosts the owner describes go in
"assets": any host not listed is "unknown".
"""

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from actions.models import Kind

UNKNOWN = "unknown, so it may be outside the workspace"


class Asset(BaseModel):
    """A host the owner has described.

    Fields:
        host: The host name.
        kind: What it is, in words the decision service can use, such as
            "production" or "a test database".
    """

    host: str
    kind: str


class When(BaseModel):
    """When a rule applies. Every part that is given must hold.

    Fields:
        tools: Tool names it applies to; empty means any.
        kinds: Kinds of action it applies to; empty means any.
        pattern: A regular expression found in the call's target.
        effects: Kinds of effect a rehearsal showed (a prefix such as net_
            matches net_send); any one is enough.
        host_kinds: Words found in the description of a host reached.
    """

    tools: list[str] = Field(default_factory=list)
    kinds: list[Kind] = Field(default_factory=list)
    pattern: str = ""
    effects: list[str] = Field(default_factory=list)
    host_kinds: list[str] = Field(default_factory=list)


class Rule(BaseModel):
    """One thing to tell the decision service.

    Fields:
        id: A short stable id.
        name: A plain name.
        when: When the rule applies.
        tell: The sentence to add.
    """

    id: str
    name: str
    when: When = Field(default_factory=When)
    tell: str


class Facts(BaseModel):
    """What is known about a call when the rules are read.

    Fields:
        tool: The tool.
        kind: The kind of action.
        target: The call's target.
        effects: The kinds of effect a rehearsal showed.
        hosts: Each host it reached, with its description.
    """

    tool: str
    kind: Kind
    target: str
    effects: list[str] = Field(default_factory=list)
    hosts: dict[str, str] = Field(default_factory=dict)


class RuleSet(BaseModel):
    """The owner's rules and host descriptions.

    Fields:
        assets: Hosts the owner described.
        rules: The rules, in order.
    """

    assets: list[Asset] = Field(default_factory=list)
    rules: list[Rule] = Field(default_factory=list)

    def kind_of(self, host: str) -> str:
        """Say what kind of host this is.

        Args:
            host (str): The host name.

        Returns:
            str: The owner's description, or the unknown wording.
        """
        name = host.lower()
        for asset in self.assets:
            if asset.host.lower() == name:
                return asset.kind
        return UNKNOWN

    def applies(self, rule: Rule, facts: Facts) -> bool:
        """Say whether a rule applies to what is known.

        Args:
            rule (Rule): The rule.
            facts (Facts): What is known about the call.

        Returns:
            bool: True when every given part of its condition holds.
        """
        when = rule.when
        if when.tools and facts.tool not in when.tools:
            return False
        if when.kinds and facts.kind not in when.kinds:
            return False
        if when.pattern and not re.search(when.pattern, facts.target, re.I):
            return False
        if when.effects and not any(
                kind.startswith(e) for kind in facts.effects
                for e in when.effects):
            return False
        return not when.host_kinds or any(
            w in kind for kind in facts.hosts.values()
            for w in when.host_kinds)

    def lines(self, facts: Facts) -> list[str]:
        """Write the sentences for the decision service.

        Args:
            facts (Facts): What is known about the call.

        Returns:
            list[str]: One sentence per matching rule, without repeats.
        """
        values = {
            "target": facts.target[:200],
            "hosts": ", ".join(facts.hosts) or "(none)",
            "kinds": "; ".join(f"{h} is {k}" for h, k in facts.hosts.items())
            or "(no host)",
            "effects": ", ".join(facts.effects) or "(none)"}
        out: list[str] = []
        for rule in self.rules:
            if not self.applies(rule, facts):
                continue
            try:
                line = rule.tell.format_map(values)
            except (KeyError, IndexError, ValueError):
                line = rule.tell
            if line not in out:
                out.append(line)
        return out


def load_rules(path: str = "") -> RuleSet:
    """Read the owner's rules.

    Args:
        path (str): A rules file; empty means no rules.

    Returns:
        RuleSet: The rules. A missing file gives none, so the detonator
            only rehearses and the decision service sees the plain facts.
    """
    if not path or not Path(path).is_file():
        return RuleSet()
    return RuleSet(**json.loads(Path(path).read_text()))
