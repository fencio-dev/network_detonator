"""Delete every practice copy this server has made.

    python -m snapshot.clean        (from deto_server/py)

The copies are caches: the next call in a project makes a new one.
"""

from core.settings import Settings
from snapshot.layers import LayerError
from snapshot.store import Snapshots


def main() -> int:
    """Remove the project copies and say how many there were.

    Returns:
        int: The exit code.
    """
    try:
        removed = Snapshots(Settings.from_env()).remove_all()
    except LayerError as error:
        print(f"could not remove the copies: {error}")
        return 1
    print(f"removed {removed} project cop{'y' if removed == 1 else 'ies'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
