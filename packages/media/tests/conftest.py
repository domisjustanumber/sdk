import faulthandler
import io
import os
import shutil
import subprocess
import tarfile
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from videos import write_video

PACKAGE = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_endless_wait(request: pytest.FixtureRequest) -> Iterator[None]:
    """A decoder that waits for ever ends the run with the stack of each thread."""
    faulthandler.dump_traceback_later(600 if request.node.get_closest_marker("bench") else 60, exit=True)
    yield
    faulthandler.cancel_dump_traceback_later()


@pytest.fixture(scope="session", autouse=True)
def programs() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    assert not missing, f"these tests need {' and '.join(missing)} on the PATH"


@pytest.fixture(scope="session")
def video(tmp_path_factory: pytest.TempPathFactory) -> Callable[..., Path]:
    """`video(name, **options of write_video)`: the file, made one time for each name. A test does not change it."""
    folder, made = tmp_path_factory.mktemp("videos"), {}

    def get(name: str, **options: object) -> Path:
        if name not in made:
            made[name] = options, write_video(folder / name, **options)
        assert made[name][0] == options, f"{name} has two meanings"
        return made[name][1]

    return get


@pytest.fixture(scope="session")
def golden(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folder `recording-files/golden` of skellyspecs at the pinned commit.

    It comes from `SKELLYSPECS_DIR` or from a checkout beside the SDK. An edit in that checkout changes nothing.
    """
    pin = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["skellyspecs"]["commit"]
    source = os.environ.get("SKELLYSPECS_DIR") or PACKAGE.parents[2] / "skellyspecs"
    done = subprocess.run(["git", "-C", str(source), "archive", "--format=tar", pin, "recording-files/golden"], capture_output=True, check=False)
    if done.returncode != 0:
        message = f"no skellyspecs checkout holds {pin}: set SKELLYSPECS_DIR"
        pytest.fail(message, pytrace=False) if os.environ.get("CI") else pytest.skip(message)
    folder = tmp_path_factory.mktemp("skellyspecs")
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        archive.extractall(folder, filter="data")
    return folder / "recording-files" / "golden"
