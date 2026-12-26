"""The golden recordings of skellyspecs at the commit that `pyproject.toml` of this package pins."""

import io
import os
import subprocess
import tarfile
import tomllib
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1]


def golden_folder(target: Path) -> Path:
    """`recording-files/golden`, copied into `target`.

    It comes from `SKELLYSPECS_DIR` or from a checkout beside the SDK. An edit in that checkout changes nothing.
    """
    pin = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["skellyspecs"]["commit"]
    source = os.environ.get("SKELLYSPECS_DIR") or PACKAGE.parents[2] / "skellyspecs"
    done = subprocess.run(["git", "-C", str(source), "archive", "--format=tar", pin, "recording-files/golden"], capture_output=True, check=False)
    if done.returncode != 0:
        message = f"no skellyspecs checkout holds {pin}: set SKELLYSPECS_DIR"
        pytest.fail(message, pytrace=False) if os.environ.get("CI") else pytest.skip(message)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        archive.extractall(target, filter="data")
    return target / "recording-files" / "golden"
