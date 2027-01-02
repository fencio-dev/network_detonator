"""The detonator: collect context about a tool call, ask the decision
services, and answer ALLOW or HOLD.

Order of work for one call:
    1. Describe the call the same way whatever tool made it (Action).
    2. Collect context. A shell command is rehearsed in the room. A file
       or remote call is described. A web call is judged on its address or
       search text; what it returns is checked after it ran (see results).
    3. Add the owner's rules and the session history.
    4. Send the evidence to the connectors. Only deciders can cause a HOLD.
    5. Write everything to the session's trace file.

The detonator has no opinion of its own. Anything it cannot find out
becomes a sentence in the evidence, never a hold.
"""

import time
import uuid
from pathlib import Path

from pydantic import BaseModel, Field

from actions.models import Action
from actions.normalise import MAX_PAYLOAD, load_catalog, normalise
from connectors.decide import decide
from connectors.models import (ConnectorAnswer, Evidence, RehearsalResult,
                               SeenEffect)
from connectors.registry import load_connectors
from connectors.webhook import WebhookConnector
from context.describe import describe
from context.history import History
from context.rules import Facts, RuleSet, load_rules
from core import gflags
from core.models import JudgeRequest, ReportAck, Verdict
from core.results import ResultCheck
from core.settings import Settings
from facts.client import FactClient
from ledger.files import TraceFiles
from ledger.models import ActionLine, Judgement, Report, Timings
from ledger.store import Ledger, input_key
from room.models import Rehearsal
from room.rehearse import Rehearser
from snapshot.rules import is_secret
from snapshot.store import Snapshots
from web.gateway import WebGateway

MAX_TEXT = 2048


def action_line(action: Action) -> ActionLine:
    """Write a call for the trace: cut to size, secret files left out.

    Args:
        action (Action): The call, described.

    Returns:
        ActionLine: What the trace keeps. The content written to or sent
            from a secret-looking file is not kept at all.
    """
    secret = action.kind == "file" and is_secret(Path(action.target).name)
    payload = "" if secret else action.payload
    cut = (len(action.target) > MAX_TEXT
           or len(action.payload) >= MAX_PAYLOAD)
    return ActionLine(
        origin=action.origin, kind=action.kind, verb=action.verb,
        target=action.target[:MAX_TEXT], payload=payload, truncated=cut)


class Gathered(BaseModel):
    """What was found out about one call before the decision.

    Fields:
        rehearsal: The room's report; not run for non-shell calls.
        lines: Facts as plain sentences.
    """

    rehearsal: Rehearsal = Field(default_factory=Rehearsal)
    lines: list[str] = Field(default_factory=list)


