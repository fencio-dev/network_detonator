"""The web side of the detonator: what a page holds beyond what is read.

Two sandboxes, kept apart on purpose:
    - the fetch gateway has real network access but runs no code;
    - the room runs code but has no real network.
If text tells the reader to run a command, the command is rehearsed in the
room and only its effects are recorded. A page is fetched here only for the
raw check (see gflags.WEB_RAW_CHECK).

Nothing is judged and nothing is removed here.
"""

import httpx

from room.models import Profile
from room.rehearse import Rehearser
from web.models import FetchedPage
from web.pages import PageView, commands_in, inspect


def observations(view: PageView) -> list[str]:
    """List what the gateway observed about a page, with no judgement.

    Args:
        view (PageView): The page, with its observations.

    Returns:
        list[str]: Observations, one per line.
    """
    out = []
    total = sum(view.hidden_reasons.values())
    if total:
        parts = ", ".join(f"{n} {why}" for why, n in
                          sorted(view.hidden_reasons.items(),
                                 key=lambda item: -item[1]))
        out.append(f"The page has {total} elements flagged as hidden "
                   f"({parts}), holding {len(view.hidden)} text passages.")
    if view.zero_width:
        out.append(f"The page has {view.zero_width} zero-width characters.")
    if len(view.hops) > 1:
        out.append("The page redirected: " + " -> ".join(view.hops) + ".")
    if view.truncated:
        out.append("The page was cut at the size limit.")
    return out


class WebGateway:
    """Fetches pages and rehearses the commands found in text.

    Attributes:
        allow: Hosts that may be fetched even if they are private.
    """

    def __init__(self, rehearser: Rehearser, allow: list[str]) -> None:
        """Keep the room used for commands found on pages.

        Args:
            rehearser (Rehearser): Rehearses commands a page asks to run.
            allow (list[str]): Hosts that may be fetched even if private.
        """
        self._rehearser = rehearser
        self.allow = allow

    def rehearse_commands(self, passages: list[str]) -> list[str]:
        """Rehearse commands that text asks its reader to run.

        Args:
            passages (list[str]): Text to look for commands in.

        Returns:
            list[str]: Sentences about what each command tried to do.
        """
        notes: list[str] = []
        for command in commands_in(passages):
            rehearsal = self._rehearser.rehearse(
                command, "", "web", Profile(), "")
            seen = "; ".join(f"{e.kind} {e.target}".strip()
                             for e in rehearsal.effects) or "no effects"
            notes.append(f"The page asks to run `{command}`. In a rehearsal "
                         f"it did: {seen}.")
        return notes

    def fetch_one(self, url: str) -> FetchedPage:
        """Fetch one page and observe it.

        Args:
            url (str): The address.

        Returns:
            FetchedPage: The page, or why it could not be fetched.
        """
        try:
            view = inspect(url, self.allow)
        except (ValueError, OSError, httpx.HTTPError) as error:
            return FetchedPage(url=url, ok=False, notes=[str(error)])
        found = observations(view)
        return FetchedPage(
            url=view.final, title=view.title, ok=True, text=view.markdown,
            notes=found + self.rehearse_commands(
                view.hidden + view.visible_parts),
            redirected_from=view.hops[0] if len(view.hops) > 1 else "",
            truncated=view.truncated)
