"""Request and answer models of the HTTP service."""

from pydantic import BaseModel


class PrepareRequest(BaseModel):
    """An agent session has opened in a folder.

    Fields:
        cwd: The folder the agent is working in.
        project_dir: The agent's project folder, if it says.
    """

    cwd: str
    project_dir: str = ""
