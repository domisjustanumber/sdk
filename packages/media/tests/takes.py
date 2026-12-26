"""Made recordings of the skellyspecs format. A `Plan` is plain data: a test changes it, then `write` makes the folder.

It follows `recording-files/SPEC.md` of skellyspecs and uses no code of a recorder. Camera i shows the number
256 * i + k in row k, so a test sees the camera and the row in each picture.
"""

import json
import zlib
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import cache
from pathlib import Path
from typing import Literal

import av
from av.video.frame import PictureType
from marks import picture
from matroska import Block, write_mkv

MEDIA = "synchronized_videos"
SIZE = (160, 120)
STEP = 33_333_333  # ns between two frames at 30 per second
GAP, ENCODE_SKIP, MISSING, KEY = 1, 4, 16, 256
UUID, OTHER_UUID = "6f1c2c1e1d7e4c479a3e2f2b3c4d5e6f", "9a3e2f2b3c4d4e6faf1c2c1e1d7e4c47"
COLUMNS = ["frame", "source_frame_number", "arrival_ns", "sample_ns", "flags", "byte_offset", "byte_size", "crc32"]
# x264 with one coded picture for each frame, in order
ENCODER = {"preset": "ultrafast", "tune": "zerolatency", "qp": "16"}


@cache
def jpeg(number: int | None, size: tuple[int, int] = SIZE) -> bytes:
    context = av.CodecContext.create("mjpeg", "w")
    context.width, context.height, context.pix_fmt = *size, "yuvj422p"
    context.time_base, context.options = Fraction(1, 30), {"qmin": "2", "qmax": "2", "huffman": "default"}
    frame = av.VideoFrame.from_ndarray(picture(number, *size), "bgr24").reformat(format="yuvj422p", dst_color_range="JPEG")
    frame.pts = 0
    return b"".join(bytes(packet) for packet in [*context.encode(frame), *context.encode(None)])


@cache
def h264(numbers: tuple[int | None, ...], group: int, size: tuple[int, int], *, hold: bool) -> tuple[tuple[bytes, ...], bytes]:
    """The block payload of each frame, and `CodecPrivate`. `None` is a black picture: the placeholder of a lost frame.

    `hold`: the stream allows B-frames and has none, so a decoder gives each picture late.
    """
    context = av.CodecContext.create("libx264", "w")
    context.width, context.height, context.pix_fmt = *size, "yuv420p"
    context.time_base, context.framerate = Fraction(1, 30), Fraction(30)
    context.options = ENCODER | {"x264-params": f"keyint={group}:min-keyint={group}:scenecut=0:bframes={2 * hold}:b-adapt=0"}
    packets = []
    for position, number in enumerate(numbers):
        frame = av.VideoFrame.from_ndarray(picture(number, *size), "bgr24").reformat(format="yuv420p", dst_colorspace=5, dst_color_range=2)
        frame.pts, frame.time_base = position, Fraction(1, 30)
        if hold:
            frame.pict_type = PictureType.P if position % group else PictureType.I
        packets += context.encode(frame)
    packets += context.encode(None)
    frames = [[unit.rstrip(b"\0") for unit in bytes(p).replace(b"\0\0\0\1", b"\0\0\1").split(b"\0\0\1")[1:]] for p in packets]
    sps, pps = (next(unit for unit in frames[0] if unit[0] & 31 == kind) for kind in (7, 8))
    private = b"\1" + sps[1:4] + b"\xff\xe1" + len(sps).to_bytes(2, "big") + sps + b"\1" + len(pps).to_bytes(2, "big") + pps
    return tuple(b"".join(len(unit).to_bytes(4, "big") + unit for unit in frame) for frame in frames), private


@dataclass
class Row:
    kind: Literal["real", "missing", "no_block"] = "real"
    source: int | None = None
    arrival: int | None = None
    flags: int = 0  # `missing` and `key` are added
    fields: dict[str, str] = field(default_factory=dict)  # other text in the row
    bad_crc: bool = False
    payload: bytes | None = None
    offset_error: int = 0
    laced: bool = False
    void_before: bool = False
    unknown_size: bool = False
    extra_block_after: bool = False


@dataclass
class Fit:
    first: int
    last: int
    t0: int
    period_ps: int


