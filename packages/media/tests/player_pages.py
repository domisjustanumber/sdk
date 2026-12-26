"""What the page of the player does, for the tests: it asks a server for a recording and reads the answers."""

import io
from collections.abc import Callable, Iterator
from fractions import Fraction
from pathlib import Path
from typing import Any

import av
import numpy as np
import pytest
from httpx import Client, Response
from marks import read_number

from freemocap_sdk.player import PlayerServer, Source

NEVER_CHANGES = "public, max-age=31536000, immutable"
APP_PAGE = "http://localhost:5176"


class Pages:
    """One server with the recordings `folders`, and a page on the same computer."""

    def __init__(self, folders: dict[str, Path]) -> None:
        self.sources = {key: Source(name=f"Recording {key}", folder=folder) for key, folder in folders.items()}
        self.calls: list[str] = []
        self.player = PlayerServer(self.resolve, allowed_origins=[APP_PAGE])
        self.client = Client(base_url=self.player.url, timeout=30)

    def resolve(self, recording: str) -> Source | None:
        self.calls.append(recording)
        return self.sources.get(recording)

    def close(self) -> None:
        self.client.close()
        self.player.close()

    def ask(self, *parts: object) -> Response:
        return self.client.get("/" + "/".join(map(str, parts)))

    def get(self, *parts: object) -> Response:
        response = self.ask(*parts)
        assert response.status_code == 200, (parts, response.status_code, response.text[:200])
        return response

    def describe(self, recording: str) -> dict[str, Any]:
        return self.get(recording).json()

    def file(self, recording: str, index: int = 0) -> str:
        return f"{recording}/{self.describe(recording)['files'][index]['id']}"

    def refuses(self, *parts: object, status: int = 404, reason: str) -> None:
        response = self.ask(*parts)
        assert (response.status_code, response.json()) == (status, {"reason": reason}), parts
        assert response.headers["cache-control"] == "no-store", "a cache must not keep an error"


@pytest.fixture
def serve() -> Iterator[Callable[..., Pages]]:
    """`serve(name=folder, ...)`: a new server, as after a restart."""
    made: list[Pages] = []

    def start(**folders: Path) -> Pages:
        pages = Pages(folders)
        made.append(pages)
        return pages

    yield start
    for pages in made:
        pages.close()


class Mp4:
    """A segment after its `init.mp4`, as FFmpeg reads them."""

    def __init__(self, init: bytes, segment: bytes = b"") -> None:
        with av.open(io.BytesIO(init + segment)) as container:
            (stream,) = container.streams
            context = stream.codec_context
            self.codec, self.settings = context.name, context.extradata
            self.full_range, self.matrix = int(context.color_range) == 2, int(context.colorspace)
            self.size = context.width, context.height
            packets = [packet for packet in container.demux(stream) if packet.size] if segment else []
            self.pictures = [bytes(packet) for packet in packets]
            self.seconds = [Fraction(packet.pts) * packet.time_base for packet in packets]
        self.frames: list[np.ndarray] = []
        if segment:
            with av.open(io.BytesIO(init + segment)) as container:
                self.frames = [frame.to_ndarray(format="bgr24", interpolation="BICUBIC") for frame in container.decode(video=0)]

    @property
    def numbers(self) -> list[int | None]:
        return [read_number(frame) for frame in self.frames]


def read_jpeg(data: bytes) -> np.ndarray:
    context = av.CodecContext.create("mjpeg", "r")
    packet = av.Packet(len(data))
    packet.update(data)
    (frame,) = [*context.decode(packet), *context.decode(None)]
    return frame.to_ndarray(format="bgr24", interpolation="BICUBIC")
