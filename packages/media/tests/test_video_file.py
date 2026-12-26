"""Ordinary video files: T-MED-1 to T-MED-6 and T-MED-12 of specs/player.md."""

import random
import shutil
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest
from marks import read_number
from videos import B_FRAMES, ffmpeg, opencv_frames, probe_times, write_video

from freemocap_sdk.media import FrameError, OpenError, VideoFile

Video = Callable[..., Path]

X265 = "log-level=none:keyint=15:min-keyint=15:scenecut=0"
EIGHT_BIT = {
    "h264.mp4": {},
    "h264_b_frames.mp4": {"options": B_FRAMES},
    "h264_crop.mp4": {"size": (638, 358)},
    "h264_full_range.mp4": {"pixel_format": "yuvj420p", "colour": (2, 5)},
    "h264_bt709.mp4": {"colour": (1, 1)},
    "h264_422.mkv": {"pixel_format": "yuv422p"},
    "h264_444.mkv": {"pixel_format": "yuv444p"},
    "hevc.mp4": {"codec": "libx265", "options": {"preset": "ultrafast", "x265-params": X265}},
    "hevc_crop.mp4": {"codec": "libx265", "size": (318, 238), "options": {"preset": "ultrafast", "x265-params": X265}},
    "mpeg4.mp4": {"codec": "mpeg4", "options": {"g": "15", "b": "2M"}},
    "vp9.webm": {"codec": "libvpx-vp9", "size": (321, 241), "options": {"deadline": "realtime", "cpu-used": "8", "g": "15", "b": "2M"}},
    "av1.mp4": {"codec": "libsvtav1", "options": {"preset": "8", "g": "15", "crf": "12"}},
    "mjpeg.mkv": {"codec": "mjpeg", "pixel_format": "yuvj422p"},
    "mjpeg_odd.mkv": {"codec": "mjpeg", "pixel_format": "yuvj420p", "size": (321, 241)},
}


def numbers(path: Path) -> list[int | None]:
    with VideoFile(path) as file:
        return [read_number(frame.bgr()) for frame in file.frames()]


# ---------------------------------------------------------------- pixels


@pytest.mark.parametrize("name", EIGHT_BIT)
def test_med_1_pixels_equal_opencv(video: Video, name: str) -> None:
    path = video(name, **EIGHT_BIT[name])
    expected = opencv_frames(path)
    assert [read_number(image) for image in expected] == list(range(90)), "the test video shows its numbers"
    with VideoFile(path) as file:
        assert file.frame_count == 90
        assert (file.info.width, file.info.height) == EIGHT_BIT[name].get("size", (320, 240))
        got = 0
        for index, frame in enumerate(file.frames()):
            image = frame.bgr()
            assert (frame.index, frame.missing) == (index, False)
            assert image.dtype == np.uint8
            np.testing.assert_array_equal(image, expected[index], err_msg=f"frame {index}")
            if index % 30 == 0:
                np.testing.assert_array_equal(frame.rgb(), image[..., ::-1])
            got += 1
        assert got == 90


def test_med_1_info(video: Video) -> None:
    with VideoFile(video("h264_full_range.mp4", **EIGHT_BIT["h264_full_range.mp4"])) as file:
        info = file.info
        assert (info.codec, info.full_range, info.matrix, info.rotation, info.nominal_rate) == ("h264", True, 5, 0, 30)
    with VideoFile(video("h264_bt709.mp4", **EIGHT_BIT["h264_bt709.mp4"])) as file:
        info = file.info
        assert (info.codec, info.pixel_format, info.full_range, info.matrix) == ("h264", "yuv420p", False, 1)
    with VideoFile(video("h264.mp4")) as file:
        assert file.info.matrix == 2, "the file does not say its matrix"


