"""Models of the web gateway."""

from pydantic import BaseModel, Field


class FetchedPage(BaseModel):
    """One fetched page, ready to hand to the agent.

    Fields:
        url: The address after redirects.
        title: The page title.
        ok: Whether the page was fetched.
        text: The whole page as Markdown when fetched.
        notes: Observations (hidden text, redirects) or the failure reason.
        redirected_from: The address asked for, when it redirected.
        truncated: Whether the page was cut at the size limit.
    """

    url: str
    title: str = ""
    ok: bool
    text: str = ""
    notes: list[str] = Field(default_factory=list)
    redirected_from: str = ""
    truncated: bool = False