@dataclass
class Camera:
    index: int
    label: str
    key: str
    position: int
    rows: list[Row]
    fit: list[Fit] | None
    form: Literal["jpeg", "intra", "group"] = "jpeg"
    rotation: int = 0
    header: dict[str, str | None] = field(default_factory=dict)  # `None` leaves a key out
    more_header: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=lambda: list(COLUMNS))
    fitter: str = "fixture"
    repaired: bool = False
    end: bool = True
    rows_after_end: int = 0
    torn: str = ""
    live: bool = False
    size_length: int = 0
    wide_track: bool = False
    magic: bool = True
    cut_in_block: int | None = None
    extra_block_at_end: bool = False
    codec: str | None = None  # a wrong CodecID
    colour: tuple[int, int] = (2, 5)
    hold: bool = False  # see `h264`
    size: tuple[int, int] = SIZE
    stem: str | None = None
    no_video: bool = False
    first_line: str | None = None  # in place of the mark line


@dataclass
class Plan:
    cameras: list[Camera]
    recording: str = "fixture_take"
    uuid: str = UUID
    start_ns: int = 123_456_789_000
    group_size: int = 4
    manifest: Literal["finished", "recording", "none", "not_json", "not_manifest", "other_uuid", "major_3", "version_text"] = "finished"
    warnings: list[tuple[str, int, str]] = field(default_factory=list)  # code, camera index, detail
    delete: list[str] = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)
    folders: list[str] = field(default_factory=list)


@dataclass
class Built:
    """What the builder wrote for one camera."""

    video: Path
    timing: Path
    payloads: list[bytes | None]
    places: list[tuple[int, int] | None]


def camera(index: int, rows: int = 120, shift: int = 0) -> Camera:
    key = f"{0xA1B2C3 + index * 0x010101:x}0123456789"
    start = 10_000_000 + shift
    made = [
        Row(source=1000 + k, arrival=start + k * STEP + (index * 7919 + k * 104729) % 2001 - 1000) for k in range(rows)
    ]
    return Camera(index, key[:6], key, index, made, [Fit(0, rows - 1, start, 33_333_333_333)])


def take(cameras: int = 4, rows: int = 120) -> Plan:
    return Plan([camera(i, rows) for i in range(cameras)], group_size=cameras)


def lose(cam: Camera, first: int, last: int, *, times: bool, block: bool = True) -> None:
    """Rows `first` to `last` become `missing`. `times`: they keep their times, as a damaged frame does."""
    for k in range(first, last + 1):
        kind = "missing" if block else "no_block"
        cam.rows[k] = replace(cam.rows[k], kind=kind) if times else Row(kind)


def crc(text: str) -> str:
    return f"{zlib.crc32(text.encode()):08x}"


def payloads(cam: Camera) -> tuple[list[bytes | None], bytes, list[bool]]:
    """The payload of each row, `CodecPrivate`, and the key flag of each row."""
    names = tuple(256 * cam.index + k if row.kind == "real" else None for k, row in enumerate(cam.rows))
    if cam.form == "jpeg":
        made = [row.payload or jpeg(n, cam.size) for n, row in zip(names, cam.rows, strict=True)]
        private, keys = b"", [False] * len(names)
    else:
        group = 1 if cam.form == "intra" else 15
        frames, private = h264(names, group, cam.size, hold=cam.hold)
        made, keys = list(frames), [k % group == 0 for k in range(len(names))]
    chosen = [None if row.kind == "no_block" else row.payload or data for row, data in zip(cam.rows, made, strict=True)]
    return chosen, private, [key and data is not None for key, data in zip(keys, chosen, strict=True)]


