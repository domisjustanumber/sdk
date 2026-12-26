"""Files that change, and files that the server lets go: T-SRV-6 and T-SRV-10 of specs/player.md."""

import asyncio
import os
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil
import pytest
import takes
from httpx import AsyncClient
from player_pages import Pages
from takes import Plan, take, write
from test_player_routes import addresses, mixed_forms

from freemocap_sdk.player import PlayerServer, Source

Serve = Callable[..., Pages]


def longer(video: Path, timing: Path) -> None:
    with video.open("ab") as file:
        file.write(b"\xec\x80")  # an empty element: the file stays readable


def same_size_and_time(video: Path, timing: Path) -> None:
    """Another file in its place, with other bytes, the same size and the same change time."""
    stat, data = video.stat(), video.read_bytes()
    other = video.with_name("other")
    other.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    os.utime(other, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    other.replace(video)


def edited_in_place(video: Path, timing: Path) -> None:
    stat = video.stat()
    with video.open("r+b") as file:
        file.seek(-1, os.SEEK_END)
        file.write(b"\0")
    os.utime(video, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))


CHANGES = {
    "longer": longer,
    "shorter": lambda video, timing: os.truncate(video, video.stat().st_size - 100),
    "gone": lambda video, timing: video.unlink(),
    "same size and time": same_size_and_time,
    "edited in place": edited_in_place,
    "timing longer": lambda video, timing: timing.write_bytes(timing.read_bytes() + b"# end rows=1\n"),
    "timing gone": lambda video, timing: timing.unlink(),
}


@pytest.mark.parametrize(
    ("change", "released"),
    # Windows does not let another program replace or delete a file that the server holds open
    [(change, True) for change in CHANGES] + [(change, False) for change in ("longer", "edited in place", "timing longer")],
)
@pytest.mark.parametrize("form", ["jpeg", "group"])
def test_srv_6_a_changed_file(tmp_path: Path, serve: Serve, form: str, change: str, released: bool) -> None:
    plan = take(2, 20)
    for cam in plan.cameras:
        cam.form = form
    built = write(tmp_path / "take", plan)
    pages = serve(take=tmp_path / "take")
    names = [name for name in addresses(pages, "take") if name.startswith(pages.file("take", 0))]
    other = pages.file("take", 1)
    old = pages.file("take", 0)
    for name in names:
        pages.get(name)
    if released:
        pages.player.release("take")
    CHANGES[change](built[0].video, built[0].timing)
    for name in names:
        pages.refuses(name, reason="file_changed")
    pages.get(other, "table.json")
    after = pages.describe("take")
    assert old.partition("/")[2] not in [file["id"] for file in after["files"]]
    for name in names:
        pages.refuses(name, reason="file_changed")


def running(rows: int, form: str) -> Plan:
    """A take that is still recording, with `rows` groups of frames."""
    plan = takes.unfinished()
    for cam in plan.cameras:
        cam.cut_in_block, cam.torn, cam.rows, cam.form, cam.fit = None, "", takes.camera(cam.index).rows[:rows], form, None
    return plan


@pytest.mark.parametrize("plan", [lambda rows: take(4, rows), lambda rows: running(rows, "group")], ids=["finished", "unfinished"])
def test_srv_6_a_replaced_take(tmp_path: Path, serve: Serve, plan: Callable[[int], Plan]) -> None:
    """A longer recording in the same folder: the old address never gives a byte of it."""
    write(tmp_path / "take", plan(20))
    write(tmp_path / "new", plan(30))
    pages = serve(take=tmp_path / "take")
    names = addresses(pages, "take")
    pages.player.release("take")
    shutil.rmtree(tmp_path / "take")
    shutil.copytree(tmp_path / "new", tmp_path / "take")
    for name in names:
        pages.refuses(name, reason="file_changed")
    assert len(pages.describe("take")["frameTimes"]) == 30


def grow(built: list[takes.Built], full: list[takes.Built]) -> None:
    for part, whole in zip(built, full, strict=True):
        for now, then in ((part.video, whole.video), (part.timing, whole.timing)):
            before, after = now.read_bytes(), then.read_bytes()
            assert after.startswith(before)
            with now.open("ab") as file:
                file.write(after[len(before) :])


