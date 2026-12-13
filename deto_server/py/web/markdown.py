"""Convert a web page to Markdown without losing any of its text.

The conversion keeps every text node of the page body in reading order,
and keeps links (as absolute addresses), headings, lists, code, tables and
image descriptions. Only things that are not page text are left out:
scripts, styles, templates, the document head and comments.
"""

import re
from html.parser import HTMLParser
from urllib.parse import urljoin

SKIP = {"script", "style", "template", "noscript", "head"}
BLOCKS = {"p", "div", "section", "article", "header", "footer", "nav",
          "main", "aside", "blockquote", "figure", "figcaption", "form",
          "fieldset", "details", "summary", "dl", "dt", "dd", "address"}
HEADINGS = {f"h{n}": "#" * n + " " for n in range(1, 7)}
INLINE = {"span", "text", "tspan", "button", "label", "small", "time",
          "abbr", "cite", "sup", "sub", "mark", "bdi", "kbd", "var", "q",
          "s", "u"}
VOID = {"br", "hr", "img", "input", "meta", "link", "source", "wbr", "area",
        "base", "col", "embed", "param", "track"}


class Markdown(HTMLParser):
    """Builds Markdown from a page as the page is read.

    Attributes:
        out: The finished lines, in order.
    """

    def __init__(self, base: str) -> None:
        """Start empty.

        Args:
            base (str): The page address, for turning links absolute.
        """
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._base = base
        self._line: list[str] = []
        self._skip = 0
        self._pre = 0
        self._lists: list[list[str]] = []
        self._prefix = ""
        self._links: list[str] = []
        self._boundary = False
        self._run = 0

    def flush(self, prefix: str = "") -> None:
        """Write the text collected for the current line, if any.

        Args:
            prefix (str): Text to put in front, such as a list marker.

        Returns:
            None.
        """
        text = "".join(self._line)
        self._line.clear()
        if not self._pre:
            text = re.sub(r"[ \t\r\n]+", " ", text).strip()
        if text.strip():
            self.out.append(prefix + text)

    def gap(self) -> None:
        """Close the current block and leave a blank line after it.

        Returns:
            None.
        """
        self.flush(self._prefix)
        self._prefix = ""
        if self.out and self.out[-1] != "":
            self.out.append("")

    def handle_starttag(
            self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Open an element.

        Args:
            tag (str): The tag name.
            attrs (list): Its attributes.

        Returns:
            None.
        """
        found = dict(attrs)
        if tag in SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in INLINE:
            self._boundary = True
        if tag in HEADINGS:
            self.gap()
            self._prefix = HEADINGS[tag]
        elif tag in ("ul", "ol"):
            self.gap()
            self._lists.append([tag, "0"])
        elif tag == "li":
            self.flush(self._prefix)
            depth = max(len(self._lists) - 1, 0)
            if self._lists and self._lists[-1][0] == "ol":
                self._lists[-1][1] = str(int(self._lists[-1][1]) + 1)
                mark = self._lists[-1][1] + ". "
            else:
                mark = "- "
            self._prefix = "  " * depth + mark
        elif tag == "pre":
            self.gap()
            self.out.append("```")
            self._pre += 1
        elif tag == "code" and not self._pre:
            self._line.append("`")
        elif tag in ("strong", "b"):
            self._line.append("**")
        elif tag in ("em", "i"):
            self._line.append("*")
        elif tag == "a":
            href = urljoin(self._base, found.get("href") or "")
            keep = bool(found.get("href")) and not href.startswith(
                "javascript:")
            self._links.append(href if keep else "")
            if keep:
                self._line.append("[")
        elif tag == "br":
            self._line.append("\n" if self._pre else " \n")
            if not self._pre:
                self.flush(self._prefix)
        elif tag == "hr":
            self.gap()
            self.out += ["---", ""]
        elif tag == "img":
            alt = (found.get("alt") or "").strip()
            if alt:
                src = urljoin(self._base, found.get("src") or "")
                self._line.append(f"![{alt}]({src})")
        elif tag in ("td", "th"):
            self._line.append(" | ")
        elif tag in ("tr", "table") or tag in BLOCKS:
            self.gap()

    def handle_endtag(self, tag: str) -> None:
        """Close an element.

        Args:
            tag (str): The tag name.

        Returns:
            None.
        """
        if tag in SKIP:
            self._skip = max(self._skip - 1, 0)
            return
        if self._skip:
            return
        if tag in INLINE:
            self._boundary = True
        if tag in HEADINGS or tag in BLOCKS or tag in ("tr", "table"):
            self.gap()
        elif tag == "li":
            self.flush(self._prefix)
            self._prefix = ""
        elif tag in ("ul", "ol"):
            self.gap()
            if self._lists:
                self._lists.pop()
        elif tag == "pre":
            self.flush()
            self._pre = max(self._pre - 1, 0)
            self.out += ["```", ""]
        elif tag == "code" and not self._pre:
            self._line.append("`")
        elif tag in ("strong", "b"):
            self._line.append("**")
        elif tag in ("em", "i"):
            self._line.append("*")
        elif tag == "a" and self._links:
            href = self._links.pop()
            if href:
                self._line.append(f"]({href})")

    def handle_data(self, data: str) -> None:
        """Add a run of page text.

        Args:
            data (str): The text.

        Returns:
            None.
        """
        if self._skip:
            return
        text = data.strip()
        if self._boundary and self._line and text:
            last = self._line[-1][-1:]
            if (last and not last.isspace() and not data[:1].isspace()
                    and (self._run > 1 or len(text) > 1)):
                self._line.append(" ")
        self._boundary = False
        if text:
            self._run = len(text)
        self._line.append(data)

    def result(self) -> str:
        """Finish and return the Markdown.

        Returns:
            str: The whole page as Markdown.
        """
        self.gap()
        return re.sub(r"\n{3,}", "\n\n", "\n".join(self.out)).strip() + "\n"


def to_markdown(html: str, base: str) -> str:
    """Convert a page to Markdown.

    Args:
        html (str): The page source.
        base (str): The page address, for turning links absolute.

    Returns:
        str: The page as Markdown, with all of its text.
    """
    converter = Markdown(base)
    converter.feed(html)
    converter.close()
    return converter.result()
