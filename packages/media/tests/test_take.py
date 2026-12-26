"""The reader of our own recordings: T-MED-8 of specs/player.md, with the reader tests of the JPEG player.

Each test names the test of `specs/player.md` of skellycam that it replaces (T-PLAY-nn), and the rules of
the format (SFF-nnn of skellyspecs).
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
import takes
from marks import read_number
from takes import ENCODE_SKIP, GAP, MEDIA, OTHER_UUID, Built, Fit, Plan, group_times, jpeg, lose, player_times, strict, take, write

from freemocap_sdk.media import FrameError, OpenError, Take, TakeCamera, open_take


class Opened:
    def __init__(self, folder: Path, plan: Plan, built: list[Built], result: Take) -> None:
        self.folder, self.plan, self.built, self.take, self.cameras = folder, plan, built, result, result.cameras


@pytest.fixture
def opened(tmp_path: Path) -> Callable[[Plan], Opened]:
    results = []

    def get(plan: Plan) -> Opened:
        folder = tmp_path / f"take_{len(results)}"
        built = write(folder, plan)
        results.append(open_take(folder))
        return Opened(folder, plan, built, results[-1])

    yield get
    for result in results:
        result.close()


Open = Callable[[Plan], Opened]


def changed(index: int = 1, **values: object) -> Plan:
    """The usual take, with other values in one camera."""
    plan = take()
    for name, value in values.items():
        setattr(plan.cameras[index], name, value)
    return plan


def assert_refused(camera: TakeCamera, reason: str) -> None:
    assert (camera.state, camera.reason, camera.frame_count) == ("invalid", reason, 0)


def assert_usual(o: Opened) -> None:
    assert [c.label for c in o.cameras] == [c.label for c in o.plan.cameras]
    assert [c.name for c in o.cameras] == [b.video.relative_to(o.folder).as_posix() for b in o.built]
    assert [(c.state, c.reason, c.frame_count, c.rows) for c in o.cameras] == [("finished", None, 120, 120)] * 4
    assert o.take.frame_count == 120


# ---------------------------------------------------------------- the folder


def test_open_through_the_manifest(opened: Open) -> None:
    """T-PLAY-02."""
    o = opened(take())
    assert_usual(o)
    assert (o.take.state, o.take.manifest, o.take.unfinished, o.take.warnings) == ("complete", "present", False, [])
    for camera in o.cameras:
        assert camera.warnings == ["prerelease"]
        assert (camera.fit, camera.torn_bytes, camera.dead_from, camera.damaged_at) == (True, 0, None, None)
        assert (camera.info.width, camera.info.height, camera.info.nominal_rate) == (*takes.SIZE, 30)


def test_order_is_group_position(opened: Open) -> None:
    """SFF-890."""
    plan = take()
    for camera, position in zip(plan.cameras, (2, 0, 3, 1), strict=True):
        camera.position = position
    assert [c.label for c in opened(plan).cameras] == [plan.cameras[i].label for i in (1, 3, 0, 2)]


@pytest.mark.parametrize("kind", ["none", "not_json", "not_manifest", "other_uuid", "major_3", "version_text"])
def test_no_usable_manifest(opened: Open, kind: str) -> None:
    """T-PLAY-03, T-PLAY-04."""
    plan = take()
    plan.manifest = kind
    o = opened(plan)
    assert_usual(o)
    assert o.take.manifest == ("missing" if kind == "none" else "invalid")
    assert "manifest_missing" in o.take.warnings


def test_fewer_and_more_cameras_than_the_group(opened: Open) -> None:
    """T-PLAY-05."""
    lost, three, five = take(), take(3), take(5)
    lost.delete = [f"{MEDIA}/{lost.recording}.{lost.cameras[3].label}.csv"]
    three.group_size = five.group_size = 4
    for plan in (lost, three):
        o = opened(plan)
        assert (o.take.state, len(o.cameras)) == ("incomplete", 3)
        assert "incomplete_take" in o.take.warnings
    o = opened(five)
    assert "extra_files" in o.take.warnings
    assert len(o.cameras) == 5


def test_a_refused_camera_counts_as_present(opened: Open) -> None:
    """T-PLAY-05."""
    o = opened(changed(2, rotation=45))
    assert (o.take.state, o.take.warnings, o.take.frame_count) == ("complete", [], 120)
    assert_refused(o.cameras[2], "bad_rotation")
    with pytest.raises((FrameError, IndexError)):
        o.cameras[2].read(0)


def two_takes() -> Plan:
    """Take A with 2 cameras, take B with 2, a lone timing file, a timing file with no mark, and other files."""
    plan = take(6, 10)
    plan.manifest, plan.group_size, plan.uuid = "none", 2, takes.UUID
    plan.cameras[2].no_video = True
    plan.cameras[3].first_line = "# not_a_mark=1"
    for position, cam in enumerate(plan.cameras[4:]):
        # its files come first by name, and its UUID comes last
        cam.header, cam.position, cam.stem = {"take_uuid": OTHER_UUID}, position, f"a_first.{cam.label}"
    name = f"{MEDIA}/{plan.recording}"
    plan.files = {
        f"{name}.lonely.mkv": b"\x1a\x45\xdf\xa3\x80", f"{name}.audio.m4a": bytes(64),
        f"{name}.audio.csv": b"# skellyspecs=audio_timing\n# format_version=2.0.0-alpha.1\n",
        f"{name}.e0e0e0.csv.tmp": b"# skellyspecs=video_timing\n", f"{name}.e0e0e0.mkv.tmp": b"\x1a\x45\xdf\xa3",
    }
    return plan


def test_other_files_and_two_takes(opened: Open) -> None:
    """T-PLAY-06, T-PLAY-07."""
    o = opened(two_takes())
    labels = [c.label for c in o.plan.cameras]
    assert [c.label for c in o.cameras] == labels[:3]
    assert_refused(o.cameras[2], "missing_media")
    assert (o.take.state, o.take.frame_count) == ("complete", 10)
    assert {"multiple_takes", "stray_tmp"} <= set(o.take.warnings)
    assert not {"extra_files", "incomplete_take"} & set(o.take.warnings), "a lone timing file does not count"


def test_hidden_files_are_ignored(tmp_path: Path) -> None:
    """SFF-864."""
    built = write(tmp_path / "take", take())
    for path in (built[0].video, built[0].timing):
        shutil.copy(path, path.with_name("." + path.name))
    with open_take(tmp_path / "take") as result:
        assert len(result.cameras) == 4
        assert result.warnings == []


def test_not_a_take(tmp_path: Path) -> None:
    with pytest.raises(OpenError) as error:
        open_take(tmp_path)
    assert error.value.reason == "not_a_take"
    with pytest.raises(FileNotFoundError):
        open_take(tmp_path / "none")


def test_equal_labels_and_other_take_keys(opened: Open) -> None:
    """T-PLAY-36."""
    plan = take()
    plan.cameras[2].label, plan.cameras[2].stem = plan.cameras[1].label, f"{plan.recording}.second"
    o = opened(plan)
    assert "duplicate_label" in o.take.warnings
    assert len(o.cameras) == 4
    o = opened(changed(2, header={"group_size": "5"}))
    assert "take_fact_mismatch" in o.take.warnings
    assert (o.take.state, "incomplete_take" in o.take.warnings) == ("complete", False), "group_position 0 decides"


def test_the_reader_changes_no_file(opened: Open, tmp_path: Path) -> None:
    """T-PLAY-23."""

    def listing(folder: Path) -> list[tuple]:
        return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*"))

    write(tmp_path / "copy", takes.unfinished())
    before = listing(tmp_path / "copy")
    with open_take(tmp_path / "copy") as result:
        for camera in result.cameras:
            list(camera.frames(errors="skip"))
    assert listing(tmp_path / "copy") == before


# ---------------------------------------------------------------- the header


@pytest.mark.parametrize(
    ("header", "reason"),
    [
        ({"group_size": "04"}, "bad_metadata"),
        ({"utc_offset_min": "+60"}, "bad_metadata"),
        ({"nominal_rate": "0/1"}, "bad_rate"),
        ({"nominal_rate": "1048577/1"}, "bad_rate"),
        ({"display_rotation": "45"}, "bad_rotation"),
        ({"camera_label": "CAM-1"}, "bad_label"),
        ({"camera_label": "zzzzzz"}, "bad_label"),
        ({"camera_label": "a1b2c"}, "bad_label"),
        ({"camera_label": "a1b2c3d4e"}, "bad_label"),
        ({"take_start_utc_ns": None}, "missing_metadata"),
        ({"clock": "sundial"}, "bad_metadata"),
        ({"format_version": "2.0"}, "bad_metadata"),
        ({"format_version": "2.0.0-beta.1"}, "bad_metadata"),
        ({"format_version": "2.0.0+5"}, "bad_metadata"),
        ({"format_version": "2.00.0"}, "bad_metadata"),
        ({"format_version": "2.0.0-alpha.65536"}, "bad_metadata"),
        ({"video_codec": "hevc"}, "bad_metadata"),
    ],
    ids=lambda value: str(value) if isinstance(value, dict) else "",
)
def test_header_values(opened: Open, header: dict, reason: str) -> None:
    """T-PLAY-08, and SFF-914 for the codec."""
    o = opened(changed(header=header))
    assert_refused(o.cameras[1], reason)
    assert [o.cameras[i].state for i in (0, 2, 3)] == ["finished"] * 3
    assert o.take.frame_count == 120, "a refused camera is not in the count"
    assert "take_fact_mismatch" not in o.take.warnings, "SFF-871"


@pytest.mark.parametrize("header", [{"camera_label": "cam12"}, {"camera_label": "a1b2c3d4"}, {"clock": "linux_monotonic"}, {"clock": "macos_uptime_raw"}])
def test_other_correct_header_values(opened: Open, header: dict) -> None:
    """SFF-753, SFF-772."""
    plan = take()
    for cam in plan.cameras if "clock" in header else plan.cameras[1:2]:
        cam.header = header
    o = opened(plan)
    assert [(c.state, c.fit) for c in o.cameras] == [("finished", True)] * 4
    assert o.take.warnings == []


def test_missing_column(opened: Open) -> None:
    """T-PLAY-08."""
    o = opened(changed(columns=[c for c in takes.COLUMNS if c != "byte_size"]))
    assert_refused(o.cameras[1], "missing_metadata")


def test_a_take_uuid_with_dashes_is_in_no_take(opened: Open) -> None:
    """T-PLAY-08, T-PLAY-76."""
    o = opened(changed(header={"take_uuid": "6f1c2c1e-1d7e-4c47-9a3e-2f2b3c4d5e6f"}))
    assert [c.label for c in o.cameras] == [o.plan.cameras[i].label for i in (0, 2, 3)]
    assert (o.take.state, "incomplete_take" in o.take.warnings) == ("incomplete", True)


def test_versions(opened: Open) -> None:
    """T-PLAY-09."""
    o = opened(changed(header={"format_version": "3.0.0-alpha.1"}))
    camera = o.cameras[1]
    assert (camera.state, camera.reason, camera.warnings) == ("unsupported_version", None, ["prerelease"])

    plan = take()
    for cam in plan.cameras:
        cam.header = {"format_version": "3.0.0"}
    o = opened(plan)
    assert [c.state for c in o.cameras] == ["unsupported_version"] * 4
    assert o.take.frame_count == 0

    newer = changed(header={"format_version": "2.1.1-alpha.65535"}, more_header=["# future_key=1"], columns=[*takes.COLUMNS[:-1], "future", "crc32"])
    newer.cameras[1].rows[7].flags = 1024
    o = opened(newer)
    assert (o.cameras[1].state, o.cameras[1].frame_count) == ("finished", 120)
    assert o.cameras[1].stored(7) == o.built[1].payloads[7]

    assert opened(changed(header={"format_version": "2.0.0"})).cameras[1].warnings == []


def test_flags_of_a_row(opened: Open) -> None:
    """T-PLAY-09."""
    plan = take()
    plan.cameras[1].rows[30].flags, plan.cameras[1].rows[31].flags = GAP, ENCODE_SKIP
    camera = opened(plan).cameras[1]
    assert {"gap", "encode_skip"} <= set(camera.warnings)
    assert not camera.missing.any()


# ---------------------------------------------------------------- rows


def test_bad_checksum(opened: Open) -> None:
    """T-PLAY-11."""
    plan = take()
    plan.cameras[1].rows[50].bad_crc = True
    o = opened(plan)
    camera = o.cameras[1]
    assert (camera.state, camera.reason, camera.frame_count, camera.damaged_at) == ("damaged", "crc_mismatch", 50, 50)
    assert [c.frame_count for c in o.cameras] == [120, 50, 120, 120]
    assert o.take.frame_count == len(o.take.frame_times_ns) == 50


def test_footer(opened: Open) -> None:
    """T-PLAY-13."""
    o = opened(changed(rows_after_end=5))
    assert (o.cameras[1].state, o.cameras[1].frame_count) == ("unfinished", 115)
    assert o.take.unfinished, "the manifest says finished, the file does not"
    o = opened(changed(repaired=True))
    assert (o.cameras[1].state, o.cameras[1].fit, o.take.unfinished) == ("repaired", True, False)
    assert_times(o)
    o = opened(changed(repaired=True, end=False))
    assert (o.cameras[1].state, o.take.unfinished) == ("unfinished", True)


def test_an_integer_that_is_too_large(opened: Open) -> None:
    """T-PLAY-08."""
    plan = take()
    plan.cameras[1].rows[5].fields = {"byte_size": str(2**53)}
    assert_refused(opened(plan).cameras[1], "bad_metadata")


def test_large_times(opened: Open) -> None:
    """T-PLAY-10."""
    plan = take()
    plan.start_ns = 2**60 + 12_345
    plan.cameras[1].fit = plan.cameras[2].fit = None
    plan.cameras[1].rows[119].arrival, plan.cameras[2].rows[119].arrival = 2**53 - 1, 2**53
    o = opened(plan)
    assert o.cameras[1].times_ns[119] == 2**53 - 1
    assert_refused(o.cameras[2], "bad_time")
    assert o.cameras[0].state == "finished"
    assert_refused(opened(changed(fit=[Fit(0, 119, 2**53, 33_333_333_333)])).cameras[1], "bad_time")
    plan = take()
    plan.cameras[1].rows[5].fields = {"sample_ns": str(2**53)}
    assert_refused(opened(plan).cameras[1], "bad_time")


def test_wrong_frame_number_in_a_row(opened: Open) -> None:
    """T-PLAY-16: the position is the row index."""
    plan = take()
    plan.cameras[1].rows[5].fields = {"frame": "500"}
    o = opened(plan)
    assert o.cameras[1].state == "finished"
    assert o.cameras[1].stored(5) == o.built[1].payloads[5]


# ---------------------------------------------------------------- times


def assert_times(o: Opened) -> None:
    """The times of each camera, the strict times and T_k equal the references of `takes`."""
    for camera, cam in zip(o.cameras, o.plan.cameras, strict=True):
        times = player_times(cam)[: camera.frame_count]
        assert camera.times_ns.dtype == camera.strict_times_ns.dtype == np.int64
        assert camera.has_time.tolist() == [t is not None for t in times]
        assert camera.times_ns.tolist() == [t or 0 for t in times]
        assert camera.strict_times_ns.tolist() == [t or 0 for t in strict(times)]
        assert camera.times_known
    assert o.take.frame_times_ns.dtype == np.int64
    assert o.take.frame_times_ns.tolist() == group_times(o.plan, o.take.frame_count)


def test_fitted_times(opened: Open) -> None:
    """T-PLAY-14: two parts, a jump of the source number, a period with a remainder."""
    plan = take()
    cam = plan.cameras[1]
    for k in range(50, 120):
        cam.rows[k].source = 1003 + k
    cam.fit = [Fit(0, 49, 10_000_017, 33_333_333_337), Fit(50, 119, 10_000_000 + 53 * takes.STEP, 33_366_666_667)]
    o = opened(plan)
    assert_times(o)
    cam.fitter = "another"
    other = opened(plan)
    assert other.cameras[1].times_ns.tolist() == o.cameras[1].times_ns.tolist()


def test_fitted_time_before_the_start_of_its_part(opened: Open) -> None:
    """T-PLAY-14: the division rounds down, also for a negative step."""
    plan = take()
    cam = plan.cameras[0]
    cam.rows[60].source, cam.rows[61].source = 1065, 1064
    for k in range(62, 120):
        cam.rows[k].source = 1004 + k
    cam.fit = [Fit(0, 59, 10_000_000, 33_333_333_333), Fit(60, 119, 10_000_000 + 65 * takes.STEP, 33_333_333_333)]
    o = opened(plan)
    assert_times(o)
    assert o.cameras[0].times_ns[61] == 10_000_000 + 65 * takes.STEP - 33_333_334
    assert o.cameras[0].strict_times_ns[61] == o.cameras[0].times_ns[60] + 1


def test_arrival_times_when_the_fit_is_not_usable(opened: Open) -> None:
    """T-PLAY-15."""
    plan = take()
    plan.cameras[2].fit = None
    plan.cameras[3].fit = [Fit(0, 100, 10_000_000, 33_333_333_333)]  # it does not hold each row
    o = opened(plan)
    assert_times(o)
    assert [c.fit for c in o.cameras] == [True, True, False, False]
    assert ["missing_fit" in c.warnings for c in o.cameras] == [False, False, True, True]


def test_synthetic_clock_needs_no_fit(opened: Open) -> None:
    """T-PLAY-15."""
    plan = take()
    for cam in plan.cameras:
        cam.header = {"clock": "synthetic"}
    plan.cameras[1].fit = None
    camera = opened(plan).cameras[1]
    assert (camera.fit, camera.warnings) == (False, ["prerelease"])


def test_equal_and_decreasing_times(opened: Open) -> None:
    """T-PLAY-16, SFF-782: the file is read, and processing gets times that go up."""
    plan = take()
    cam = plan.cameras[1]
    cam.fit = None
    cam.rows[31].arrival = cam.rows[30].arrival
    cam.rows[50].arrival = cam.rows[48].arrival - 1_000_000
    o = opened(plan)
    assert o.cameras[1].state == "finished"
    assert_times(o)
    assert (np.diff(o.cameras[1].strict_times_ns) > 0).all()


def test_group_times_with_lost_rows(opened: Open) -> None:
    """T-PLAY-20."""
    plan = takes.missing_rows()
    for cam in plan.cameras:
        lose(cam, 30, 30, times=False)
    o = opened(plan)
    assert_times(o)
    assert o.take.frame_times_ns[30] == o.take.frame_times_ns[29], "no camera has a time at row 30"


# ---------------------------------------------------------------- lost frames and dead cameras


def test_missing_rows(opened: Open) -> None:
    """T-PLAY-17."""
    o = opened(takes.missing_rows())
    camera = o.cameras[1]
    assert (camera.state, camera.frame_count) == ("finished", 120)
    assert np.flatnonzero(camera.missing).tolist() == [0, 10, *range(40, 60)]
    assert not o.cameras[0].missing.any()
    assert_times(o)


def test_dead_camera(opened: Open) -> None:
    """T-PLAY-18, T-PLAY-19."""
    plan = take()
    lose(plan.cameras[2], 70, 119, times=False)
    plan.warnings = [("camera_dead", 2, "last_frame=69 reason=disconnected")]
    o = opened(plan)
    assert [c.dead_from for c in o.cameras] == [None, None, 70, None]
    assert (o.cameras[2].state, o.take.frame_count) == ("finished", 120)
    assert "camera_dead" in o.take.warnings
    assert_times(o)
    plan.manifest, plan.warnings = "none", []
    assert [c.dead_from for c in opened(plan).cameras] == [None, None, 70, None], "from the lost rows at the end"
    plan.manifest = "recording"
    assert [c.dead_from for c in opened(plan).cameras] == [None, None, 70, None], "the manifest has no warnings yet"
    plan.manifest, plan.warnings = "finished", [("camera_dead", 2, "it stopped")]
    o = opened(plan)
    assert [c.dead_from for c in o.cameras] == [None, None, 70, None], "a detail that does not parse"
    assert "camera_dead" in o.take.warnings

    plan = take()
    lose(plan.cameras[1], 115, 119, times=True)
    assert [c.dead_from for c in opened(plan).cameras] == [None] * 4, "a finished manifest with no dead camera"


def test_short_file(opened: Open) -> None:
    """T-PLAY-21, T-PLAY-71."""
    o = opened(takes.dead_short())
    camera = o.cameras[3]
    assert (camera.state, camera.reason, camera.frame_count, camera.rows, camera.dead_from) == ("repaired", None, 120, 120, 80)
    assert camera.missing.sum() == 40
    assert camera.stored(79) == o.built[3].payloads[79]
    with pytest.raises(FrameError) as error:
        camera.stored(80)
    assert (error.value.index, error.value.reason) == (80, "missing")
    assert o.take.frame_count == 120
    assert_times(o)

    o = opened(takes.short_file(("take_error", 3, "write error: disk full")))
    assert o.cameras[3].dead_from is None
    assert {"camera_file_short", "take_error"} <= set(o.take.warnings)


def test_camera_with_no_frame(opened: Open) -> None:
    """T-PLAY-21, T-PLAY-82."""
    plan = takes.dead_short()
    lose(plan.cameras[3], 0, 119, times=False, block=False)
    plan.warnings[1] = ("camera_dead", 3, "last_frame=none reason=hang")
    camera = opened(plan).cameras[3]
    assert (camera.state, camera.frame_count, camera.dead_from) == ("repaired", 120, 0)
    assert all(frame.missing for frame in camera.frames())
    plan = takes.short_file(("camera_dead", 3, "last_frame=none reason=hang"))
    assert opened(plan).cameras[3].dead_from == 0, "the manifest decides, not the rows"


@pytest.mark.parametrize("fault", ["one empty byte field", "no missing flag", "bytes after no bytes"])
def test_byte_fields_that_do_not_agree(opened: Open, fault: str) -> None:
    """T-PLAY-82, SFF-759."""
    plan = takes.dead_short()
    cam = plan.cameras[3]
    if fault == "one empty byte field":
        cam.rows[100].fields = {"byte_size": "100"}
    elif fault == "no missing flag":
        cam.rows[100].fields = {"flags": "0", "arrival_ns": "3343333333"}
    else:
        lose(cam, 78, 78, times=False, block=False)
    assert_refused(opened(plan).cameras[3], "bad_metadata")


# ---------------------------------------------------------------- files that are not complete


@pytest.mark.parametrize("form", ["jpeg", "intra", "group"])
def test_unfinished_take(opened: Open, form: str) -> None:
    """T-PLAY-12, T-PLAY-22, T-PLAY-23."""
    plan = takes.unfinished()
    for cam in plan.cameras:
        cam.form = form
    o = opened(plan)
    assert o.take.unfinished
    assert [c.state for c in o.cameras] == ["unfinished"] * 4
    assert [c.frame_count for c in o.cameras] == [120, 97, 120, 110]
    assert [c.rows for c in o.cameras] == [120, 120, 120, 110]
    offset, size = o.built[1].places[96]
    assert o.cameras[1].torn_bytes == o.built[1].video.stat().st_size - offset - size
    assert o.cameras[3].torn_bytes == len("110,1110,3676")
    assert all("missing_fit" in c.warnings for c in o.cameras), "fit lines of an unfinished file are not used"
    assert o.take.frame_count == 97
    assert_times(o)
    assert o.cameras[1].stored(96) == o.built[1].payloads[96]
    with pytest.raises(IndexError):
        o.cameras[1].read(97)
    assert [read_number(frame.bgr()) for frame in o.cameras[1].frames()] == [256 + k for k in range(97)]


def test_recording_manifest(opened: Open) -> None:
    """T-PLAY-22."""
    plan = take()
    plan.manifest = "recording"
    o = opened(plan)
    assert o.take.unfinished
    assert [c.state for c in o.cameras] == ["finished"] * 4


@pytest.mark.parametrize("form", ["jpeg", "intra", "group"])
def test_a_take_that_grows(tmp_path: Path, form: str) -> None:
    """T-PLAY-24, MED-11: the take plays as it was at the open."""
    whole = takes.unfinished()
    for cam in whole.cameras:
        cam.cut_in_block, cam.torn, cam.rows, cam.form = None, "", cam.rows[:100], form
    later = write(tmp_path / "later", whole)
    folder = tmp_path / "now"
    built = write(folder, whole)
    for part in built:
        offset, size = part.places[60]
        part.video.write_bytes(part.video.read_bytes()[: offset + size // 2])
        text = part.timing.read_bytes()
        part.timing.write_bytes(text[: text.index(b"\n80,") + 9])  # 80 rows and a part of the next one
    with open_take(folder) as result:
        assert (result.frame_count, result.unfinished) == (60, True)
        for part, full in zip(built, later, strict=True):
            for now, then in ((part.video, full.video), (part.timing, full.timing)):
                with now.open("ab") as file:
                    file.write(then.read_bytes()[now.stat().st_size :])
        assert (result.frame_count, [c.frame_count for c in result.cameras]) == (60, [60] * 4)
        assert [camera.rows for camera in result.cameras] == [80] * 4
        assert [read_number(frame.bgr()) for frame in result.cameras[0].frames()] == list(range(60))
        assert result.cameras[0].stored(59) == built[0].payloads[59]
        with pytest.raises(IndexError):
            result.cameras[0].stored(60)
    with open_take(folder) as result:
        assert result.frame_count == 100


# ---------------------------------------------------------------- the blocks


@pytest.mark.parametrize("form", ["jpeg", "intra", "group"])
def test_stored_bytes(opened: Open, form: str) -> None:
    """T-PLAY-25: also with a track number of 2 bytes and sizes of 8 bytes."""
    plan = take(2, 20)
    for cam in plan.cameras:
        cam.form = form
    plan.cameras[1].size_length, plan.cameras[1].wide_track = 8, True
    o = opened(plan)
    for camera, built in zip(o.cameras, o.built, strict=True):
        assert [camera.stored(k) for k in range(20)] == built.payloads


def test_stored_bytes_between_other_elements(opened: Open) -> None:
    """T-PLAY-26."""
    plan = take(2, 30)
    rows = plan.cameras[1].rows
    rows[10].void_before = rows[12].unknown_size = True
    lose(plan.cameras[1], 11, 11, times=True)
    o = opened(plan)
    assert [o.cameras[1].stored(k) for k in range(30)] == o.built[1].payloads


@pytest.mark.parametrize(("fault", "row"), [("offset_error", 30), ("extra_block_after", 31), ("laced", 30)])
def test_rows_and_blocks_that_differ(opened: Open, fault: str, row: int) -> None:
    """T-PLAY-27: found at the open, or when the frame is read (SFF-759)."""
    plan = take()
    setattr(plan.cameras[1].rows[30], fault, 1 if fault == "offset_error" else True)
    o = opened(plan)
    camera = o.cameras[1]
    if camera.state == "finished":
        assert camera.stored(29) == o.built[1].payloads[29]
        with pytest.raises(FrameError) as error:
            camera.stored(row)
        assert (error.value.index, error.value.reason) == (row, "bad_metadata")
    assert (camera.state, camera.reason) == ("invalid", "bad_metadata")
    assert o.cameras[0].state == "finished"


def test_a_block_after_the_last_row(opened: Open) -> None:
    """T-PLAY-27."""
    assert_refused(opened(changed(extra_block_at_end=True)).cameras[1], "bad_metadata")


def test_a_video_with_another_start(opened: Open) -> None:
    """T-PLAY-28."""
    assert_refused(opened(changed(magic=False)).cameras[1], "missing_media")


@pytest.mark.parametrize(("form", "codec"), [("jpeg", "V_MPEG4/ISO/AVC"), ("intra", "V_MJPEG")])
def test_the_codec_of_the_video_and_of_the_header_differ(opened: Open, form: str, codec: str) -> None:
    """SFF-914."""
    assert_refused(opened(changed(form=form, codec=codec)).cameras[1], "bad_metadata")


@pytest.mark.parametrize("fault", ["first row is no key row", "row with no block is a key row"])
def test_wrong_key_flags(opened: Open, fault: str) -> None:
    """SFF-914."""
    if fault == "first row is no key row":
        plan, index = changed(form="group"), 1
        plan.cameras[1].rows[0].fields = {"flags": "0"}
    else:
        plan, index = takes.dead_short(), 3
        plan.cameras[3].form = "intra"
        plan.cameras[3].rows[100].fields = {"flags": str(takes.KEY | takes.MISSING)}
    assert_refused(opened(plan).cameras[index], "bad_metadata")


# ---------------------------------------------------------------- the camera label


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


USB = [device(i, f"Cam {name}") for i, name in enumerate(("Zero", "One", "Two", "Three"))]
INFO = f"{take().recording}_info.json"


def test_label_from_the_capture_info(opened: Open) -> None:
    """T-PLAY-83."""
    plan = take()
    own = [cam.label for cam in plan.cameras]
    plan.files = {INFO: capture_info(plan, [device(0, "USB Camera"), device(1, None), None, device("3", "Cam Three")])}
    o = opened(plan)
    assert [c.label for c in o.cameras] == ["Camera 0 · USB Camera", *own[1:]]
    assert [c.tile_label for c in o.cameras] == ["Cam 0 · USB Camera", *own[1:]]
    assert o.take.warnings == []

    plan.files = {INFO: capture_info(plan, [USB[0], device(1, "  "), device(-1, "Cam Two"), USB[0]])}
    o = opened(plan)
    assert [c.label for c in o.cameras] == ["Camera 0 · Cam Zero", own[1], own[2], "Camera 0 · Cam Zero"]
    assert "duplicate_label" not in o.take.warnings


@pytest.mark.parametrize(
    "fault", ["none", "not_json", "uuid", "kind", "major", "version", "configs", "key_origin", "size", "folder", "slash", "backslash", "no_manifest"]
)
def test_capture_info_that_is_not_usable(opened: Open, fault: str) -> None:
    """T-PLAY-84: each camera shows its own label, with no warning."""
    plan = take()
    other = {
        "uuid": {"take_uuid": "f" * 32}, "kind": {"skellyspecs": "processing_info"}, "major": {"format_version": "3.0.0"},
        "version": {"format_version": "2.0"}, "configs": {"camera_configs": [1, 2]}, "key_origin": {"key_origin": "guess"},
        "size": {"writer": "x" * 2**24},  # more than 16 MiB
    }.get(fault, {})
    plan.files = {} if fault in ("none", "folder") else {INFO: b"{" if fault == "not_json" else capture_info(plan, USB, **other)}
    if fault == "no_manifest":
        plan.manifest = "none"
    if fault in ("slash", "backslash"):
        # the name leads to a usable file in the media folder
        name = MEDIA + ("/" if fault == "slash" else "\\") + plan.recording
        plan.files = {f"{MEDIA}/{INFO}": plan.files[INFO], "recording_manifest.json": json.dumps(takes.manifest(plan) | {"recording_name": name}).encode()}
    if fault == "folder":
        plan.folders = [INFO]  # a read of it fails
    o = opened(plan)
    labels, warnings = [c.label for c in o.cameras], o.take.warnings
    assert labels == [cam.label for cam in plan.cameras]
    assert warnings == (["manifest_missing"] if fault == "no_manifest" else [])


@pytest.mark.parametrize("origin", ["computed", "confirmed_by_user", "provisional", "assigned"])
def test_usable_capture_info(opened: Open, origin: str) -> None:
    """The files of the test above without the fault. SFF-752: the four origins of a key."""
    plan = take()
    plan.files = {INFO: capture_info(plan, USB, key_origin=origin)}
    assert [c.label for c in opened(plan).cameras] == ["Camera 0 · Cam Zero", "Camera 1 · Cam One", "Camera 2 · Cam Two", "Camera 3 · Cam Three"]


# ---------------------------------------------------------------- a damaged picture


def test_a_jpeg_that_does_not_decode(opened: Open) -> None:
    """T-PLAY-74: only that frame is lost."""
    plan = take()
    plan.cameras[1].rows[30].payload = b"\xff\xd8" + bytes(len(jpeg(256 + 30)) - 2)
    camera = opened(plan).cameras[1]
    with pytest.raises(FrameError) as error:
        camera.read(30)
    assert error.value.index == 30
    assert [frame is None for frame in camera.frames(errors="skip")] == [k == 30 for k in range(120)]
    assert camera.state == "finished"

