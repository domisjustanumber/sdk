"""The golden recordings of skellyspecs: T-MED-8 of specs/player.md."""

import csv
import json
from pathlib import Path

import numpy as np
import pytest
from videos import opencv_frames

from freemocap_sdk.media import FrameError, open_take

CASES = ["G01/take", "G05/audio_clean_kill", "G05/audio_torn_fragment", "G18/take", "G18/no_block", "G19/take"]


@pytest.mark.parametrize("case", CASES)
def test_med_8_the_reader_result(golden: Path, case: str) -> None:
    """The states, warnings, rows and times that the format gives. A record is: frame, source frame, arrival, sample, player time."""
    folder = json.loads((golden / f"{case}.player.json").read_text(encoding="utf-8"))
    (expected,) = folder["takes"]
    files = [file for file in expected["files"] if file["kind"] == "camera"]
    with open_take(golden / case) as result:
        assert (result.state, result.manifest) == (expected["state"], expected["manifest"])
        assert {*expected["warnings"], *folder["folder_warnings"]} <= set(result.warnings)
        assert [camera.name for camera in result.cameras] == [file["name"] for file in files]
        for camera, file in zip(result.cameras, files, strict=True):
            for name in ("state", "reason", "rows", "fit", "torn_bytes"):
                assert getattr(camera, name) == file[name], name
            assert sorted(camera.warnings) == file["warnings"]
            times = [record[4] for record in file["records"]]
            assert camera.frame_count == len(times)
            assert camera.has_time.tolist() == [time is not None for time in times]
            assert camera.times_ns.tolist() == [time or 0 for time in times]
        assert result.frame_count == min(len(file["records"]) for file in files)


@pytest.mark.parametrize("case", ["G01/take", "G18/take", "G18/no_block", "G19/take"])
def test_med_8_the_frames(golden: Path, case: str) -> None:
    """Each frame that is not lost is the picture that OpenCV gives for that block. A lost frame is black."""
    with open_take(golden / case) as result:
        for camera in result.cameras:
            path = golden / case / camera.name
            with path.with_suffix(".csv").open(encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(line for line in file if not line.startswith("#")))
            lost = [bool(int(row["flags"]) & 16) for row in rows]
            assert camera.missing.tolist() == lost
            pictures = iter(opencv_frames(path) if rows[0]["byte_offset"] else [])
            data = path.read_bytes()
            for frame, row in zip(camera.frames(), rows, strict=True):
                assert frame.missing is lost[frame.index]
                if not row["byte_offset"]:
                    assert not frame.bgr().any()
                    with pytest.raises(FrameError):
                        camera.stored(frame.index)
                    continue
                offset, size = int(row["byte_offset"]), int(row["byte_size"])
                assert camera.stored(frame.index) == data[offset : offset + size]
                expected = next(pictures)
                np.testing.assert_array_equal(frame.bgr(), np.zeros_like(expected) if frame.missing else expected)