def ten_bit(hdr: bool) -> dict:
    marks = ":hdr10=1:colorprim=bt2020:transfer=smpte2084" if hdr else ""
    params = f"{X265}:range=limited:colormatrix=bt2020nc{marks}"
    return {"codec": "libx265", "pixel_format": "yuv420p10le", "options": {"preset": "ultrafast", "x265-params": params}, "count": 30}


@pytest.mark.parametrize("name", ["h264_10.mp4", "hevc_10.mp4"])
def test_med_2_ten_bit_equals_opencv(video: Video, name: str) -> None:
    path = video(name, **(ten_bit(hdr=False) if name.startswith("hevc") else {"pixel_format": "yuv420p10le", "count": 30}))
    with VideoFile(path) as file:
        for frame, expected in zip(file.frames(), opencv_frames(path), strict=True):
            np.testing.assert_array_equal(frame.bgr(), expected, err_msg=f"frame {frame.index}")


def test_med_2_hdr_marks_change_no_pixel(video: Video) -> None:
    """OpenCV makes a picture with HDR marks brighter. The decoder does not (P17)."""
    plain, marked = video("hevc_10.mp4", **ten_bit(hdr=False)), video("hevc_hdr.mp4", **ten_bit(hdr=True))
    with av.open(str(marked)) as container:
        planes = [np.frombuffer(p, np.uint16).reshape(p.height, -1)[:, : p.width] / 4 for p in next(container.decode(video=0)).planes]
    luma, cb, cr = planes[0][130:170, 10:150].mean(), planes[1][65:85, 5:75].mean() - 128, planes[2][65:85, 5:75].mean() - 128
    # ITU-R BT.2020, limited range
    y, red_blue = (luma - 16) * 255 / 219, 255 / 224
    red, blue = y + 1.4746 * cr * red_blue, y + 1.8814 * cb * red_blue
    green = (y - 0.2627 * red - 0.0593 * blue) / 0.678
    with VideoFile(plain) as a, VideoFile(marked) as b:
        first = b.read(0).bgr()
        np.testing.assert_allclose(first[130:170, 10:150].reshape(-1, 3).mean(0), (blue, green, red), atol=3)
        for one, other in zip(a.frames(), b.frames(), strict=True):
            np.testing.assert_array_equal(one.bgr(), other.bgr(), err_msg=f"frame {one.index}")


# ---------------------------------------------------------------- counts and times


def assert_times(path: Path, *, known: bool = True) -> None:
    """The count and the times of the file are those of the frames that ffprobe decodes."""
    truth = probe_times(path)
    with VideoFile(path) as file:
        assert file.frame_count == len(truth) == len(file.times_ns) == len(file.has_time) == len(file.key_frames)
        assert file.times_ns.dtype == np.int64
        assert file.has_time.all()
        assert file.times_known is known
        if known:
            np.testing.assert_allclose(file.times_ns, [float((t - truth[0]) * 10**9) for t in truth], atol=1, rtol=0)
            np.testing.assert_array_equal(file.strict_times_ns, file.times_ns)
        else:
            step = 1 / file.info.nominal_rate
            np.testing.assert_allclose(file.times_ns, [float(k * step * 10**9) for k in range(len(truth))], atol=1, rtol=0)
        assert (np.diff(file.strict_times_ns) > 0).all()
        frames = list(file.frames())
        assert [frame.time_ns for frame in frames] == file.times_ns.tolist()
        assert all(isinstance(frame.time_ns, int) for frame in frames)


def test_med_3_plain_and_b_frames(video: Video) -> None:
    assert_times(video("h264.mp4"))
    assert_times(video("h264_b_frames.mp4", options=B_FRAMES))
    with VideoFile(video("h264_b_frames.mp4", options=B_FRAMES)) as file:
        assert np.flatnonzero(file.key_frames).tolist() == [0, 15, 30, 45, 60, 75]


