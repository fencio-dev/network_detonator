"""The environment docker commands run in."""

import os

PROXIES = {"HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"}


def clean_env() -> dict[str, str]:
    """Build an environment for docker without proxy settings.

    Returns:
        dict[str, str]: The process environment, minus proxy variables.
    """
    return {k: v for k, v in os.environ.items() if k not in PROXIES}
