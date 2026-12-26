"""Ordinary video files for the tests. Each frame shows its number (`marks`)."""

import json
import subprocess
from collections.abc import Sequence
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np
from marks import picture

RATE = 30
CLOCK = Fraction(1, 90_000)  # each time of the tests is exact in this unit
# x264 decides nothing by itself: a key frame each 15 frames, and only then
FIXED = {"preset": "veryfast", "x264-params": "scenecut=0:keyint=15:min-keyint=15:bframes=0"}
B_FRAMES = {"preset": "veryfast", "x264-params": "scenecut=0:keyint=15:min-keyint=15:bframes=2:b-adapt=0"}


def write_video(
    path: Path,
    *,
    count: int = 90,
    size: tuple[int, int] = (320, 240),
    codec: str = "libx264",
    pixel_format: str = "yuv420p",
    options: dict[str, str] | None = None,
    times: Sequence[Fraction] | None = None,
    colour: tuple[int, int] | None = None,
    container: dict[str, str] | None = None,
) -> Path:
    """`times` are seconds, one for each frame. `colour` is the range (1 limited, 2 full) and the matrix of H.273."""
    times = times or [Fraction(k, RATE) for k in range(count)]
    with av.open(str(path), "w", options=container or {}) as out:
        stream = out.add_stream(codec, rate=RATE, options=FIXED if options is None and codec == "libx264" else options or {})
        stream.width, stream.height, stream.pix_fmt = *size, pixel_format
        stream.time_base = stream.codec_context.time_base = Fraction(1, RATE) if codec == "mpeg4" else CLOCK
        if colour:
            stream.codec_context.color_range, stream.codec_context.colorspace = colour
        for number, time in enumerate(times):
            frame = av.VideoFrame.from_ndarray(picture(number, *size), "bgr24")
            if colour:
                frame = frame.reformat(format=pixel_format, dst_colorspace=colour[1], dst_color_range=colour[0])
            frame.time_base = stream.codec_context.time_base
            frame.pts = round(time / frame.time_base)
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return path


def ffmpeg(*args: object) -> bytes:
    done = subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], capture_output=True, check=False)
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    return done.stdout


def probe_times(path: Path) -> list[Fraction | None]:
    """The time in seconds of each frame that ffprobe decodes, in display order."""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts:stream=time_base", "-of", "json", str(path)],
        capture_output=True, check=True,
    )
    found = json.loads(done.stdout)
    base = Fraction(found["streams"][0]["time_base"])
    return [frame["pts"] * base if "pts" in frame else None for frame in found["frames"]]


def opencv_frames(path: Path) -> list[np.ndarray]:
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    assert capture.isOpened()
    frames = []
    while (got := capture.read())[0]:
        frames.append(got[1])
    capture.release()
    return frames