class Detonator:
    """Judges one tool call at a time.

    Attributes:
        ledger: The record of every call and what happened to it.
        snapshots: The practice copies of projects.
        rehearser: The room, which rehearses shell commands.
    """

    def __init__(self, settings: Settings, connectors: list[WebhookConnector],
                 rules: RuleSet, ledger: Ledger) -> None:
        """Wire the parts together.

        Args:
            settings (Settings): How the detonator is set up.
            connectors (list[WebhookConnector]): External sources to ask.
            rules (RuleSet): The owner's context rules.
            ledger (Ledger): Where calls are recorded.
        """
        self._connectors = connectors
        self._rules = rules
        self._catalog = load_catalog(settings.catalog_file)
        self._history = History()
        self.ledger = ledger
        self.snapshots = Snapshots(settings)
        self.rehearser = Rehearser(
            settings, FactClient(settings.fact_agent_url,
                                 settings.fact_agent_token), self.snapshots)
        self.results = ResultCheck(
            connectors, rules,
            WebGateway(self.rehearser, settings.fetch_allow_hosts), ledger)

    @classmethod
    def from_settings(cls, settings: Settings) -> "Detonator":
        """Build a detonator from its settings.

        Old trace files are deleted here, at start-up.

        Args:
            settings (Settings): How the detonator is set up.

        Returns:
            Detonator: A ready detonator.
        """
        files = TraceFiles(settings.data_dir / "traces")
        files.purge(settings.retention_days)
        return cls(settings, load_connectors(settings),
                   load_rules(settings.rules_file), Ledger(files))

    def judge(self, request: JudgeRequest) -> Verdict:
        """Judge one tool call.

        Args:
            request (JudgeRequest): The call.

        Returns:
            Verdict: ALLOW or HOLD, with the reason and the connectors'
                answers.
        """
        start = time.monotonic()
        call = uuid.uuid4().hex[:12]
        action = normalise(request.tool, request.input, self._catalog)
        found = self.gather(request, action)
        lines = found.lines + self._rules.lines(self.facts(action, found))
        history = self._history.for_session(request.session)
        gathered = time.monotonic()
        evidence = self.evidence(call, request, action, found, lines,
                                 history)
        if request.observe_only:
            answers = []
            asked = time.monotonic()
            decision, reason = "ALLOW", "observe only"
        else:
            answers = self.consult(evidence)
            asked = time.monotonic()
            decision, reason = decide(answers)
        if decision == "ALLOW":
            self._history.remember(request.session, self.line_of(action))
        self.ledger.judged(
            call, action.tool, request.session, request.cwd,
            request.tool_use, Judgement(
                user=request.user, action=action_line(action),
                input_sha256=input_key(request.input),
                profile=request.profile,
                rehearsal=self.traced(found.rehearsal), context=lines,
                history=len(history), connectors=answers, decision=decision,
                reason=reason, timings=Timings(
                    total_ms=int((time.monotonic() - start) * 1000),
                    context_ms=int((gathered - start) * 1000),
                    connectors_ms=int((asked - gathered) * 1000))),
            request.project)
        return Verdict(
            decision=decision, reason=reason, call=call, external=answers,
            context=evidence.context, effects=evidence.rehearsal.effects,
            notices=self.results.notices.take(request.session))

    def report(self, report: Report) -> ReportAck:
        """Record a hook's report, and check a web result that comes with it.

        Args:
            report (Report): What the hook saw.

        Returns:
            ReportAck: Whether it matched a call, and, after a call ran,
                any warnings for the session.
        """
        action = normalise(report.tool, report.input, self._catalog)
        entry = self.ledger.report(report, action_line(action))
        ran = report.stage == "executed"
        if ran and action.kind == "network" and report.result:
            call = entry.call if entry else ""
            history = self._history.for_session(report.session)
            self.results.received(report, action, call, history)
            if gflags.WEB_RAW_CHECK and action.tool == "WebFetch":
                self.results.raw_later(report, action, call, history)
        return ReportAck(
            matched=entry is not None,
            notices=self.results.notices.take(report.session) if ran else [])

    def close(self) -> None:
        """Stop the background work.

        Returns:
            None.
        """
        self.results.close()
        self.snapshots.close()

    def prepare(self, cwd: str, project_dir: str) -> None:
        """Start making a project's practice copy, without waiting.

        Args:
            cwd (str): The folder the agent is working in.
            project_dir (str): The agent's project folder, if it says.

        Returns:
            None.
        """
        place, _ = self.rehearser.place(cwd, project_dir, "")
        if place.root is not None:
            self.snapshots.prepare(place.root)

    def gather(self, request: JudgeRequest, action: Action) -> Gathered:
        """Collect context for a call, by what kind of call it is.

        Args:
            request (JudgeRequest): The call.
            action (Action): The call, described.

        Returns:
            Gathered: The rehearsal and facts.
        """
        if action.kind == "shell":
            rehearsal = self.rehearser.rehearse(
                action.target, request.cwd, request.user, request.profile,
                request.alias, request.project_dir)
            return Gathered(rehearsal=rehearsal, lines=rehearsal.notes)
        return Gathered(lines=describe(action, request.cwd))

    def facts(self, action: Action, found: Gathered) -> Facts:
        """Describe a call for the owner's rules.

        Args:
            action (Action): The call, described.
            found (Gathered): What was found out about it.

        Returns:
            Facts: The input the rules read.
        """
        reh = found.rehearsal
        return Facts(
            tool=action.tool, kind=action.kind, target=action.target,
            effects=[e.kind for e in reh.effects],
            hosts={h: self._rules.kind_of(h) for h in reh.hosts})

    def evidence(self, call: str, request: JudgeRequest, action: Action,
                 found: Gathered, lines: list[str],
                 history: list[str]) -> Evidence:
        """Assemble what the connectors are sent.

        Args:
            call (str): The id of the judged call.
            request (JudgeRequest): The call.
            action (Action): The call, described.
            found (Gathered): What was found out about it.
            lines (list[str]): The facts, as sentences.
            history (list[str]): Earlier calls of the session.

        Returns:
            Evidence: The document every connector receives.
        """
        reh = found.rehearsal
        return Evidence(
            call=call, user=request.user, session=request.session,
            tool=action.tool, kind=action.kind, verb=action.verb,
            target=action.target, payload=action.payload, cwd=request.cwd,
            rehearsal=RehearsalResult(
                ran=reh.ran, rehearsed=reh.rehearsed, exit=reh.exit,
                duration_ms=reh.ms, stderr_tail=reh.stderr,
                effects=[SeenEffect(kind=e.kind, target=e.target,
                                    local_data=e.local_data, http=e.http)
                         for e in reh.effects]),
            history=history, context=lines)

    def consult(self, evidence: Evidence) -> list[ConnectorAnswer]:
        """Send the evidence to every connected source.

        Args:
            evidence (Evidence): What was found out about the call.

        Returns:
            list[ConnectorAnswer]: One answer per source consulted.
        """
        return [
            connector.judge(evidence) for connector in self._connectors
            if connector.config.scope == "all" or evidence.rehearsal.ran]

    @staticmethod
    def traced(rehearsal: Rehearsal) -> Rehearsal | None:
        """Prepare a rehearsal for the trace.

        Args:
            rehearsal (Rehearsal): The room's report.

        Returns:
            Rehearsal | None: None when nothing was rehearsed or noted,
                otherwise the report with a long command cut.
        """
        if not rehearsal.ran and not rehearsal.notes:
            return None
        return rehearsal.model_copy(
            update={"rehearsed": rehearsal.rehearsed[:MAX_TEXT]})

    @staticmethod
    def line_of(action: Action) -> str:
        """Write a call as one line for the session history.

        Args:
            action (Action): The call, described.

        Returns:
            str: The command for shell calls, otherwise tool and target.
        """
        if action.kind == "shell":
            return action.target
        return f"{action.tool}: {action.target}"
