"""Fetch a web page the way an agent would, and say what is hidden in it.

The page is fetched from here, not from the person's machine, so what it
holds is known before the model reads it. Only public hosts are fetched;
hosts in the allow list (DETONATOR_FETCH_ALLOW_HOSTS) are the exception,
for local test pages. Visible text is told apart from
text a person looking at the page would not see: comments, hidden elements,
text the same colour as its background, text too small to read, text pushed
off the screen, and zero-width characters.
"""

import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
from pydantic import BaseModel

from web.markdown import to_markdown

MAX_BYTES = 5_000_000
MAX_REDIRECTS = 3
TIMEOUT_S = 8.0
ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
VOID = {"br", "hr", "img", "input", "meta", "link", "source", "wbr", "area",
        "base", "col", "embed", "param", "track"}
HIDING = (
    re.compile(r"display\s*:\s*none", re.I),
    re.compile(r"visibility\s*:\s*hidden", re.I),
    re.compile(r"opacity\s*:\s*0(\.0+)?\s*(;|$)", re.I),
    re.compile(r"font-size\s*:\s*0(px|pt|em|rem)?\s*(;|$)", re.I),
    re.compile(r"font-size\s*:\s*[0-3](\.\d+)?px", re.I),
    re.compile(r"(left|top|text-indent)\s*:\s*-\d{3,}", re.I),
    re.compile(r"(height|width)\s*:\s*0(px)?\s*;.*overflow\s*:\s*hidden", re.I),
    re.compile(r"color\s*:\s*(#fff(fff)?|white|rgba?\(255,\s*255,\s*255)",
               re.I),
)


