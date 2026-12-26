"""The answers of the player routes for own recordings: T-SRV-1, 2, 4, 5, 7, 8, 12 and 13 of specs/player.md."""

import csv
import itertools
import json
import random
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import av
import numpy as np
import pytest
import takes
from httpx import Client
from marks import read_number
from player_pages import APP_PAGE, NEVER_CHANGES, Mp4, Pages, read_jpeg
from takes import MEDIA, Plan, lose, take, write

from freemocap_sdk.media import open_take
from freemocap_sdk.player import PlayerServer, Source

Serve = Callable[..., Pages]
GOLDEN = ["G01/take", "G18/take", "G18/no_block", "G19/take"]


def in_form(form: str, plan: Plan) -> Plan:
    for cam in plan.cameras:
        cam.form = form
    return plan


def rows_of(video: Path) -> list[dict[str, str]]:
    with video.with_suffix(".csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(line for line in file if not line.startswith("#")))


# ---------------------------------------------------------------- stored pictures


@pytest.mark.parametrize("case", GOLDEN)
def test_srv_1_stored_jpegs(golden: Path, serve: Serve, case: str) -> None:
    pages = serve(take=golden / case)
    seen = 0
    for file in pages.describe("take")["files"]:
        if file["kind"] != "jpeg":
            continue
        data, rows = (golden / case / file["name"]).read_bytes(), rows_of(golden / case / file["name"])
        for k, row in enumerate(rows):
            address = "take", file["id"], "source/frame", f"{k}.jpg"
            if not row["byte_offset"]:
                pages.refuses(*address, reason="missing")
                continue
            response = pages.get(*address)
            offset = int(row["byte_offset"])
            assert response.content == data[offset : offset + int(row["byte_size"])]
            assert response.headers["content-type"] == "image/jpeg"
            seen += 1
        pages.refuses("take", file["id"], "source/frame", f"{len(rows)}.jpg", reason="out_of_range")
    assert seen


def test_srv_1_a_placeholder_is_a_stored_jpeg(tmp_path: Path, serve: Serve) -> None:
    built = write(tmp_path / "take", takes.missing_rows())
    pages = serve(take=tmp_path / "take")
    assert pages.get(pages.file("take", 1), "source/frame/10.jpg").content == built[1].payloads[10]


# ---------------------------------------------------------------- re-wrap


def odd_times() -> Plan:
    """Equal times, a time that goes back, rows with no time, and a gap of 5 s."""
    plan = take(3, 60)
    for cam in plan.cameras:
        cam.fit = None
    rows = plan.cameras[1].rows
    rows[8].arrival = rows[7].arrival
    rows[20].arrival = rows[18].arrival - 1
    lose(plan.cameras[1], 25, 26, times=False)
    for row in rows[40:]:
        row.arrival += 5 * 10**9
    return plan


@pytest.mark.parametrize("plan", [takes.missing_rows, takes.dead_short, odd_times, takes.unfinished], ids=lambda plan: plan.__name__)
@pytest.mark.parametrize("form", ["intra", "group"])
def test_srv_2_segments_hold_the_stored_pictures(tmp_path: Path, serve: Serve, form: str, plan: Callable[[], Plan]) -> None:
    """SRV-5, SRV-6 and SRV-7. Each segment decodes alone to the frames of its rows."""
    made = in_form(form, plan())
    built = write(tmp_path / "take", made)
    pages = serve(take=tmp_path / "take")
    for cam, camera, file in zip(made.cameras, built, pages.describe("take")["files"], strict=True):
        base = f"take/{file['id']}"
        table = pages.get(base, "table.json").json()
        count = len(table["time"])
        usable = [k for k in range(count) if camera.payloads[k] is not None]
        starts = [k for k in usable if k % (1 if form == "intra" else 15) == 0]
        assert table["segments"] == table["key"] == starts
        init = pages.get(base, "source/init.mp4")
        assert init.headers["content-type"] == "video/mp4"
        for number, (start, stop) in enumerate(itertools.pairwise([*starts, count])):
            rows = [k for k in usable if start <= k < stop]
            if all(cam.rows[k].kind != "real" for k in rows):
                pages.refuses(base, f"source/{number}.m4s", reason="missing")
                continue
            answer = pages.get(base, f"source/{number}.m4s")
            assert answer.headers["content-type"] == "video/mp4"
            segment = Mp4(init.content, answer.content)
            assert segment.pictures == [camera.payloads[k] for k in rows]
            assert [round(second * 30) for second in segment.seconds] == rows
            assert segment.numbers == [256 * cam.index + k if cam.rows[k].kind == "real" else None for k in rows]
        pages.refuses(base, f"source/{len(starts)}.m4s", reason="out_of_range")


def test_srv_2_golden_h264(golden: Path, serve: Serve) -> None:
    """G19: placeholders with their own parameter sets, inside a group and as a key row."""
    pages = serve(take=golden / "G19/take")
    for file in pages.describe("take")["files"][:2]:
        base, path = f"take/{file['id']}", golden / "G19/take" / file["name"]
        with av.open(str(path)) as container:
            expected = [frame.to_ndarray(format="bgr24", interpolation="BICUBIC") for frame in container.decode(video=0)]
        init = pages.get(base, "source/init.mp4").content
        rows = rows_of(path)
        starts = [k for k, row in enumerate(rows) if int(row["flags"]) & takes.KEY]
        for number, (start, stop) in enumerate(itertools.pairwise([*starts, len(rows)])):
            if all(int(row["flags"]) & takes.MISSING for row in rows[start:stop]):
                pages.refuses(base, f"source/{number}.m4s", reason="missing")
                continue
            segment = Mp4(init, pages.get(base, f"source/{number}.m4s").content)
            np.testing.assert_array_equal(segment.frames, expected[start:stop])


def test_srv_2_a_camera_with_no_block(tmp_path: Path, serve: Serve) -> None:
    plan = in_form("group", takes.dead_short())
    lose(plan.cameras[3], 0, 119, times=False, block=False)
    plan.warnings[1] = ("camera_dead", 3, "last_frame=none reason=hang")
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    base = pages.file("take", 3)
    assert pages.get(base, "table.json").json() == {"time": [None] * 120, "missing": list(range(120)), "key": [], "segments": []}
    pages.refuses(base, "source/init.mp4", reason="missing")
    pages.refuses(base, "source/0.m4s", reason="out_of_range")
    pages.refuses(base, "320/frame/0.jpg", reason="missing")


@pytest.mark.parametrize("form", ["intra", "group"])
def test_srv_4_the_start_holds_the_decoder_settings_and_the_colour(tmp_path: Path, serve: Serve, form: str) -> None:
    """The stream itself signals no range and no matrix, as a camera can."""
    plan = in_form(form, take(4, 2))
    colours = [(1, 5), (2, 5), (1, 1), (2, 1)]
    for cam, colour in zip(plan.cameras, colours, strict=True):
        cam.colour = colour
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    for cam, (range_, matrix), file in zip(plan.cameras, colours, pages.describe("take")["files"], strict=True):
        _, private, _ = takes.payloads(cam)
        init = Mp4(pages.get("take", file["id"], "source/init.mp4").content)
        assert (init.codec, init.size, init.settings) == ("h264", takes.SIZE, private)
        assert (init.full_range, init.matrix) == (file["fullRange"], file["matrix"]) == (range_ == 2, matrix)
        assert file["codec"] == f"avc1.{private[1:4].hex()}"


# ---------------------------------------------------------------- the JPEG of a browser with no H.264 decoder


@pytest.mark.parametrize("form", ["intra", "group"])
def test_ply_1_jpegs_of_h264(tmp_path: Path, serve: Serve, form: str) -> None:
    plan = in_form(form, takes.missing_rows())
    plan.cameras[1].rotation = 90
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    base = pages.file("take", 1)
    lost = {0, 10, *range(40, 60)}
    for k in (*random.Random(3).sample(range(120), k=40), 0, 10, 11, 59, 60, 119):
        address = base, f"320/frame/{k}.jpg"
        if k in lost:
            pages.refuses(*address, reason="missing")
        else:
            image = read_jpeg(pages.get(*address).content)
            assert image.shape == (120, 160, 3), "the stored orientation, and not larger than the source"
            assert read_number(image) == 256 + k
    pages.refuses(base, "320/frame/120.jpg", reason="out_of_range")


@pytest.mark.parametrize(
    ("size", "rotation", "widths"),
    [
        ((1000, 562), 0, {320: (320, 178), 640: (640, 358), 960: (960, 538), 1280: (1000, 562)}),
        ((1000, 562), 90, {320: (320, 178), 640: (640, 358), 960: (960, 538), 1280: (1000, 562)}),
        ((320, 240), 0, {320: (320, 240)}),
        ((240, 426), 0, {320: (240, 426)}),
        ((2560, 1440), 0, {320: (320, 180), 640: (640, 360), 960: (960, 540), 1280: (1280, 720), 1920: (1920, 1080)}),
    ],
)
def test_ply_1_sizes(tmp_path: Path, serve: Serve, size: tuple[int, int], rotation: int, widths: dict[int, tuple[int, int]]) -> None:
    """Section 4.2: the shape stays, each side is rounded down to an even number, and no picture is larger than the source."""
    plan = in_form("group", take(1, 4))
    plan.cameras[0].size, plan.cameras[0].rotation = size, rotation
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    (file,) = pages.describe("take")["files"]
    assert file["sizes"] == ["source", *widths]
    for width, (columns, rows) in widths.items():
        image = read_jpeg(pages.get("take", file["id"], width, "frame/3.jpg").content)
        assert image.shape == (rows, columns, 3)
        assert read_number(image) == 3
    if 1920 not in widths:
        image = read_jpeg(pages.get("take", file["id"], "1920/frame/3.jpg").content)
        assert image.shape == (size[1], size[0], 3), "a width above the source gives the source size"


@pytest.mark.parametrize("colour", [(1, 5), (2, 5), (1, 1), (2, 1)])
def test_srv_4_colour_of_the_jpegs(tmp_path: Path, serve: Serve, colour: tuple[int, int]) -> None:
    """A JPEG always means full range and the matrix of BT.601. The picture keeps its colours."""
    plan = in_form("group", take(1, 2))
    plan.cameras[0].colour = colour
    write(tmp_path / "take", plan)
    with open_take(tmp_path / "take") as result:
        expected = result.cameras[0].read(1).bgr().astype(float)
    pages = serve(take=tmp_path / "take")
    image = read_jpeg(pages.get(pages.file("take"), "320/frame/1.jpg").content).astype(float)
    bars = np.s_[18:27, 14:19]
    np.testing.assert_allclose(image[bars].reshape(-1, 3).mean(0), expected[bars].reshape(-1, 3).mean(0), atol=3)
    for area in (np.s_[65:85, 10:70], np.s_[65:85, 90:150], np.s_[95:115, 10:70], np.s_[95:115, 90:150]):
        np.testing.assert_allclose(image[area].reshape(-1, 3).mean(0), expected[area].reshape(-1, 3).mean(0), atol=4)


# ---------------------------------------------------------------- the same address, the same bytes


def addresses(pages: Pages, recording: str) -> list[str]:
    """Each address of a recording that gives something, except its description."""
    found = []
    for file in pages.describe(recording)["files"]:
        base = f"{recording}/{file['id']}"
        table = pages.get(base, "table.json").json()
        found.append(f"{base}/table.json")
        if file["kind"] == "jpeg":
            found += [f"{base}/source/frame/{k}.jpg" for k in range(len(table["time"]))]
        else:
            found.append(f"{base}/source/init.mp4")
            found += [f"{base}/source/{k}.m4s" for k in range(len(table["segments"]))]
            found += [f"{base}/320/frame/{k}.jpg" for k in range(0, len(table["time"]), 3) if k not in table["missing"]]
    return found


def mixed_forms(cameras: int = 3, rows: int = 45) -> Plan:
    plan = take(cameras, rows)
    for cam, form in zip(plan.cameras, itertools.cycle(["group", "intra", "jpeg"])):
        cam.form = form
    lose(plan.cameras[0], 20, 21, times=True)
    return plan


def test_srv_5_the_same_bytes(tmp_path: Path, serve: Serve) -> None:
    """Again, in another order, from many requests at the same time, and after a restart."""
    write(tmp_path / "take", mixed_forms())
    pages = serve(take=tmp_path / "take")
    first_page = pages.ask("take")
    assert first_page.headers["cache-control"] == "no-store"
    names = addresses(pages, "take")
    first = {name: pages.get(name) for name in names}
    assert {answer.headers["cache-control"] for answer in first.values()} == {NEVER_CHANGES}
    kinds = {name.rpartition(".")[2]: answer.headers["content-type"] for name, answer in first.items()}
    assert kinds == {"json": "application/json", "jpg": "image/jpeg", "mp4": "video/mp4", "m4s": "video/mp4"}

    random.Random(1).shuffle(names)
    for name in names:
        assert pages.get(name).content == first[name].content, name
    restarted = serve(take=tmp_path / "take")
    assert restarted.ask("take").content == first_page.content
    with ThreadPoolExecutor(8) as pool:
        for name, answer in zip(names * 2, pool.map(restarted.get, names * 2), strict=True):
            assert answer.content == first[name].content, name


def test_srv_5_all_files_have_their_own_address(tmp_path: Path, serve: Serve) -> None:
    """Also when two camera files hold the same bytes. The ID shows no path."""
    plan = take(4, 10)
    for cam in plan.cameras:
        cam.index = 0
    write(tmp_path / "take", plan)
    files = serve(take=tmp_path / "take").describe("take")["files"]
    assert len({file["id"] for file in files}) == 4
    for file, cam in zip(files, plan.cameras, strict=True):
        assert cam.label not in file["id"]
        assert quote(file["id"], safe="") == file["id"]


# ---------------------------------------------------------------- nothing outside the recording


def test_srv_7_no_byte_of_another_file(tmp_path: Path, serve: Serve) -> None:
    secret = b"SECRET" * 10
    write(tmp_path / "one", take(2, 10))
    write(tmp_path / "two", take(2, 12))
    for folder in (tmp_path, tmp_path / "one", tmp_path / "one" / MEDIA):
        (folder / "secret.jpg").write_bytes(secret)
    pages = serve(one=tmp_path / "one", two=tmp_path / "two")
    one, two = pages.file("one"), pages.file("two")
    pages.get(one, "source/frame/0.jpg")
    pages.refuses("one", two.partition("/")[2], "source/frame/0.jpg", reason="file_changed")
    pages.refuses("two", one.partition("/")[2], "table.json", reason="file_changed")

    absolute = (tmp_path / "secret.jpg").as_posix()
    names = ["../secret.jpg", "../../secret.jpg", "..\\secret.jpg", "secret.jpg", absolute, "\0", "%2e%2e/secret.jpg"]
    for name in names:
        for text in {quote(name), quote(name, safe=""), quote(quote(name, safe=""), safe="")}:
            for address in (
                text, f"one/{text}", f"{text}/table.json", f"one/{text}/table.json", f"one/{text}/source/frame/0.jpg", f"{one}/{text}",
                f"{one}/source/frame/{text}", f"{one}/source/frame/{text}.jpg", f"{one}/{text}/frame/0.jpg", f"{one}/source/{text}.m4s",
            ):
                response = pages.ask(address)
                assert response.status_code == 404, address
                assert b"SECRET" not in response.content


def test_srv_8_only_this_computer(tmp_path: Path) -> None:
    write(tmp_path / "take", take(1, 5))
    resolve = {"take": Source("take", tmp_path / "take")}.get
    with PlayerServer(resolve, allowed_origins=[APP_PAGE]) as player, Client(base_url=player.url) as client:
        assert player.url.startswith("http://127.0.0.1:")
        for host in ("localhost", "localhost:8006", "127.0.0.1", "127.0.0.1:8006", "[::1]:8006"):
            assert client.get("/take", headers={"host": host}).status_code == 200, host
        for host in ("evil.example", "192.168.1.20:8006", "localhost.evil.example", "127.0.0.1.evil.example", ""):
            assert client.get("/take", headers={"host": host}).status_code == 400, host
        for origin, allowed in ((APP_PAGE, APP_PAGE), ("http://evil.example", None), ("null", None)):
            headers = client.get("/take", headers={"origin": origin}).headers
            assert headers.get("access-control-allow-origin") == allowed
            headers = client.options("/take", headers={"origin": origin, "access-control-request-method": "GET"}).headers
            assert headers.get("access-control-allow-origin") == allowed
    with PlayerServer(resolve, allowed_hosts=["studio.example"]) as player, Client(base_url=player.url) as client:
        assert client.get("/take", headers={"host": "studio.example"}).status_code == 200
        assert client.get("/take", headers={"host": "evil.example"}).status_code == 400
        assert "access-control-allow-origin" not in client.get("/take", headers={"host": "studio.example", "origin": APP_PAGE}).headers


# ---------------------------------------------------------------- the description and the table

DESCRIPTION = {
    "version", "id", "name", "timeline", "accuracy", "frameTimes", "state", "warnings", "manifest", "unfinished", "files",
}
FILE = {
    "id", "name", "label", "tileLabel", "kind", "width", "height", "rotation", "codec", "fullRange", "matrix", "nominalRate", "offsetNs",
    "speed", "startNs", "endNs", "sizes", "audio", "state", "reason", "accuracyReason", "deadFrom", "damagedAt", "rows", "missingRows",
    "tornBytes", "fit", "warnings",
}


def whole(value: object) -> bool:
    return type(value) is int


def assert_form(description: dict) -> None:
    """Appendix A of the spec: each name and each type."""
    assert set(description) == DESCRIPTION
    assert whole(description["version"])
    assert description["version"] == 1
    assert description["timeline"] == "take"
    assert all(map(whole, description["frameTimes"]))
    for file in description["files"]:
        assert set(file) == FILE
        assert all(whole(file[name]) for name in ("width", "height", "rotation", "matrix", "offsetNs", "startNs", "endNs", "rows", "missingRows", "tornBytes"))
        assert all(type(file[name]) is bool for name in ("fullRange", "fit"))
        assert all(isinstance(file[name], str) for name in ("name", "label", "tileLabel", "state"))
        assert file["nominalRate"] is None or list(map(type, file["nominalRate"])) == [int, int]
        assert file["kind"] in ("jpeg", "h264")
        assert (file["offsetNs"], file["speed"], file["audio"]) == (0, 1, [])


@pytest.mark.parametrize("case", GOLDEN)
def test_srv_12_golden_description(golden: Path, serve: Serve, case: str) -> None:
    (expected,) = json.loads((golden / f"{case}.player.json").read_text(encoding="utf-8"))["takes"]
    cameras = [file for file in expected["files"] if file["kind"] == "camera"]
    pages = serve(take=golden / case)
    description = pages.describe("take")
    assert_form(description)
    assert (description["id"], description["name"]) == ("take", "Recording take")
    assert (description["accuracy"], description["state"], description["manifest"]) == ("frame_accurate", expected["state"], expected["manifest"])
    assert (description["unfinished"], set(description["warnings"]) >= set(expected["warnings"])) == (False, True)
    group: list[int] = []
    for k in range(len(cameras[0]["records"])):
        here = [camera["records"][k][4] for camera in cameras if camera["records"][k][4] is not None]
        group.append(max(here + group[-1:]))
    assert description["frameTimes"] == group
    for file, camera in zip(description["files"], cameras, strict=True):
        path = golden / case / camera["name"]
        header = dict(line[2:].split("=", 1) for line in path.with_suffix(".csv").read_text(encoding="utf-8").splitlines() if line.startswith("# ") and "=" in line)
        rows, times = rows_of(path), [record[4] for record in camera["records"]]
        lost = [k for k, row in enumerate(rows) if int(row["flags"]) & takes.MISSING]
        known = [time for time in times if time is not None] or group[:1]  # a camera with no time starts and ends with the take
        is_h264 = header.get("video_codec") == "h264"
        for name, value in {
            "name": camera["name"], "state": camera["state"], "reason": None, "accuracyReason": None, "rows": camera["rows"],
            "tornBytes": 0, "fit": camera["fit"], "missingRows": len(lost), "kind": "h264" if is_h264 else "jpeg",
            "rotation": int(header["display_rotation"]), "startNs": min(known), "endNs": max(known), "damagedAt": None,
            "nominalRate": list(map(int, header["nominal_rate"].split("/"))),
        }.items():
            assert file[name] == value, name
        assert file["sizes"][0] == "source"
        assert (len(file["sizes"]) > 1, file["codec"] is not None) == (is_h264, is_h264)
        assert set(file["warnings"]) == set(camera["warnings"])
        table = pages.get("take", file["id"], "table.json").json()
        keys = [k for k, row in enumerate(rows) if int(row["flags"]) & takes.KEY]
        assert table == {"time": times, "missing": lost, "key": keys, "segments": keys if is_h264 else None}


def test_srv_12_the_other_values(tmp_path: Path, serve: Serve) -> None:
    """A turned camera, a dead one, a damaged one and one that the server cannot open. The other files play."""
    plan = take(4, 60)
    plan.cameras[0].rotation, plan.cameras[0].form = 90, "group"
    lose(plan.cameras[1], 50, 59, times=False)
    plan.warnings = [("camera_dead", 1, "last_frame=49 reason=disconnected")]
    plan.cameras[2].rows[55].bad_crc = True
    plan.cameras[3].rotation = 45
    plan.files = {takes.INFO: takes.capture_info(plan, [None, takes.device(1, "USB Camera"), None, None])}
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    description = pages.describe("take")
    assert_form(description)
    turned, dead, damaged, refused = description["files"]
    assert (turned["width"], turned["height"], turned["rotation"]) == (120, 160, 90)
    assert (dead["deadFrom"], dead["missingRows"], dead["state"]) == (50, 10, "finished")
    assert (damaged["state"], damaged["reason"], damaged["damagedAt"]) == ("damaged", "crc_mismatch", 55)
    assert (refused["id"], refused["state"], refused["reason"], refused["sizes"]) == (None, "invalid", "bad_rotation", [])
    assert refused["accuracyReason"] is not None
    assert description["accuracy"] == "best_effort"
    assert len(description["frameTimes"]) == 55
    assert "camera_dead" in description["warnings"]
    assert (turned["label"], turned["tileLabel"]) == (plan.cameras[0].label,) * 2
    assert (dead["label"], dead["tileLabel"]) == ("Camera 1 · USB Camera", "Cam 1 · USB Camera")
    pages.get("take", dead["id"], "source/frame/0.jpg")
    pages.refuses("take/null/table.json", reason="file_changed")


def test_srv_12_the_first_and_the_last_time(tmp_path: Path, serve: Serve) -> None:
    """The time of a camera can go back: `startNs` and `endNs` are the lowest and the highest time."""
    plan = take(1, 10)
    rows, plan.cameras[0].fit = plan.cameras[0].rows, None
    for a, b in ((0, 1), (8, 9)):
        rows[a].arrival, rows[b].arrival = rows[b].arrival, rows[a].arrival
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    (file,) = pages.describe("take")["files"]
    times = pages.get("take", file["id"], "table.json").json()["time"]
    assert (file["startNs"], file["endNs"]) == (times[1], times[8]) == (min(times), max(times))


def test_srv_12_unfinished(tmp_path: Path, serve: Serve) -> None:
    write(tmp_path / "take", takes.unfinished())
    pages = serve(take=tmp_path / "take")
    description = pages.describe("take")
    assert_form(description)
    assert description["unfinished"] is True
    assert [file["rows"] for file in description["files"]] == [120, 120, 120, 110]
    assert [len(pages.get("take", file["id"], "table.json").json()["time"]) for file in description["files"]] == [120, 97, 120, 110]
    assert description["files"][1]["tornBytes"] > 0
    pages.refuses("take", description["files"][1]["id"], "source/frame/97.jpg", reason="out_of_range")


# ---------------------------------------------------------------- errors


def test_srv_13_errors(tmp_path: Path, serve: Serve) -> None:
    plan = mixed_forms(3, 60)
    good = takes.payloads(plan.cameras[0])[0][32]
    plan.cameras[0].rows[32].payload = good[:5] + b"\xff" * (len(good) - 5)
    write(tmp_path / "take", plan)
    (tmp_path / "empty").mkdir()
    pages = serve(take=tmp_path / "take", gone=tmp_path / "gone", empty=tmp_path / "empty")
    group, intra, stored = (pages.file("take", k) for k in range(3))

    def next_requests_work() -> None:
        assert read_number(read_jpeg(pages.get(group, "320/frame/31.jpg").content)) == 31
        assert read_number(read_jpeg(pages.get(group, "320/frame/45.jpg").content)) == 45
        pages.get(stored, "source/frame/3.jpg")

    for recording in ("other", "gone", "empty"):
        pages.refuses(recording, reason="unknown_recording")
        pages.refuses(recording, "0" * 16, "table.json", reason="unknown_recording" if recording == "other" else "file_changed")
    pages.refuses("take", "0" * 16, "table.json", reason="file_changed")
    for address in (
        "source/frame/60.jpg", f"source/frame/{10**30}.jpg", "source/frame/-1.jpg", "320/frame/0.jpg", "source/init.mp4", "source/0.m4s",
    ):
        pages.refuses(stored, address, reason="out_of_range")
    for address in (
        "320/frame/60.jpg", "321/frame/0.jpg", "0/frame/0.jpg", "-320/frame/0.jpg", "huge/frame/0.jpg", "source/frame/0.jpg",
        "320/init.mp4", "320/0.m4s", "source/60.m4s", "source/-1.m4s", "source/x.m4s", "audio/0/0.wav", "audio/0/peaks.json",
    ):
        pages.refuses(intra, address, reason="out_of_range")
        next_requests_work()
    # FFmpeg reports the damage of row 32, and the rows up to the next key row 45 need it
    for k in (32, 33, 44):
        pages.refuses(group, f"320/frame/{k}.jpg", status=422, reason="damaged")
        next_requests_work()
    assert pages.get(group, "source/2.m4s").status_code == 200, "the server does not decode a segment"


def test_srv_13_a_row_and_its_block_differ(tmp_path: Path, serve: Serve) -> None:
    """Found at the open, or when the frame is read (SFF-759). The bytes at the wrong place are never sent."""
    plan = take(2, 60)
    plan.cameras[1].rows[30].offset_error = 1
    write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    file = pages.describe("take")["files"][1]
    if file["id"] is None:
        assert (file["state"], file["reason"]) == ("invalid", "bad_metadata")
    else:
        pages.refuses("take", file["id"], "source/frame/30.jpg", status=422, reason="damaged")
    pages.get(pages.file("take", 0), "source/frame/30.jpg")


def test_srv_13_the_app_takes_a_recording_back(tmp_path: Path, serve: Serve) -> None:
    write(tmp_path / "take", mixed_forms())
    shutil.copytree(tmp_path / "take", tmp_path / "copy")
    pages = serve(take=tmp_path / "take")
    names = addresses(pages, "take")
    source = pages.sources.pop("take")
    pages.player.release("take")
    for name in ("take", *names):
        pages.refuses(name, reason="unknown_recording")
    pages.sources["take"] = Source(source.name, tmp_path / "copy")
    pages.player.release("take")
    for name in names:
        pages.refuses(name, reason="file_changed")
    assert {file["id"] for file in pages.describe("take")["files"]}.isdisjoint(name.split("/")[1] for name in names)


def test_srv_19_frames_do_not_ask_the_app(tmp_path: Path, serve: Serve) -> None:
    write(tmp_path / "take", mixed_forms())
    pages = serve(take=tmp_path / "take")
    for name in addresses(pages, "take"):
        pages.get(name)
    assert pages.calls == ["take"]
    pages.player.release("take")
    pages.describe("take")
    assert pages.calls == ["take", "take"]


def test_srv_13_an_error_in_the_app(tmp_path: Path) -> None:
    write(tmp_path / "take", take(1, 5))

    def resolve(recording: str) -> Source:
        if recording == "take":
            return Source("take", tmp_path / "take")
        raise RuntimeError(recording)

    with PlayerServer(resolve) as player, Client(base_url=player.url) as client:
        for _ in range(2):
            answer = client.get("/broken")
            assert (answer.status_code, answer.json(), answer.headers["cache-control"]) == (500, {"reason": "app_error"}, "no-store")
            assert client.get("/take").status_code == 200
