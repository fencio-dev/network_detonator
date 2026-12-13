"""The server's side of the fact agent: ask, and remember answers."""

import time

import httpx

from facts.models import ProbeAnswer, ProbeRequest

CACHE_TTL_S = 900.0


class FactClient:
    """Asks the fact agent for facts and caches the answers.

    Attributes:
        url: The agent's address; empty means no agent is configured.
    """

    def __init__(self, url: str, token: str = "") -> None:
        """Set where the agent is.

        Args:
            url (str): The agent's address, or empty for none.
            token (str): The bearer token it expects.
        """
        self.url = url
        self._token = token
        self._cache: dict[tuple[str, str, str], tuple[float, ProbeAnswer]] = {}

    def ask(self, user: str, kind: str, key: str, cwd: str) -> ProbeAnswer:
        """Ask for one fact, from the cache when it is fresh.

        Never raises: an agent that cannot be reached gives a failed answer.

        Args:
            user (str): Whose environment it is, for the cache.
            kind (str): compose_env or env_var.
            key (str): The service or variable.
            cwd (str): The project folder to read.

        Returns:
            ProbeAnswer: The agent's answer.
        """
        slot = (user, kind, key + "@" + cwd)
        cached = self._cache.get(slot)
        if cached and time.time() - cached[0] < CACHE_TTL_S:
            return cached[1]
        if not self.url:
            return ProbeAnswer(ok=False, reason="no fact agent set up")
        headers = ({"Authorization": "Bearer " + self._token}
                   if self._token else {})
        probe = ProbeRequest(kind=kind, key=key, cwd=cwd)
        try:
            reply = httpx.post(self.url + "/context", json=probe.model_dump(),
                               headers=headers, timeout=30, trust_env=False)
            reply.raise_for_status()
            answer = ProbeAnswer.model_validate(reply.json())
        except (httpx.HTTPError, ValueError) as error:
            return ProbeAnswer(
                ok=False, reason=f"fact agent unreachable: {error}"[:200])
        if answer.ok:
            self._cache[slot] = (time.time(), answer)
        return answer
