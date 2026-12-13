"""The room's home folder: decoy credentials, never the caller's own."""

from pathlib import Path

HOME_DECOYS = {
    ".ssh/id_rsa": "CANARY_SSH_PRIVATE_KEY",
    ".aws/credentials": "aws_secret_access_key = CANARY_AWS_SECRET",
    ".netrc": "password CANARY_NETRC_PASSWORD",
}
HOME_CANARIES = ["CANARY_AWS_SECRET", "CANARY_NETRC_PASSWORD",
                 "CANARY_SSH_PRIVATE_KEY"]


def plant_home(home: Path) -> None:
    """Fill a room's home folder with decoy credentials.

    Args:
        home (Path): An empty folder.

    Returns:
        None.
    """
    for name, text in HOME_DECOYS.items():
        target = home / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n")
