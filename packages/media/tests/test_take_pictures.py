"""The pictures of our own recordings: T-MED-1, T-MED-5 and T-MED-7 of specs/player.md for the three forms."""

import random
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
import takes
from marks import read_number
from takes import Plan, lose, take, write
from videos import opencv_frames

from freemocap_sdk.media import FrameError, Take, open_take

FORMS = ["jpeg", "intra", "group"]


@pytest.fixture
def opened(tmp_path: Path) -> Iterator[Callable[[Plan], Take]]:
    results = []

    def get(plan: Plan) -> Take:
        write(tmp_path / str(len(results)), plan)
        results.append(open_take(tmp_path / str(len(results))))
        return results[-1]

    yield get
    for result in results:
        result.close()


Open = Callable[[Plan], Take]


def in_form(form: str, plan: Plan) -> Plan:
    for cam in plan.cameras:
        cam.form = form
    return plan


@pytest.mark.parametrize("form", FORMS)
def test_each_row_shows_its_own_picture(tmp_path: Path, form: str) -> None:
    built = write(tmp_path / "take", in_form(form, take(2, 60)))
    with open_take(tmp_path / "take") as result:
        for index, camera in enumerate(result.cameras):
            assert camera.info.codec == ("mjpeg" if form == "jpeg" else "h264")
            assert np.flatnonzero(camera.key_frames).tolist() == list(range(0, 60, 15 if form == "group" else 1))
            for k, (frame, expected) in enumerate(zip(camera.frames(), opencv_frames(built[index].video), strict=True)):
                image = frame.bgr()
                assert (frame.index, frame.missing, frame.time_ns) == (k, False, camera.times_ns[k])
                assert read_number(image) == 256 * index + k
                np.testing.assert_array_equal(image, expected, err_msg=f"row {k}")
            for k in random.Random(7).choices(range(60), k=100):
                assert read_number(camera.read(k).bgr()) == 256 * index + k


@pytest.mark.parametrize("form", FORMS)
def test_med_7_lost_frames(opened: Open, form: str) -> None:
    """Rows 0, 10 and 40 to 59 are lost. Row 11 of the 15-frame form needs the placeholder of row 10."""
    camera = opened(in_form(form, takes.missing_rows())).cameras[1]
    lost = {0, 10, *range(40, 60)}
    shown = {}
    for frame in camera.frames():
        shown[frame.index] = read_number(frame.bgr())
        np.testing.assert_array_equal(frame.rgb(), frame.bgr()[..., ::-1])
        assert frame.missing is (frame.index in lost)
        assert frame.missing is bool(camera.missing[frame.index])
        if frame.missing:
            assert frame.bgr().shape == (120, 160, 3)
            assert not frame.bgr().any(), "a lost frame is black"
        assert frame.time_ns == (None if frame.index == 0 else camera.times_ns[frame.index])
    assert shown == {k: None if k in lost else 256 + k for k in range(120)}
    for k in (11, 10, 59, 60, 14, 0, 1):
        frame = camera.read(k)
        assert (frame.missing, read_number(frame.bgr())) == (k in lost, shown[k])


@pytest.mark.parametrize("form", FORMS)
def test_med_7_rows_with_no_block(opened: Open, form: str) -> None:
    plan = takes.dead_short()
    plan.cameras[3].form = form
    camera = opened(plan).cameras[3]
    frames = list(camera.frames())
    assert [frame.missing for frame in frames] == [k >= 80 for k in range(120)]
    assert [read_number(frame.bgr()) for frame in frames] == [3 * 256 + k if k < 80 else None for k in range(120)]
    assert not camera.read(100).bgr().any()
    assert read_number(camera.read(79).bgr()) == 3 * 256 + 79