def growing(folder: Path, form: str, *, end: bool = False) -> tuple[list[takes.Built], list[takes.Built]]:
    """A take that is still recording, with 45 rows, and the same take with 60. With `end`, the second one is finished."""
    later = running(60, form)
    if end:
        later.manifest = "finished"
        for cam in later.cameras:
            cam.end, cam.fit = True, [takes.Fit(0, 59, 10_000_000, 33_333_333_333)]
    return write(folder / "take", running(45, form)), write(folder / "full", later)


@pytest.mark.parametrize("end", [False, True], ids=["running", "finished"])
@pytest.mark.parametrize("form", ["jpeg", "intra", "group"])
def test_srv_6_a_take_that_grows(tmp_path: Path, serve: Serve, form: str, end: bool) -> None:
    """The old address keeps its frames and its times, also when the recorder writes the final times at the end."""
    built, full = growing(tmp_path, form, end=end)
    pages = serve(take=tmp_path / "take")
    first = {name: pages.get(name).content for name in addresses(pages, "take")}
    base = pages.file("take")
    for released in (False, True):
        if released:
            pages.player.release("take")
        elif end:
            grow(built, full)
            shutil.copy(tmp_path / "full" / "recording_manifest.json", tmp_path / "take")
        else:
            with built[0].video.open("ab") as file:
                file.write(full[0].video.read_bytes()[built[0].video.stat().st_size :][:50])
        for name, content in first.items():
            assert pages.get(name).content == content, name
        beyond = {"jpeg": "source/frame/45.jpg", "intra": "source/45.m4s", "group": "source/3.m4s"}[form]
        pages.refuses(base, beyond, reason="out_of_range")
    grow(built, full)
    after = pages.describe("take")
    assert (len(after["frameTimes"]), after["unfinished"]) == (60, not end)
    assert base.partition("/")[2] not in [file["id"] for file in after["files"]]
    for name, content in first.items():
        assert pages.get(name).content == content, name
    # a file that became shorter is not the same file
    pages.player.release("take")
    os.truncate(built[0].video, 5000)
    pages.refuses(base, "table.json", reason="file_changed")


def test_srv_2_a_take_that_grows_during_the_description(tmp_path: Path, serve: Serve) -> None:
    """One address never gives two tables."""
    built, full = write(tmp_path / "take", running(20, "group")), write(tmp_path / "full", running(120, "group"))
    pages = serve(take=tmp_path / "take")
    parts = []
    for part, whole in zip(built, full, strict=True):
        text = whole.timing.read_bytes()
        ends = [k + 1 for k, byte in enumerate(text) if byte == ord("\n")]
        blocks = [sum(place) for place in whole.places]
        parts += [(part.video, whole.video.read_bytes(), blocks), (part.timing, text, ends[-120:])]
    asked = threading.Event()

    def record() -> None:
        for k in range(20, 120):
            asked.wait(0.05)
            asked.clear()
            time.sleep(k % 10 * 0.002)
            for path, content, ends in parts:
                with path.open("ab") as file:
                    file.write(content[path.stat().st_size : ends[k]])

    seen: dict[str, bytes] = {}
    with ThreadPoolExecutor(1) as pool:
        recorder = pool.submit(record)
        while not recorder.done():
            asked.set()
            for file in pages.describe("take")["files"]:
                table = pages.get("take", file["id"], "table.json").content
                assert seen.setdefault(file["id"], table) == table
        recorder.result()
    assert len(seen) > 40


