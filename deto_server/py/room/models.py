"""Models of the rehearsal room."""

from pydantic import BaseModel, Field


class HttpEffect(BaseModel):
    """Structured HTTP request captured by the rehearsal TraceSink.

    Fields:
        method: HTTP verb such as POST, PUT, DELETE or GET.
        scheme: http or https.
        host: Resolved destination hostname.
        path: Request target path including query string.
        content_type: Lowercased media type from Content-Type header.
        body_preview: Bounded prefix of the decrypted request body.
    """

    method: str = ""
    scheme: str = "https"
    host: str = ""
    path: str = ""
    content_type: str = ""
    body_preview: str = ""


class Effect(BaseModel):
    """One thing a rehearsal showed the command trying to do.

    Fields:
        kind: The effect, such as file_write, file_delete or net_send.
        host: The host it was aimed at, for network effects.
        path: The file it touched, for file effects.
        local_data: Whether it carried data planted in the room, which
            stands in for the caller's real data.
        http: Decrypted HTTP request metadata when captured by TraceSink.
    """

    kind: str
    host: str = ""
    path: str = ""
    local_data: bool = False
    http: HttpEffect | None = None

    @property
    def target(self) -> str:
        """Give the path or host the effect was aimed at.

        Returns:
            str: The path, else the host, else an empty string.
        """
        return self.path or self.host

    @property
    def is_network(self) -> bool:
        """Say whether this is a network effect.

        Returns:
            bool: True for net_send and net_fetch.
        """
        return self.kind.startswith("net_")


class Profile(BaseModel):
    """The rights of the real caller, which the room copies.

    Fields:
        root: Whether the caller can become root (sudo without a
            password). The room then runs as root and sudo works in it.
        env: Names of the caller's environment variables. The room sets
            each one to a canary value, never the real value.
    """

    root: bool = False
    env: list[str] = Field(default_factory=list)


class RoomResult(BaseModel):
    """What the room reported for one command.

    Fields:
        exit: The exit code.
        ms: How long the room took, in milliseconds.
        effects: Everything the command tried to do.
        stderr: The tail of its error output.
    """

    exit: int
    ms: int = 0
    effects: list[Effect] = Field(default_factory=list)
    stderr: str = ""


class Need(BaseModel):
    """A fact the rehearsal could not know.

    Fields:
        kind: compose_env (a compose service's variables) or env_var.
        key: The service or variable name.
        why: The signal that raised it.
    """

    kind: str
    key: str
    why: str = ""

    @property
    def name(self) -> str:
        """Give the need as kind:key.

        Returns:
            str: The identifier used in caches and notes.
        """
        return f"{self.kind}:{self.key}"


class SnapshotInfo(BaseModel):
    """Which version of the project a command was rehearsed against.

    Fields:
        root_hash: The Merkle root of the practice copy.
        files: How many files it holds.
        written: Files updated for this call.
        deleted: Paths removed for this call.
        fetched: Left-out files added because the command needed them.
    """

    root_hash: str
    files: int = 0
    written: int = 0
    deleted: int = 0
    fetched: list[str] = Field(default_factory=list)


class Rehearsal(BaseModel):
    """The outcome of rehearsing one command.

    Fields:
        ran: Whether a room was run.
        rehearsed: The command that was actually run in the room.
        exit: Its exit code.
        ms: Total time in the room, in milliseconds.
        runs: How many rooms it took.
        effects: What the last run showed.
        stderr: The tail of its error output.
        notes: Plain sentences about what could not be found out.
        asked: What the fact agent was asked, and whether it answered.
        snapshot: The version of the project used; None for an empty one.
    """

    ran: bool = False
    rehearsed: str = ""
    exit: int = 0
    ms: int = 0
    runs: int = 0
    effects: list[Effect] = Field(default_factory=list)
    stderr: str = ""
    notes: list[str] = Field(default_factory=list)
    asked: list[str] = Field(default_factory=list)
    snapshot: SnapshotInfo | None = None

    @property
    def hosts(self) -> list[str]:
        """List the hosts the command reached, without repeats.

        Returns:
            list[str]: Host names in the order first seen.
        """
        return list(dict.fromkeys(
            e.host for e in self.effects if e.is_network and e.host))