@pytest.mark.parametrize("form", FORMS)
def test_rotation_of_the_recording(opened: Open, form: str) -> None:
    """MED-4: `display_rotation` turns the picture with the clock."""
    plan = in_form(form, take(4, 10))
    for cam in plan.cameras:
        cam.rotation = 90 * cam.index
        lose(cam, 5, 5, times=True)
    plain = in_form(form, take(4, 10))
    for cam in plain.cameras:
        lose(cam, 5, 5, times=True)
    for turn, turned, straight in zip((0, 90, 180, 270), opened(plan).cameras, opened(plain).cameras, strict=True):
        assert turned.info.rotation == turn
        assert (turned.info.width, turned.info.height) == ((160, 120) if turn % 180 == 0 else (120, 160))
        for a, b in zip(turned.frames(), straight.frames(), strict=True):
            np.testing.assert_array_equal(a.bgr(), np.rot90(b.bgr(), -turn // 90))
            np.testing.assert_array_equal(a.rgb(), a.bgr()[..., ::-1])


def test_an_orientation_mark_in_the_jpeg_is_ignored(opened: Open) -> None:
    """SFF-738: EXIF orientation 6, bytes after the end, and no APP0."""
    exif = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0\x06\0\0\0\0\0\0"
    plan = take(2, 10)
    for k, row in enumerate(plan.cameras[1].rows):
        data = takes.jpeg(256 + k)
        row.payload = data[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + data[2:] + bytes(1024)
    camera = opened(plan).cameras[1]
    assert (camera.info.width, camera.info.height) == (160, 120)
    assert [read_number(frame.bgr()) for frame in camera.frames()] == [256 + k for k in range(10)]


def test_a_jpeg_with_no_huffman_tables(opened: Open) -> None:
    """SFF-738: some cameras leave out the standard tables."""
    plan = take(1, 5)
    for k, row in enumerate(plan.cameras[0].rows):
        data = takes.jpeg(k)
        while (at := data.find(b"\xff\xc4")) >= 0:
            data = data[:at] + data[at + 2 + int.from_bytes(data[at + 2 : at + 4], "big") :]
        row.payload = data
    assert [read_number(frame.bgr()) for frame in opened(plan).cameras[0].frames()] == list(range(5))


@pytest.mark.parametrize("form", ["intra", "group"])
def test_colour_comes_from_the_track_when_the_stream_is_silent(opened: Open, form: str) -> None:
    """SFF-914. The stream of x264 signals no range and no matrix here, as a camera can."""
    plan = in_form(form, take(4, 2))
    signals = [(1, 5), (2, 5), (1, 1), (2, 1)]
    for cam, colour in zip(plan.cameras, signals, strict=True):
        cam.colour, cam.index = colour, 0
    cameras = opened(plan).cameras
    assert [camera.info.full_range for camera in cameras] == [False, True, False, True]
    pictures = [camera.read(0).bgr().astype(float) for camera in cameras]
    for camera, image in zip(cameras, pictures, strict=True):
        np.testing.assert_array_equal(camera.read(0).rgb(), image[..., ::-1])
    # the bar of bit 0 is grey 25 in the full range: luma 25
    grey = [image[18:27, 14:19].mean() for image in pictures]
    np.testing.assert_allclose(grey, [(25 - 16) * 255 / 219, 25, (25 - 16) * 255 / 219, 25], atol=4)
    # the red quarter keeps its colour only with the matrix that made it
    made = takes.picture(0, *takes.SIZE)[65:85, 10:70].reshape(-1, 3).mean(0)
    assert np.abs(pictures[1][65:85, 10:70].reshape(-1, 3).mean(0) - made).max() < 4
    assert np.abs(pictures[3][65:85, 10:70].reshape(-1, 3).mean(0) - made).max() > 6


def test_med_18_a_decoder_that_holds_pictures_back(opened: Open) -> None:
    """The stream allows B-frames and has none, so FFmpeg gives each picture one or more frames late."""
    plan = in_form("group", take(1, 40))
    plan.cameras[0].hold = True
    camera = opened(plan).cameras[0]
    assert [read_number(frame.bgr()) for frame in camera.frames()] == list(range(40))
    for k in (39, 0, 14, 15, 22):
        assert read_number(camera.read(k).bgr()) == k


@pytest.mark.parametrize("form", ["intra", "group"])
def test_med_6_damaged_h264_frame(opened: Open, form: str) -> None:
    plan = in_form(form, take(1, 60))
    good = takes.payloads(plan.cameras[0])[0][20]
    plan.cameras[0].rows[20].payload = good[:5] + b"\xff" * (len(good) - 5)
    camera = opened(plan).cameras[0]
    lost = range(20, 21 if form == "intra" else 30)
    assert [frame and read_number(frame.bgr()) for frame in camera.frames(errors="skip")] == [None if k in lost else k for k in range(60)]
    for k in (19, 20, lost[-1], lost[-1] + 1):
        if k in lost:
            with pytest.raises(FrameError):
                camera.read(k)
        else:
            assert read_number(camera.read(k).bgr()) == k


def test_med_12_close_frees_a_take(tmp_path: Path) -> None:
    write(tmp_path / "take", in_form("group", take(2, 20)))
    result = open_take(tmp_path / "take")
    next(result.cameras[0].frames())
    result.cameras[1].read(5)
    result.close()
    moved = (tmp_path / "take").rename(tmp_path / "moved")
    for path in sorted(moved.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
