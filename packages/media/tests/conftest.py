import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from player_pages import serve  # noqa: F401
from skellyspecs import golden_folder
from videos import write_video
from watchdog import no_endless_wait, pytest_configure  # noqa: F401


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
    return golden_folder(tmp_path_factory.mktemp("skellyspecs"))
