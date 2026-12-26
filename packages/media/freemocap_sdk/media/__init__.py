"""The decoder of the SDK: each finished video file, for playback and for processing.

Only the interface exists. `specs/player.md` section 3 gives the rules (MED-1 to MED-18).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction
from os import PathLike
from typing import Literal, Self

import numpy as np

__all__ = ["Frame", "FrameError", "OpenError", "Take", "TakeCamera", "VideoFile", "VideoInfo", "open_take"]


class OpenError(Exception):
    """The file or folder cannot be opened. `reason` is a code, for example `not_a_video` or `bad_rotation`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class FrameError(Exception):
    """The frame `index` cannot be decoded. `reason` is a code, for example `damaged` or `bad_metadata`."""

    def __init__(self, index: int, reason: str) -> None:
        super().__init__(f"frame {index}: {reason}")
        self.index = index
        self.reason = reason


@dataclass(frozen=True)
class VideoInfo:
    width: int  # upright
    height: int  # upright
    rotation: int  # clockwise degrees from the stored to the upright picture: 0, 90, 180 or 270
    codec: str  # the FFmpeg name of the decoder, for example `h264`
    pixel_format: str  # the FFmpeg name, for example `yuv420p`
    full_range: bool
    matrix: int  # ITU-T H.273; 2 is unknown
    nominal_rate: Fraction | None


class Frame:
    """One picture. It stays the same, also when the decoder goes on or its file is closed."""

    index: int
    time_ns: int | None
    missing: bool

    def bgr(self) -> np.ndarray:
        raise NotImplementedError

    def rgb(self) -> np.ndarray:
        raise NotImplementedError


class VideoFile:
    """A video file. No file gives `FileNotFoundError`, and a file that cannot be read gives `OpenError`."""

    info: VideoInfo
    frame_count: int
    times_ns: np.ndarray
    has_time: np.ndarray
    strict_times_ns: np.ndarray
    times_known: bool
    key_frames: np.ndarray

    def __init__(self, path: str | PathLike, *, threads: int | None = None) -> None:
        raise NotImplementedError

    def read(self, index: int) -> Frame:
        """An index that is negative or not below `frame_count` gives `IndexError`."""
        raise NotImplementedError

    def frames(self, start: int = 0, stop: int | None = None, *, errors: Literal["raise", "skip"] = "raise") -> Iterator[Frame | None]:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class TakeCamera(VideoFile):
    name: str
    label: str
    tile_label: str
    state: str
    reason: str | None
    warnings: list[str]
    rows: int
    dead_from: int | None
    damaged_at: int | None
    torn_bytes: int
    fit: bool
    missing: np.ndarray

    def stored(self, row: int) -> bytes:
        """The bytes of the block of a row. A row with no block gives `FrameError` with the reason `missing`."""
        raise NotImplementedError


class Take:
    cameras: list[TakeCamera]
    frame_count: int
    frame_times_ns: np.ndarray
    state: str
    manifest: str
    unfinished: bool
    warnings: list[str]

    def close(self) -> None:
        raise NotImplementedError

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def open_take(folder: str | PathLike) -> Take:
    """No folder gives `FileNotFoundError`. A folder with no camera timing file gives `OpenError` with `not_a_take`."""
    raise NotImplementedError
