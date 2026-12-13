"""Settings, read once from the environment.

Every variable starts with DETONATOR_. Nothing is required: with no
settings the detonator rehearses calls, records them, and allows them all.
"""

import os
from pathlib import Path

from pydantic import BaseModel, Field


class Settings(BaseModel):
    """How one running detonator is set up.

    Fields:
        room_image: The Docker image used as the rehearsal room.
        room_budget_s: Seconds one rehearsal may run.
        max_runs: Rehearsals per call when facts are missing.
        data_dir: Where the trace files are kept (under traces/).
        retention_days: Days a trace file is kept after its last write;
            0 keeps them forever.
        rules_file: The owner's context rules; empty uses the example.
        catalog_file: The tool catalog; empty uses the built-in one.
        connectors: Connector setup as JSON, or empty for none.
        connectors_file: A file holding the same JSON.
        fact_agent_url: The fact agent, or empty to skip fact probes.
        fact_agent_token: The bearer token the fact agent expects.
        token: The bearer token callers must send; empty means none.
        workspaces: Server-side copies of project folders, as
            "suffix=path;suffix=path", for a server that is not on the
            agent's machine.
        default_workspace: The copy used when no folder matches.
        prepare_wait_s: Seconds a call waits for the practice copy before
            it is rehearsed without the project.
        max_project_files: The most files a practice copy may hold.
        max_project_mb: The most megabytes a practice copy may hold.
        fetch_allow_hosts: Hosts the web gateway may fetch even if they
            resolve to a private address (for local test pages).
    """

    room_image: str = "network-detonator-room:latest"
    room_budget_s: int = 10
    max_runs: int = 3
    retention_days: int = 30
    data_dir: Path = Field(default_factory=lambda: Path.home() / ".detonator")
    rules_file: str = ""
    catalog_file: str = ""
    connectors: str = ""
    connectors_file: str = ""
    fact_agent_url: str = ""
    fact_agent_token: str = ""
    token: str = ""
    workspaces: str = ""
    default_workspace: str = ""
    prepare_wait_s: float = 5.0
    max_project_files: int = 100_000
    max_project_mb: int = 2000
    fetch_allow_hosts: list[str] = Field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Settings":
        """Read the settings from DETONATOR_* environment variables.

        Returns:
            Settings: The settings, with defaults for anything unset.
        """
        env = os.environ

        def listed(name: str) -> list[str]:
            """Split a comma separated variable.

            Args:
                name (str): The variable name.

            Returns:
                list[str]: Its non-empty items.
            """
            return [x for x in env.get(name, "").split(",") if x]

        values: dict[str, object] = {
            "room_image": env.get("DETONATOR_ROOM_IMAGE"),
            "room_budget_s": env.get("DETONATOR_ROOM_BUDGET_S"),
            "max_runs": env.get("DETONATOR_MAX_RUNS"),
            "data_dir": env.get("DETONATOR_DATA_DIR"),
            "retention_days": env.get("DETONATOR_RETENTION_DAYS"),
            "rules_file": env.get("DETONATOR_RULES"),
            "catalog_file": env.get("DETONATOR_CATALOG"),
            "connectors": env.get("DETONATOR_CONNECTORS"),
            "connectors_file": env.get("DETONATOR_CONNECTORS_FILE"),
            "fact_agent_url": env.get("DETONATOR_FACT_AGENT_URL"),
            "fact_agent_token": env.get("DETONATOR_FACT_AGENT_TOKEN"),
            "token": env.get("DETONATOR_TOKEN"),
            "workspaces": env.get("DETONATOR_WORKSPACES"),
            "default_workspace": env.get("DETONATOR_DEFAULT_WORKSPACE"),
            "prepare_wait_s": env.get("DETONATOR_PREPARE_WAIT_S"),
            "max_project_files": env.get("DETONATOR_MAX_PROJECT_FILES"),
            "max_project_mb": env.get("DETONATOR_MAX_PROJECT_MB"),
            "fetch_allow_hosts": listed("DETONATOR_FETCH_ALLOW_HOSTS"),
        }
        return cls.model_validate(
            {k: v for k, v in values.items() if v})
