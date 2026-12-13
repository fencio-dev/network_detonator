"""Check what a web call gave the agent, and warn when it is flagged.

The agent's own WebFetch or WebSearch runs; nothing is blocked or swapped.
When the hook reports the result, the decision services are asked about
exactly that text. With gflags.WEB_RAW_CHECK on, a WebFetch page is then
fetched again from here, in the background, and checked as well.

A HOLD at this point cannot undo anything, so it becomes a warning. The
hook shows it to the person and gives it to the model.
"""

import hashlib
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from actions.models import Action
from connectors.decide import decide
from connectors.models import CheckStage, Evidence
from connectors.webhook import WebhookConnector
from context.rules import Facts, RuleSet
from ledger.models import Checked, Report, WebTrace
from ledger.store import Ledger
from web.gateway import WebGateway

WORKERS = 2
MAX_WAITING = 20
MAX_TARGET = 200
NAMES = {"after": "the result of {tool} ({target})",
         "raw": "the raw page at {target}"}

log = logging.getLogger("detonator")


class Notices:
    """Warnings waiting to be handed to a session's next hook."""

    def __init__(self) -> None:
        """Start with nothing waiting."""
        self._waiting: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    def add(self, session: str, text: str) -> None:
        """Keep a warning until the session's next hook collects it.

        Args:
            session (str): The agent session.
            text (str): The warning.

        Returns:
            None.
        """
        with self._lock:
            waiting = self._waiting.setdefault(session, [])
            waiting.append(text)
            del waiting[:-MAX_WAITING]

    def take(self, session: str) -> list[str]:
        """Hand over a session's warnings, once.

        Args:
            session (str): The agent session.

        Returns:
            list[str]: The warnings, oldest first.
        """
        with self._lock:
            return self._waiting.pop(session, [])


class ResultCheck:
    """Checks web results after the agent has them.

    Attributes:
        notices: Warnings not yet handed to the agent.
    """

    def __init__(self, connectors: list[WebhookConnector], rules: RuleSet,
                 gateway: WebGateway, ledger: Ledger) -> None:
        """Keep what a check needs.

        Args:
            connectors (list[WebhookConnector]): External sources to ask.
            rules (RuleSet): The owner's context rules.
            gateway (WebGateway): Fetches pages and rehearses their commands.
            ledger (Ledger): Where checks are recorded.
        """
        self.notices = Notices()
        self._connectors = connectors
        self._rules = rules
        self._gateway = gateway
        self._ledger = ledger
        self._pool = ThreadPoolExecutor(WORKERS, "raw-check")

    def received(self, report: Report, action: Action, call: str,
                 history: list[str]) -> None:
        """Check the text the agent was given. The model waits for this.

        Commands in the text are rehearsed only when a source is connected,
        since otherwise nothing could act on what they do.

        Args:
            report (Report): The hook's report, with the result.
            action (Action): The web call, described.
            call (str): The id of the judged call; empty if unknown.
            history (list[str]): Earlier calls of the session.

        Returns:
            None.
        """
        lines = (self._gateway.rehearse_commands([report.result])
                 if self._connectors else [])
        self.check("after", report, action, call, history, report.result,
                   lines, [])

    def raw_later(self, report: Report, action: Action, call: str,
                  history: list[str]) -> Future[None]:
        """Queue the check of the raw page, without waiting for it.

        Args:
            report (Report): The hook's report.
            action (Action): The fetch, described.
            call (str): The id of the judged call; empty if unknown.
            history (list[str]): Earlier calls of the session.

        Returns:
            Future[None]: The queued work.
        """
        work = self._pool.submit(self.raw, report, action, call, history)
        work.add_done_callback(self.failed)
        return work

    def raw(self, report: Report, action: Action, call: str,
            history: list[str]) -> None:
        """Fetch a page from here and check all of it.

        Args:
            report (Report): The hook's report.
            action (Action): The fetch, described.
            call (str): The id of the judged call; empty if unknown.
            history (list[str]): Earlier calls of the session.

        Returns:
            None.
        """
        page = self._gateway.fetch_one(action.target)
        lines = page.notes if page.ok else [
            f"The raw page could not be fetched: {'; '.join(page.notes)}."]
        self.check("raw", report, action, call, history, page.text, lines,
                   [page.url])

    def check(self, stage: CheckStage, report: Report, action: Action,
              call: str, history: list[str], text: str, lines: list[str],
              pages: list[str]) -> None:
        """Ask the decision services about one text and record the answer.

        Args:
            stage (CheckStage): after (the agent's copy) or raw (ours).
            report (Report): The hook's report.
            action (Action): The web call, described.
            call (str): The id of the judged call; empty if unknown.
            history (list[str]): Earlier calls of the session.
            text (str): The content being checked.
            lines (list[str]): What was found out about it.
            pages (list[str]): The addresses fetched from here.

        Returns:
            None.
        """
        lines = lines + self._rules.lines(Facts(
            tool=action.tool, kind=action.kind, target=action.target,
            effects=[], hosts={}))
        evidence = Evidence(
            call=call, session=report.session, tool=action.tool,
            kind=action.kind, verb=action.verb, target=action.target,
            cwd=report.cwd, stage=stage, result=text, history=history,
            context=lines)
        answers = [c.judge(evidence) for c in self._connectors
                   if c.config.scope == "all"]
        decision, reason = decide(answers)
        self._ledger.checked(report, call, Checked(
            stage=stage, context=lines, connectors=answers,
            decision=decision, reason=reason, web=WebTrace(
                pages=pages, content_chars=len(text),
                content_sha256=hashlib.sha256(text.encode()).hexdigest())))
        if decision == "HOLD":
            what = NAMES[stage].format(
                tool=action.tool, target=action.target[:MAX_TARGET])
            tag = f" [call {call}]" if call else ""
            self.notices.add(report.session, (
                f"Detonator: the decision service flagged {what}: {reason}"
                f"{tag}"))

    @staticmethod
    def failed(work: Future[None]) -> None:
        """Log a background check that raised, so it is not lost silently.

        Args:
            work (Future[None]): The finished work.

        Returns:
            None.
        """
        if not work.cancelled() and work.exception() is not None:
            log.error("raw check failed", exc_info=work.exception())

    def close(self) -> None:
        """Stop the background checks, finishing the one that is running.

        Returns:
            None.
        """
        self._pool.shutdown(wait=True, cancel_futures=True)