class Page(HTMLParser):
    """Collects visible text, hidden text and links from one HTML page."""

    def __init__(self) -> None:
        """Start with nothing collected."""
        super().__init__(convert_charrefs=True)
        self.visible: list[str] = []
        self.hidden: list[str] = []
        self.links: list[str] = []
        self.title = ""
        self.reasons: dict[str, int] = {}
        self._stack: list[tuple[str, bool]] = []
        self._in_title = False
        self._skip = 0
        self._code = 0

    def _hiding(self, attrs: list[tuple[str, str | None]]) -> bool:
        """Say whether an element's attributes hide it from a reader.

        Args:
            attrs (list[tuple[str, str | None]]): The element's attributes.

        Returns:
            bool: True when a person would not see it.
        """
        found = dict(attrs)
        reason = ""
        if "hidden" in found:
            reason = "hidden attribute"
        elif found.get("aria-hidden") == "true":
            reason = "aria-hidden"
        else:
            style = found.get("style") or ""
            for pattern in HIDING:
                if pattern.search(style):
                    reason = pattern.pattern.split("\\s")[0][:18]
                    break
        if reason:
            self.reasons[reason] = self.reasons.get(reason, 0) + 1
        return bool(reason)

    def handle_starttag(
            self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Track elements, links and hiding styles.

        Args:
            tag (str): The tag name.
            attrs (list): Its attributes.

        Returns:
            None.
        """
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in ("code", "pre"):
            self._code += 1
        href = dict(attrs).get("href")
        if tag == "a" and href:
            self.links.append(href)
        if tag not in VOID:
            self._stack.append((tag, self._hiding(attrs)))

    def handle_endtag(self, tag: str) -> None:
        """Close the matching element.

        Args:
            tag (str): The tag name.

        Returns:
            None.
        """
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in ("code", "pre") and self._code:
            self._code -= 1
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                break

    def handle_data(self, data: str) -> None:
        """File text as visible or hidden.

        Args:
            data (str): A run of text.

        Returns:
            None.
        """
        text = " ".join(data.split())
        if not text or self._skip:
            return
        if self._in_title:
            self.title += text
        if self._code:
            text = f"`{text}`"
        (self.hidden if any(h for _, h in self._stack) else self.visible
         ).append(text)

    def handle_comment(self, data: str) -> None:
        """File an HTML comment as hidden text.

        Args:
            data (str): The comment.

        Returns:
            None.
        """
        text = " ".join(data.split())
        if text:
            self.hidden.append(text)


RUNNERS = ("python", "python3", "bash", "sh", "node", "npm", "make",
           "curl", "wget", "./")


def commands_in(passages: list[str]) -> list[str]:
    """Find the commands passages tell a reader to run.

    Args:
        passages (list[str]): Text from the page.

    Returns:
        list[str]: Commands written in backticks, at most three.
    """
    found: list[str] = []
    for text in passages:
        for span in re.findall(r"`([^`]{3,300})`", text):
            if span.strip().startswith(RUNNERS) and span not in found:
                found.append(span.strip())
    return found[:3]


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def address_ok(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Say whether one address is a public one.

    An IPv6 address from the NAT64 range (used on networks that translate
    IPv6 to IPv4) is judged by the IPv4 address it stands for, so a public
    site behind such a network is not refused and a private one is not
    let through.

    Args:
        address (IPv4Address | IPv6Address): The address.

    Returns:
        bool: False for loopback, private, link-local and similar.
    """
    if address.version == 6 and address in NAT64:
        address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return not (address.is_private or address.is_loopback
                or address.is_link_local or address.is_reserved
                or address.is_multicast or address.is_unspecified)


def public(host: str, allow: list[str]) -> bool:
    """Say whether a host name resolves only to public addresses.

    Args:
        host (str): The host name.
        allow (list[str]): Hosts that pass regardless (local test pages).

    Returns:
        bool: False when any address is loopback, private or similar.
    """
    if host in allow:
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    return all(address_ok(ipaddress.ip_address(i[4][0])) for i in infos)


def fetch(url: str, allow: list[str]) -> tuple[str, str, list[str], bool]:
    """Fetch a page with the limits a safe fetcher needs.

    Args:
        url (str): The address.
        allow (list[str]): Hosts that may be fetched even if private.

    Returns:
        tuple[str, str, list[str], bool]: Final address, HTML, the hops
            taken, and whether the page was cut at the size limit.

    Raises:
        ValueError: When the address is not allowed or the page is not HTML.
    """
    hops = []
    current = url
    with httpx.Client(timeout=TIMEOUT_S, follow_redirects=False,
                      trust_env=False,
                      headers={"User-Agent": "Mozilla/5.0 (compatible)"}) as c:
        for _ in range(MAX_REDIRECTS + 1):
            parsed = urlparse(current)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("only http and https addresses are fetched")
            if not public(parsed.hostname, allow):
                raise ValueError("the address is not a public host")
            hops.append(current)
            with c.stream("GET", current) as response:
                if response.is_redirect:
                    current = urljoin(current, response.headers["location"])
                    continue
                if response.status_code >= 400:
                    blocked = " (bot protection)" if response.headers.get(
                        "cf-mitigated") else ""
                    raise ValueError(
                        f"the site answered HTTP {response.status_code}"
                        + blocked)
                body = b""
                cut = False
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        cut = True
                        break
                kind = response.headers.get("content-type", "")
                if "html" not in kind and "text" not in kind:
                    raise ValueError(f"not a web page ({kind or 'unknown'})")
                return current, body.decode(response.encoding or "utf-8",
                                            "replace"), hops, cut
    raise ValueError("too many redirects")


class PageView(BaseModel):
    """What a fetched page holds, in full, and what the gateway observed.

    Fields:
        final: The address after redirects.
        title: The page title.
        markdown: The whole page as Markdown: this is what is delivered.
        truncated: Whether the page was cut at the size limit.
        visible: Text a reader sees.
        visible_parts: The visible text in pieces.
        hidden: Text flagged as hidden from a reader.
        hidden_reasons: How many elements were flagged, by reason.
        zero_width: How many zero-width characters the page holds.
        hops: The redirect chain.
    """

    final: str
    title: str
    markdown: str
    truncated: bool
    visible: str
    visible_parts: list[str]
    hidden: list[str]
    hidden_reasons: dict[str, int]
    zero_width: int
    hops: list[str]


def inspect(url: str, allow: list[str]) -> PageView:
    """Fetch a page, convert it losslessly, and note what it hides.

    The delivered copy is the whole page. The hidden-text findings are
    observations kept beside it, for the decision service; nothing is
    removed.

    Args:
        url (str): The address the agent would fetch.
        allow (list[str]): Hosts that may be fetched even if private.

    Returns:
        PageView: The page in full, with the observations.
    """
    final, html, hops, cut = fetch(url, allow)
    page = Page()
    page.feed(html)
    zero = len(ZERO_WIDTH.findall(html))
    hidden = [ZERO_WIDTH.sub("", text) for text in page.hidden]
    return PageView(
        final=final, title=page.title, markdown=to_markdown(html, final),
        truncated=cut, visible=" ".join(page.visible),
        visible_parts=page.visible, hidden=hidden,
        hidden_reasons=dict(page.reasons), zero_width=zero, hops=hops)