def test_med_3_late_start(video: Video) -> None:
    """OpenCV counts 105 frames in this file."""
    path = video("late.mkv", times=[Fraction(1, 2) + Fraction(k, 30) for k in range(90)])
    assert_times(path)
    with VideoFile(path) as file:
        assert file.frame_count == 90
        assert file.times_ns[0] == 0


@pytest.mark.parametrize("name", ["variable.mp4", "variable.mkv"])
def test_med_3_variable_rate(video: Video, name: str) -> None:
    pause = [Fraction(k, 30) + (Fraction(5) if k >= 40 else 0) + Fraction(k % 3, 200) for k in range(90)]
    path = video(name, times=pause, options=B_FRAMES)
    assert_times(path)
    with VideoFile(path) as file:
        assert file.times_ns[40] - file.times_ns[39] > 5 * 10**9


def test_med_3_edit_list(video: Video, tmp_path: Path) -> None:
    """A phone that trims a video without a new encode keeps frames that no player shows."""
    path = tmp_path / "trimmed.mp4"
    ffmpeg("-ss", "0.7", "-i", video("h264_b_frames.mp4", options=B_FRAMES), "-c", "copy", path)
    with av.open(str(path)) as container:
        assert sum(packet.is_discard for packet in container.demux(video=0)) > 0, "the file holds hidden frames"
    assert_times(path)
    first = read_number(opencv_frames(path)[0])
    assert numbers(path) == list(range(first, 90))


def test_med_3_no_times(video: Video, tmp_path: Path) -> None:
    path = tmp_path / "raw.h264"
    ffmpeg("-i", video("h264.mp4"), "-c", "copy", path)
    assert probe_times(path) == [None] * 90, "the file holds no time"
    assert_times(path, known=False)
    assert numbers(path) == list(range(90))


def test_med_3_equal_times(tmp_path: Path) -> None:
    from matroska import Block, write_mkv
    from takes import jpeg

    blocks = [Block(jpeg(k), ms=33 * (k - k % 2)) for k in range(20)]
    path = tmp_path / "equal.mkv"
    path.write_bytes(write_mkv(blocks, size=(160, 120), rate=Fraction(30))[0])
    truth = probe_times(path)
    assert len(truth) == 20
    assert truth[0] == truth[1]
    assert_times(path, known=False)
    with VideoFile(path) as file:
        assert file.info.nominal_rate == 30
    assert numbers(path) == list(range(20))


