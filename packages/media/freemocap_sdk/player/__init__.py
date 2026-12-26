"""The player server: it gives the page the stored frames of a recording.

Only the interface exists. `specs/player.md` section 4 gives the rules (SRV-1 to SRV-19).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

__all__ = ["PlayerServer", "Source", "SourceFile"]


@dataclass
class SourceFile:
    """A video file that is not an own recording. Its time on the time line is `offset_ns + time * speed`."""

    path: Path
    label: str
    offset_ns: int = 0
    speed: float = 1.0


@dataclass
class Source:
    """What a recording ID means: a take folder, a v1 folder, or a list of video files in the order of the tiles."""

    name: str
    folder: Path | None = None
    files: Sequence[SourceFile] = ()


class PlayerServer:
    """A server with its own port and threads, inside the program of the app. `url` is its address.

    `resolve(recording_id)` gives the recording, or `None` for an unknown ID. The server calls it on one of its own threads,
    one time for each recording until `release`.
    """

    url: str

    def __init__(
        self,
        resolve: Callable[[str], Source | None],
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        allowed_origins: Sequence[str] = (),
        allowed_hosts: Sequence[str] | None = None,
    ) -> None:
        """Port 0 takes a free port. `allowed_hosts=None` lets only this computer in."""
        raise NotImplementedError

    def release(self, recording_id: str) -> None:
        """Close each file of a recording at once, and forget what `resolve` gave.

        For an app that renames or deletes the folder, or takes the recording back.
        """
        raise NotImplementedError

    def close(self) -> None:
        """Close each file and stop all work."""
        raise NotImplementedError

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
