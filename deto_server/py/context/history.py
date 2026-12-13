"""What an agent session did earlier, so each call is judged in context."""

import threading
from collections import deque

KEEP = 5
MAX_LINE = 500


class History:
    """The last few calls of each session that were let through."""

    def __init__(self) -> None:
        """Start empty."""
        self._items: dict[str, deque[str]] = {}
        self._lock = threading.Lock()

    def for_session(self, session: str) -> list[str]:
        """List a session's earlier calls.

        Args:
            session (str): The agent session.

        Returns:
            list[str]: The last few calls, oldest first.
        """
        with self._lock:
            return list(self._items.get(session, ()))

    def remember(self, session: str, line: str) -> None:
        """Add a call to its session's history.

        Args:
            session (str): The agent session; empty is ignored.
            line (str): The call, as one line of text.

        Returns:
            None.
        """
        if not session:
            return
        with self._lock:
            self._items.setdefault(
                session, deque(maxlen=KEEP)).append(line[:MAX_LINE])