def listing(folder: Path) -> list[tuple]:
    return sorted((str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file())


def test_srv_10_after_10_idle_seconds(tmp_path: Path, serve: Serve) -> None:
    """Nobody asks for 10 s: the files are free. The addresses still work, also those of a take that grew."""
    write(tmp_path / "used", mixed_forms())
    write(tmp_path / "moved", mixed_forms())
    built, full = growing(tmp_path, "group")
    write(tmp_path / "busy", take(1, 5))
    before = listing(tmp_path)
    pages = serve(used=tmp_path / "used", moved=tmp_path / "moved", take=tmp_path / "take", busy=tmp_path / "busy")
    first = {name: pages.get(name).content for key in ("used", "moved", "take") for name in addresses(pages, key)}
    assert listing(tmp_path) == before, "the server writes nothing to a recording folder"
    busy = pages.file("busy")
    for _ in range(24):
        time.sleep(0.5)
        pages.get(busy, "source/frame/0.jpg")  # the user looks at another recording
    (tmp_path / "moved").rename(tmp_path / "new name")
    shutil.rmtree(tmp_path / "new name")
    grow(built, full)
    for name, content in first.items():
        if name.startswith("moved/"):
            pages.refuses(name, reason="file_changed")
        else:
            assert pages.get(name).content == content, name


def test_srv_10_release(tmp_path: Path, serve: Serve) -> None:
    write(tmp_path / "take", mixed_forms())
    write(tmp_path / "other", take(1, 5))
    pages = serve(take=tmp_path / "take", other=tmp_path / "other")
    names = addresses(pages, "take")
    for name in names:
        pages.get(name)
    pages.get(pages.file("other"), "table.json")
    pages.player.release("take")
    pages.player.release("take")
    pages.player.release("unknown")
    (tmp_path / "take").rename(tmp_path / "moved")
    pages.refuses(names[0], reason="file_changed")
    (tmp_path / "moved").rename(tmp_path / "take")
    assert pages.get(names[0]).status_code == 200, "the same file is back"
    pages.player.close()
    shutil.rmtree(tmp_path / "take")
    shutil.rmtree(tmp_path / "other")


def test_srv_10_release_during_requests(tmp_path: Path, serve: Serve) -> None:
    write(tmp_path / "take", mixed_forms())
    pages = serve(take=tmp_path / "take")
    names = addresses(pages, "take") * 3
    first = {name: pages.get(name).content for name in set(names)}
    with ThreadPoolExecutor(8) as pool:
        answers = pool.map(pages.get, names)
        for _ in range(20):
            pages.player.release("take")
            time.sleep(0.01)
        for name, answer in zip(names, answers, strict=True):
            assert answer.content == first[name], name
    pages.player.release("take")
    shutil.rmtree(tmp_path / "take")


def test_srv_10_release_on_the_event_loop(tmp_path: Path) -> None:
    """An app calls it on its event loop. It must not wait for an answer of `resolve`, which can need the same loop."""
    write(tmp_path / "take", take(1, 5))
    write(tmp_path / "other", take(1, 5))

    async def app() -> None:
        loop, asked = asyncio.get_running_loop(), asyncio.Event()

        async def find(recording: str) -> Source:
            asked.set()
            await asyncio.sleep(0.2)
            return Source(recording, tmp_path / recording)

        with PlayerServer(lambda recording: asyncio.run_coroutine_threadsafe(find(recording), loop).result(10)) as player:
            async with AsyncClient(base_url=player.url) as client:
                assert (await client.get("/take")).status_code == 200
                asked.clear()
                request = asyncio.create_task(client.get("/other"))
                await asked.wait()
                begin = time.monotonic()
                player.release("other")
                player.release("take")
                assert time.monotonic() - begin < 0.1
                assert (await request).status_code == 200
                shutil.rmtree(tmp_path / "take")

    asyncio.run(app())


def test_srv_10_no_thread_is_left(tmp_path: Path, serve: Serve) -> None:
    write(tmp_path / "take", mixed_forms())
    process, threads = psutil.Process(), []
    before = process.num_threads()
    pages = serve(take=tmp_path / "take")
    names = [name for name in addresses(pages, "take") if "320/frame" in name][::5]
    for _ in range(20):
        for name in names:
            pages.get(name)
        pages.player.release("take")
        threads.append(process.num_threads())
    assert threads[-1] <= max(threads[:3]) + 4
    pages.close()
    assert process.num_threads() <= before + 1