def write_camera(folder: Path, plan: Plan, cam: Camera) -> Built:
    chosen, private, keys = payloads(cam)
    blocks: list[Block] = []
    of_row: list[int | None] = []
    for k, (row, data) in enumerate(zip(cam.rows, chosen, strict=True)):
        of_row.append(None if data is None else len(blocks))
        if data is not None:
            ms = round(Fraction(1000 * k, 30))
            blocks.append(Block(data, ms, keys[k] or cam.form == "jpeg", row.laced, row.void_before, row.unknown_size))
            if row.extra_block_after:
                blocks.append(Block(jpeg(4000), ms))
    if cam.extra_block_at_end:
        blocks.append(Block(jpeg(4001), 33 * len(cam.rows)))
    is_h264 = cam.form != "jpeg"
    data, found = write_mkv(
        blocks, size=cam.size, rate=Fraction(30), codec=cam.codec or ("V_MPEG4/ISO/AVC" if is_h264 else "V_MJPEG"), private=private,
        colour=cam.colour if is_h264 else None, live=cam.live, size_length=cam.size_length, wide_track=cam.wide_track,
    )
    if cam.cut_in_block is not None:
        offset, size = found[cam.cut_in_block]
        data = data[: offset + size // 2]
    if not cam.magic:
        data = bytes(4) + data[4:]
    places = [None if i is None else found[i] for i in of_row]

    header = {
        "skellyspecs": "video_timing", "format_version": "2.0.0-alpha.1", "writer": "fixture 1.0.0", "take_uuid": plan.uuid,
        "take_start_host_ns": str(plan.start_ns), "take_start_utc_ns": "1795000000000000000", "utc_offset_min": "0",
        "clock": "windows_qpc", "clock_hz": "", "group_size": str(plan.group_size), "audio_count": "0",
        "group_position": str(cam.position), "camera_key": cam.key, "camera_label": cam.label, "nominal_rate": "30/1",
        "display_rotation": str(cam.rotation),
    } | ({"video_codec": "h264"} if is_h264 else {}) | ({"encoder": "libx264 165 keyint=15"} if cam.form == "group" else {}) | cam.header
    lines = [f"# {key}={value}" for key, value in header.items() if value is not None]
    if cam.first_line is not None:
        lines[0] = cam.first_line
    lines += [*cam.more_header, ",".join(cam.columns)]

    def text(k: int) -> str:
        row, place = cam.rows[k], places[k]
        flags = row.flags | (0 if row.kind == "real" else MISSING) | (KEY if keys[k] else 0)
        values = {
            "frame": k, "source_frame_number": row.source, "arrival_ns": row.arrival, "flags": flags, "future": "x",
            "byte_offset": None if place is None else place[0] + row.offset_error, "byte_size": None if place is None else place[1],
        } | row.fields
        body = ",".join("" if values.get(c) is None else str(values[c]) for c in cam.columns[:-1])
        return f"{body},{crc(body + 'x' if row.bad_crc else body)}"

    before_end = len(cam.rows) - cam.rows_after_end
    lines += [text(k) for k in range(before_end)]
    if cam.fit:
        lines.append(f'# fit fitter={cam.fitter} fitter_version=1.0.0 fitter_params={{"window":5}}')
        lines += [f"# fit_segment pos_first={f.first} pos_last={f.last} t0_ns={f.t0} period_ps={f.period_ps}" for f in cam.fit]
    if cam.repaired:
        lines.append("# repair cut_bytes=0 media_cut_bytes=0 repair_writer=fixture 1.0.0")
    if cam.end:
        lost = sum(row.kind != "real" for row in cam.rows[:before_end])
        lines.append(f"# end rows={before_end} gaps=0 filled=0 missing={lost} encode_skips=0")
    lines += [text(k) for k in range(before_end, len(cam.rows))]

    stem = cam.stem or f"{plan.recording}.{cam.label}"
    video, timing = folder / MEDIA / f"{stem}.mkv", folder / MEDIA / f"{stem}.csv"
    if not cam.no_video:
        video.write_bytes(data)
    timing.write_bytes(("\n".join(lines) + "\n" + cam.torn).encode())
    return Built(video, timing, chosen, places)


def manifest(plan: Plan) -> dict:
    keys = {cam.index: cam.key for cam in plan.cameras}
    stems = [cam.stem or f"{plan.recording}.{cam.label}" for cam in plan.cameras]
    return {
        "skellyspecs": "capture_info" if plan.manifest == "not_manifest" else "recording_manifest",
        "format_version": {"major_3": "3.0.0-alpha.1", "version_text": "2.0"}.get(plan.manifest, "2.0.0-alpha.1"),
        "writer": "fixture 1.0.0", "take_uuid": "f" * 32 if plan.manifest == "other_uuid" else plan.uuid,
        "recording_name": plan.recording, "purpose": "motion_capture", "state": "recording" if plan.manifest == "recording" else "finished",
        "cameras": [
            {"camera_key": cam.key, "camera_label": cam.label, "group_position": cam.position, "video": f"{MEDIA}/{stem}.mkv",
             "timing": f"{MEDIA}/{stem}.csv", "calibration_camera": None}
            for cam, stem in zip(plan.cameras, stems, strict=True)
        ],
        "audio": None, "calibration": None, "files": [],
        "warnings": [{"code": code, "source": "skellycam", "camera_key": keys[index], "detail": detail} for code, index, detail in plan.warnings],
        "privacy": {"fields": ["/recording_name"], "media_shows_people": True},
        "summary": {"take_start_utc": "2026-11-19T12:00:00Z", "duration_s": None, "cameras": [], "audio": None, "calibration": None,
                    "processing_runs": [], "warnings": sorted({code for code, *_ in plan.warnings})},
    }


def write(folder: Path, plan: Plan) -> list[Built]:
    (folder / MEDIA).mkdir(parents=True)
    built = [write_camera(folder, plan, cam) for cam in plan.cameras]
    if plan.manifest != "none":
        text = '{"skellyspecs": "recording_manifest", ' if plan.manifest == "not_json" else json.dumps(manifest(plan), indent=2) + "\n"
        (folder / "recording_manifest.json").write_text(text, encoding="utf-8")
    for name, content in plan.files.items():
        (folder / name).write_bytes(content)
    for name in plan.folders:
        (folder / name).mkdir()
    for name in plan.delete:
        (folder / name).unlink()
    return built


# ---------------------------------------------------------------- references, apart from the product


def player_times(cam: Camera) -> list[int | None]:
    """SFF-781 and SFF-777: the fitted times of a finished file whose fit holds each position, else the arrival times."""
    next_position = 0
    for part in cam.fit or []:
        next_position = part.last + 1 if part.first == next_position else -1
    finished = cam.end and not cam.rows_after_end and not cam.torn
    if not (finished and cam.fit and next_position == len(cam.rows)):
        return [row.arrival for row in cam.rows]
    times: list[int | None] = []
    for k, row in enumerate(cam.rows):
        part = next(part for part in cam.fit if part.first <= k <= part.last)
        first = cam.rows[part.first].source
        steps = k - part.first if row.source is None or first is None else row.source - first
        times.append(None if row.arrival is None else part.t0 + steps * part.period_ps // 1000)
    return times


def group_times(plan: Plan, count: int) -> list[int]:
    """T_k: the latest player time of row k, never lower than that of the row before."""
    times = [player_times(cam) for cam in plan.cameras]
    result: list[int] = []
    for k in range(count):
        here = [cam[k] for cam in times if cam[k] is not None]
        before = result[-1:] or ([] if here else [min(t for cam in times for t in cam if t is not None)])
        result.append(max(here + before))
    return result


def strict(times: list[int | None]) -> list[int | None]:
    """SFF-782: each time is at least 1 ns after the one before it."""
    result, last = [], None
    for time in times:
        if time is not None:
            last = time = time if last is None else max(time, last + 1)
        result.append(time)
    return result


# ---------------------------------------------------------------- the plans that several tests use


def missing_rows() -> Plan:
    plan = take()
    lose(plan.cameras[1], 0, 0, times=False)
    lose(plan.cameras[1], 10, 10, times=True)
    lose(plan.cameras[1], 40, 59, times=True)
    return plan


def short_file(*warnings: tuple[str, int, str]) -> Plan:
    """The video of camera 3 ends after row 79: its process was killed, or a write failed."""
    plan = take()
    cam = plan.cameras[3]
    lose(cam, 80, 119, times=False, block=False)
    cam.repaired, cam.fit, cam.live = True, None, True
    plan.warnings = [("camera_file_short", 3, "blocks=80 rows=120"), *warnings]
    return plan


def dead_short() -> Plan:
    return short_file(("camera_dead", 3, "last_frame=79 reason=hang"))


def unfinished() -> Plan:
    plan = take()
    plan.manifest = "recording"
    for cam in plan.cameras:
        cam.end, cam.live, cam.fit = False, True, None
    plan.cameras[1].cut_in_block = 97
    plan.cameras[2].fit = camera(2).fit  # fit lines in a file with no end: not used
    plan.cameras[3].rows = plan.cameras[3].rows[:110]
    plan.cameras[3].torn = "110,1110,3676"
    return plan


INFO = f"{take().recording}_info.json"


def capture_info(plan: Plan, devices: list[dict | None], **other: object) -> bytes:
    origin = other.pop("key_origin", "provisional")
    configs = {
        cam.key: {"camera_label": cam.label, "user_name": None, "key_origin": origin, "device": device}
        for cam, device in zip(plan.cameras, devices, strict=True) if device
    }
    info = {
        "skellyspecs": "capture_info", "format_version": "2.0.0-alpha.1", "writer": "fixture 1.0.0", "take_uuid": plan.uuid,
        "camera_configs": configs, "audio": None,
    }
    return json.dumps(info | other).encode()


def device(index: object, name: object) -> dict:
    empty = dict.fromkeys(("model", "vendor_id", "product_id", "serial", "port_path", "os_device_id"))
    return empty | {"backend": "media_foundation", "os_index": index, "os_name": name}
