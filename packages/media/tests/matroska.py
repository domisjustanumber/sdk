"""A writer of camera files, from the format rules and with no FFmpeg, so that a test can make each defect."""

import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

CLUSTER, CUES, SEGMENT, VOID = 0x1F43B675, 0x1C53BB6B, 0x18538067, 0xEC


@dataclass
class Block:
    payload: bytes
    ms: int
    key: bool = True
    laced: bool = False
    void_before: bool = False  # a Void element before the Cluster and one inside it
    unknown_size: bool = False  # of the Cluster


def element(kind: int, data: bytes, size_length: int = 0, *, unknown: bool = False) -> bytes:
    name = kind.to_bytes((kind.bit_length() + 7) // 8, "big")
    if unknown:
        return name + b"\x01" + b"\xff" * 7 + data
    length = size_length or next(n for n in range(1, 9) if len(data) < 2 ** (7 * n) - 1)
    return name + (len(data) | 1 << 7 * length).to_bytes(length, "big") + data


def number(kind: int, value: int, size_length: int = 0) -> bytes:
    return element(kind, value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big"), size_length)


def write_mkv(
    blocks: Sequence[Block],
    *,
    size: tuple[int, int],
    rate: Fraction,
    codec: str = "V_MJPEG",
    private: bytes = b"",
    colour: tuple[int, int] | None = None,  # Range and MatrixCoefficients
    live: bool = False,  # the form of a file that is still written, or whose writer was killed
    size_length: int = 0,  # of each element size; 0 is the shortest
    wide_track: bool = False,  # a track number of 2 bytes in each block
) -> tuple[bytes, list[tuple[int, int]]]:
    """The file, and the byte offset and size of the payload of each block."""

    def part(kind: int, data: bytes) -> bytes:
        return element(kind, data, size_length)

    head = part(0x1A45DFA3, b"".join((
        number(0x4286, 1), number(0x42F7, 1), number(0x42F2, 4), number(0x42F3, 8),
        element(0x4282, b"matroska"), number(0x4287, 4), number(0x4285, 2),
    )))
    video = number(0xB0, size[0]) + number(0xBA, size[1])
    if colour:
        video += element(0x55B0, number(0x55B1, colour[1]) + number(0x55B9, colour[0]))
    track = (
        number(0xD7, 1) + number(0x73C5, 1) + number(0x83, 1) + element(0x86, codec.encode())
        + (element(0x63A2, private) if private else b"") + number(0x23E383, int(10**9 / rate)) + part(0xE0, video)
    )
    info = number(0x2AD7B1, 1_000_000) + element(0x4D80, b"fixture") + element(0x5741, b"fixture")
    body = bytearray(part(0x1549A966, info) + part(0x1654AE6B, part(0xAE, track)))
    ends, clusters = [], []
    for block in blocks:
        inner = number(0xE7, block.ms)
        if block.void_before:
            body += part(VOID, bytes(5))
            inner += part(VOID, bytes(3))
        flags = (0x80 if block.key else 0) | (0x06 if block.laced else 0)
        inner += part(0xA3, (b"\x40\x01" if wide_track else b"\x81") + b"\0\0" + bytes([flags]) + block.payload)
        if live and not block.unknown_size:
            inner = element(0xBF, zlib.crc32(inner).to_bytes(4, "little")) + inner
        clusters.append(len(body))
        body += element(CLUSTER, inner, size_length, unknown=block.unknown_size)
        ends.append(len(body))  # the payload is the last thing in its Cluster
    if not live:
        points = (
            part(0xBB, number(0xB3, block.ms) + part(0xB7, number(0xF7, 1) + number(0xF1, at)))
            for block, at in zip(blocks, clusters, strict=True)
        )
        body += part(CUES, b"".join(points))
    segment = element(SEGMENT, bytes(body), size_length, unknown=live)
    start = len(head) + len(segment) - len(body)
    return head + segment, [(start + end - len(block.payload), len(block.payload)) for block, end in zip(blocks, ends, strict=True)]
