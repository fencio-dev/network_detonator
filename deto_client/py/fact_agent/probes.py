"""The fact agent's probes: read facts from the real environment.

A probe reads one project file (docker-compose.yml or .env) inside a folder
the agent was told it may read. It shares facts only: the value of any
secret-looking variable never leaves, a canary stands in for it.
"""

import re
from pathlib import Path

import yaml

from fact_agent.models import ProbeAnswer, ProbeRequest

SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|KEY", re.I)
SUBSTITUTION = re.compile(r"\$\{(\w+)\}")
KINDS = {"compose_env", "env_var"}


def parse_dotenv(text: str) -> dict[str, str]:
    """Read KEY=value lines.

    Args:
        text (str): The file contents.

    Returns:
        dict[str, str]: The variables.
    """
    out: dict[str, str] = {}
    for line in text.splitlines():
        name, sep, value = line.partition("=")
        if sep and not name.startswith("#"):
            out[name.strip()] = value.strip()
    return out


def share(values: dict[str, str]) -> ProbeAnswer:
    """Swap secret values for canaries before anything is sent.

    Args:
        values (dict[str, str]): The variables found.

    Returns:
        ProbeAnswer: A successful answer with secrets withheld.
    """
    env: dict[str, str] = {}
    redacted: list[str] = []
    for name, value in values.items():
        if SECRET_NAME.search(name):
            env[name] = f"CANARY_{name.upper()}"
            redacted.append(name)
        else:
            env[name] = value
    return ProbeAnswer(ok=True, env=env, redacted=redacted)


def compose_env(folder: Path, service: str) -> ProbeAnswer:
    """Resolve the environment a compose service runs under.

    Args:
        folder (Path): The project folder.
        service (str): The compose service name.

    Returns:
        ProbeAnswer: The service's variables, secrets withheld.
    """
    compose = folder / "docker-compose.yml"
    if not compose.is_file():
        return ProbeAnswer(ok=False, reason="no docker-compose.yml here")
    services = (yaml.safe_load(compose.read_text()) or {}).get("services", {})
    found = services.get(service)
    if found is None:
        return ProbeAnswer(ok=False, reason=f"service {service} not found")
    dotenv_file = folder / ".env"
    dotenv = (parse_dotenv(dotenv_file.read_text())
              if dotenv_file.is_file() else {})
    raw = found.get("environment", {})
    resolved = {
        name: SUBSTITUTION.sub(lambda m: dotenv.get(m.group(1), ""), str(v))
        for name, v in raw.items()
    }
    return share(resolved)


def env_var(folder: Path, name: str) -> ProbeAnswer:
    """Look one variable up in the project's .env file.

    Args:
        folder (Path): The project folder.
        name (str): The variable name.

    Returns:
        ProbeAnswer: The variable, secret withheld.
    """
    dotenv_file = folder / ".env"
    if not dotenv_file.is_file():
        return ProbeAnswer(ok=False, reason="no .env here")
    values = parse_dotenv(dotenv_file.read_text())
    if name not in values:
        return ProbeAnswer(ok=False, reason=f"{name} not set")
    return share({name: values[name]})


def permitted(cwd: str, allowed: list[Path]) -> Path | None:
    """Check that a requested folder lies inside an allowed root.

    Args:
        cwd (str): The folder the request names.
        allowed (list[Path]): Roots the agent may read from.

    Returns:
        Path | None: The folder, or None when it may not be read.
    """
    folder = Path(cwd).resolve()
    inside = any(folder == base or base in folder.parents for base in allowed)
    return folder if inside and folder.is_dir() else None


def answer_probe(request: ProbeRequest, allowed: list[Path]) -> ProbeAnswer:
    """Answer one probe.

    Args:
        request (ProbeRequest): The probe.
        allowed (list[Path]): Roots the agent may read from.

    Returns:
        ProbeAnswer: The fact, or why it cannot be shared.
    """
    if request.kind not in KINDS:
        return ProbeAnswer(ok=False, reason="this kind is not allowed")
    folder = permitted(request.cwd, allowed)
    if folder is None:
        return ProbeAnswer(ok=False, reason="folder not readable by agent")
    if request.kind == "compose_env":
        return compose_env(folder, request.key)
    return env_var(folder, request.key)
