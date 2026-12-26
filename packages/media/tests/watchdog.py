"""Work that waits for ever ends the run, and shows the stack of each thread."""

import faulthandler
import os
import sys
from collections.abc import Iterator

import pytest

STDERR = pytest.StashKey[int]()


def pytest_configure(config: pytest.Config) -> None:
    # During a test, pytest catches what goes to stderr, and an exit throws that away.
    config.stash[STDERR] = os.dup(sys.__stderr__.fileno())


@pytest.fixture(autouse=True)
def no_endless_wait(request: pytest.FixtureRequest) -> Iterator[None]:
    seconds = 600 if request.node.get_closest_marker("bench") else 60
    faulthandler.dump_traceback_later(seconds, exit=True, file=request.config.stash[STDERR])
    yield
    faulthandler.cancel_dump_traceback_later()
