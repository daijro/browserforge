import json
from pathlib import Path

import pytest

from browserforge import Dataset, Generator
from browserforge.core import generator as core_generator

FIXTURE = Path(__file__).parent / 'fixtures' / 'release'


@pytest.fixture(scope='session')
def dataset() -> Dataset:
    return Dataset.load(FIXTURE)


@pytest.fixture
def gen(dataset: Dataset) -> Generator:
    return Generator(dataset, seed=7)


@pytest.fixture(autouse=True)
def _fixture_data(monkeypatch: pytest.MonkeyPatch) -> None:
    # The 1.x classes load the default data: point it at the fixture, and start each test afresh.
    monkeypatch.setenv('BROWSERFORGE_DATA', str(FIXTURE))
    monkeypatch.delenv('BROWSERFORGE_DEVICES', raising=False)
    monkeypatch.setattr(core_generator, '_SHARED', None)


def s(value) -> str:
    """A value as BrowserForge networks store it."""
    return value if isinstance(value, str) else '*STRINGIFIED*' + json.dumps(value)
