"""Shared fixtures."""

import pytest

from actions.normalise import load_catalog
from core.detonator import Detonator
from context.rules import RuleSet
from ledger.files import TraceFiles
from ledger.store import Ledger
from core.settings import Settings


@pytest.fixture
def catalog():
    return load_catalog()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path)


@pytest.fixture
def make_detonator(settings):
    """Build a detonator around fake connectors."""

    def build(connectors=None, rules=None) -> Detonator:
        return Detonator(settings, connectors or [], rules or RuleSet(),
                         Ledger(TraceFiles(settings.data_dir / "traces")))
    return build