# ---------------------------------------------------------------- rotation


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_med_4_turned_phone_video(video: Video, tmp_path: Path, turn: int) -> None:
    path, source = tmp_path / "phone.mp4", video("h264.mp4")
    ffmpeg("-display_rotation", -turn, "-i", source, "-c", "copy", path)  # FFmpeg counts against the clock
    plain, expected = opencv_frames(source), opencv_frames(path)
    with VideoFile(path) as file:
        assert file.info.rotation == turn
        assert (file.info.width, file.info.height) == ((320, 240) if turn == 180 else (240, 320))
        for index, frame in enumerate(file.frames()):
            np.testing.assert_array_equal(frame.bgr(), np.rot90(plain[index], -turn // 90), err_msg=f"frame {index}")
            np.testing.assert_array_equal(frame.bgr(), expected[index], err_msg=f"frame {index}")
            np.testing.assert_array_equal(frame.rgb(), frame.bgr()[..., ::-1])
        np.testing.assert_array_equal(file.read(7).bgr(), expected[7])


def test_med_4_other_angle_is_refused(video: Video, tmp_path: Path) -> None:
    path = tmp_path / "tilted.mp4"
    ffmpeg("-display_rotation", 45, "-i", video("h264.mp4"), "-c", "copy", path)
    with pytest.raises(OpenError) as error:
        VideoFile(path)
    assert error.value.reason == "bad_rotation"


# ---------------------------------------------------------------- jumps

JUMPS = {
    "h264_b_frames.mp4": {"options": B_FRAMES},
    # Key frames that later frames go before: a decoder that starts at such a frame loses the frames before it.
    "h264_open_group.mp4": {"options": {"preset": "veryfast", "x264-params": "scenecut=0:keyint=15:min-keyint=1:bframes=2:b-adapt=0:open-gop=1"}},
    "hevc_open_group.mp4": {"codec": "libx265", "options": {"preset": "ultrafast", "x265-params": "log-level=none:keyint=15:min-keyint=1:bframes=3:open-gop=1"}},
    "late_b_frames.mkv": {"options": B_FRAMES, "times": [Fraction(1, 2) + Fraction(k, 30) + Fraction(k % 3, 200) for k in range(90)]},
    "mpeg4.mp4": EIGHT_BIT["mpeg4.mp4"],
    "vp9.webm": EIGHT_BIT["vp9.webm"],
    "mjpeg.mkv": EIGHT_BIT["mjpeg.mkv"],
}


@pytest.mark.parametrize("name", JUMPS)
def test_med_5_jumps(video: Video, name: str) -> None:
    with VideoFile(video(name, **JUMPS[name])) as file:
        in_order = [frame.bgr() for frame in file.frames()]
        assert [read_number(image) for image in in_order] == list(range(90))
        keys = np.flatnonzero(file.key_frames).tolist()
        assert keys[0] == 0
        assert len(keys) >= 5
        near_keys = [k + step for k in keys for step in (-1, 0, 1) if 0 <= k + step < 90]
        order = [*near_keys, *range(89, -1, -1), *random.Random(5).choices(range(90), k=500)]
        for index in order:
            frame = file.read(index)
            assert frame.index == index
            assert (frame.bgr() == in_order[index]).all(), f"read({index}) differs from frames()"


def test_med_5_parts_and_mixed_calls(video: Video) -> None:
    with VideoFile(video("h264_b_frames.mp4", options=B_FRAMES)) as file:
        assert [read_number(frame.bgr()) for frame in file.frames(22, 51)] == list(range(22, 51))
        assert [read_number(frame.bgr()) for frame in file.frames(80)] == list(range(80, 90))
        assert list(file.frames(30, 30)) == []
        # a jump while a loop runs, and two loops at the same time
        slow, fast = file.frames(), file.frames(40)
        seen = []
        for _ in range(20):
            seen.append((read_number(next(slow).bgr()), read_number(next(fast).bgr()), read_number(file.read(3).bgr())))
        assert seen == [(k, 40 + k, 3) for k in range(20)]


def test_med_5_a_frame_stays_the_same(video: Video) -> None:
    """A program can keep a frame while the decoder goes on, and after the file is closed."""
    with VideoFile(video("h264_b_frames.mp4", options=B_FRAMES)) as file:
        kept = list(file.frames(0, 40))
        file.read(80)
    assert [read_number(frame.bgr()) for frame in kept] == list(range(40))


def test_med_5_loops_that_stop_early(video: Video) -> None:
    """The threads of the decoder still work when the loop stops. PyAV can wait for ever when it frees such a decoder."""
    path = video("h264_b_frames.mp4", options=B_FRAMES)
    for count in range(1, 41):
        with VideoFile(path, threads=8) as file:
            for frame in file.frames():
                if frame.index == count:
                    break
            assert read_number(file.read(count).bgr()) == count


@pytest.mark.parametrize("index", [-1, 90, 10**9])
def test_med_5_no_such_frame(video: Video, index: int) -> None:
    with VideoFile(video("h264.mp4")) as file, pytest.raises(IndexError):
        file.read(index)


# ---------------------------------------------------------------- damage


@pytest.mark.parametrize("name", ["cut.mkv", "cut.mp4"])
def test_med_6_cut_file(tmp_path: Path, name: str) -> None:
    """The index of the MP4 file is at the start, so it still names all 90 frames after each cut."""
    whole = write_video(tmp_path / name, container={"movflags": "faststart"} if name.endswith("mp4") else None)
    data = whole.read_bytes()
    with av.open(str(whole)) as container:
        packets = [bytes(packet) for packet in container.demux(video=0) if packet.size]
    ends = [data.index(packet) + len(packet) for packet in packets]
    start = ends[0] - len(packets[0])
    for part in range(20):
        cut = start + (len(data) - start) * part // 20
        path = tmp_path / f"{part}_{name}"
        path.write_bytes(data[:cut])
        complete = sum(end <= cut for end in ends)
        try:
            file = VideoFile(path)
        except OpenError:
            assert complete == 0, f"cut at {cut}: {complete} frames are complete"
            continue
        with file:
            # the frame at the cut can count or not
            assert complete <= file.frame_count <= complete + 1
            shown = [read_number(frame.bgr()) if frame else None for frame in file.frames(errors="skip")]
            assert len(shown) == file.frame_count
            assert shown[:complete] == list(range(complete)), f"cut at {cut}"
            for index in {complete - 1, complete // 2} if complete else ():
                assert read_number(file.read(index).bgr()) == index


def damaged(source: Path, target: Path, index: int) -> Path:
    """A copy with other bytes in frame `index`, in a file with no B-frames. FFmpeg reports it one time."""
    with av.open(str(source)) as container:
        payload = [bytes(packet) for packet in container.demux(video=0) if packet.size][index]
    data = source.read_bytes()
    at = data.index(payload)
    target.write_bytes(data[: at + 5] + b"\xff" * (len(payload) - 5) + data[at + len(payload) :])
    return target


@pytest.mark.parametrize("name", ["h264.mkv", "h264.mp4"])
def test_med_6_damaged_frame(video: Video, tmp_path: Path, name: str) -> None:
    path = damaged(video(name), tmp_path / name, 20)
    lost = range(20, 30)  # the next key frame is 30
    with VideoFile(path) as file:
        assert file.frame_count == 90
        for index in (19, 20, 24, 29, 30, 21, 15, 89):
            if index in lost:
                with pytest.raises(FrameError) as error:
                    file.read(index)
                assert error.value.index == index
            else:
                assert read_number(file.read(index).bgr()) == index
        shown = [read_number(frame.bgr()) if frame else None for frame in file.frames(errors="skip")]
        assert shown == [None if k in lost else k for k in range(90)]
        shown = []
        with pytest.raises(FrameError) as error:
            for frame in file.frames():
                shown.append(read_number(frame.bgr()))
        assert (error.value.index, shown) == (20, list(range(20)))
        # a loop that starts after the damage does not know the frame that it needs
        shown = [read_number(frame.bgr()) if frame else None for frame in file.frames(25, 32, errors="skip")]
        assert shown == [None] * 5 + [30, 31]


@pytest.mark.parametrize("content", [b"", b"not a video", b"\x1a\x45\xdf\xa3" + bytes(5000)])
def test_med_6_not_a_video(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "file.mkv"
    path.write_bytes(content)
    with pytest.raises(OpenError) as error:
        VideoFile(path)
    assert error.value.reason == "not_a_video"
    path.unlink()  # the refused file is not held open


def test_med_6_no_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        VideoFile(tmp_path / "none.mp4")


# ---------------------------------------------------------------- the end


@pytest.mark.parametrize("use", ["nothing", "read", "part of a loop", "frame kept"])
def test_med_12_close_frees_the_file(video: Video, tmp_path: Path, use: str) -> None:
    path = Path(shutil.copy(video("h264.mp4"), tmp_path / "used.mp4"))
    file = VideoFile(path)
    loop = file.frames()
    kept = None
    if use == "read":
        file.read(50)
    elif use == "part of a loop":
        next(loop)
    elif use == "frame kept":
        kept = next(loop)
    file.close()
    file.close()  # a second close does nothing
    moved = path.rename(tmp_path / "moved.mp4")
    moved.unlink()
    if kept:
        assert read_number(kept.bgr()) == 0
