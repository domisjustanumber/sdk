"""Speed and memory against OpenCV: T-MED-10 and T-MED-11 of specs/player.md.

Run by hand on a quiet computer: `uv run pytest -m bench -s`. It takes about 10 minutes.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
import takes
from videos import FIXED, write_video

pytestmark = pytest.mark.bench
FULL_HD, FRAMES, LONG = (1920, 1080), 150, 2000
KINDS = ["h264", "hevc", "jpeg_recording", "h264_recording"]


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Callable[..., Path]:
    """One video of 1920x1080, or a take with one camera. A test opens it many times at the same time."""
    folder, made = tmp_path_factory.mktemp("bench"), {}

    def get(kind: str, frames: int = FRAMES) -> Path:
        path = folder / f"{kind}_{frames}"
        if path in made:
            return made[path]
        if kind.endswith("recording"):
            plan = takes.take(1, frames)
            cam = plan.cameras[0]
            cam.size, cam.form = FULL_HD, "jpeg" if kind.startswith("jpeg") else "group"
            if cam.form == "jpeg":
                for k, row in enumerate(cam.rows):
                    row.payload = takes.jpeg(k % FRAMES, FULL_HD)
            takes.write(path, plan)
        elif kind == "hevc":
            path = write_video(path.with_suffix(".mkv"), count=frames, size=FULL_HD, codec="libx265",
                               options={"preset": "ultrafast", "x265-params": "log-level=none:keyint=30"})
        else:
            path = write_video(path.with_suffix(".mkv"), count=frames, size=FULL_HD, options=FIXED)
        return made.setdefault(folder / f"{kind}_{frames}", path)

    return get


def run(library: str, task: str, path: Path, count: int = 1, *, passes: int = 2, frames: int = FRAMES) -> dict:
    command = [sys.executable, str(Path(__file__).with_name("worker.py")), library, task, str(passes), str(frames), *[str(path)] * count]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


@pytest.mark.parametrize("count", [1, 6, 12])
@pytest.mark.parametrize("kind", KINDS)
def test_med_10_speed(source: Callable, kind: str, count: int) -> None:
    """The best of 3 runs of each, in turns."""
    path = source(kind)
    runs = [(run("opencv", "read", path, count), run("sdk", "read", path, count)) for _ in range(3)]
    fps = [2 * FRAMES * count / min(pair[n]["seconds"] for pair in runs) for n in (0, 1)]
    threads = max(pair[1]["threads"] for pair in runs)
    print(f"\n{kind} x{count}: OpenCV {fps[0]:.0f} fps, SDK {fps[1]:.0f} fps with {threads} threads")
    assert fps[1] >= fps[0]
    # Two pools (decode, colour conversion), and a file that opens first finds a free processor.
    assert threads <= 4 * os.cpu_count(), "the open files share the processor"


@pytest.mark.parametrize("kind", ["h264", "jpeg_recording"])
def test_med_11_memory(source: Callable, kind: str) -> None:
    path = source(kind, LONG)
    peak = [run(library, "read", path, 12, passes=1, frames=LONG)["peak"] / 2**20 for library in ("opencv", "sdk")]
    print(f"\n{kind}, 12 files of {LONG} frames: OpenCV {peak[0]:.0f} MB, SDK {peak[1]:.0f} MB")
    assert peak[1] <= 1.5 * peak[0]


@pytest.mark.parametrize("kind", ["h264", "h264_recording"])
def test_med_11_open_and_close(source: Callable, kind: str) -> None:
    result = run("sdk", "reopen", source(kind))
    memory, threads = result["memory"], result["threads"]
    warm, end = max(memory[90:100]), memory[-1]
    print(f"\n{kind}: after 100 opens {warm / 2**20:.0f} MB, after 1000 {end / 2**20:.0f} MB, {threads[-1]} threads")
    assert end - warm <= max(0.05 * warm, 20 * 2**20)
    assert threads[-1] <= max(threads[90:100]) + 20, "a thread that stays after each close would give 900"
