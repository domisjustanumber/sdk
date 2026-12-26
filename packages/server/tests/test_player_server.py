"""The player in the program of an app: the restart of T-SRV-5, T-SRV-9 and T-SRV-16 of specs/player.md."""

import asyncio
import os
import random
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import cbor2
import httpx
import pytest
import takes
from marks import read_number
from player_pages import read_jpeg
from takes import take, write
from test_player_routes import mixed_forms
from websockets.asyncio.client import connect

CANCELLED = 3000


@contextmanager
def running(root: Path, *options: str) -> Iterator[tuple[str, str]]:
    """The address of the app, and that of the player."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("player_server.py")), str(port), str(root), *options])
    try:
        end = time.monotonic() + 20
        while True:
            assert process.poll() is None, "the server ended"
            try:
                player = httpx.get(f"http://127.0.0.1:{port}/player").json()
                break
            except httpx.TransportError:
                assert time.monotonic() < end, "the server does not start"
                time.sleep(0.05)
        yield f"127.0.0.1:{port}", player
    finally:
        process.kill()
        process.wait()


def test_srv_5_restart(tmp_path: Path) -> None:
    write(tmp_path / "take", mixed_forms())
    seen = []
    for _ in range(2):
        with running(tmp_path) as (_, player), httpx.Client(base_url=player) as client:
            answers = [client.get("/take")]
            for file, last in zip(answers[0].json()["files"], ("source/1.m4s", "source/7.m4s", "source/frame/7.jpg"), strict=True):
                parts = ["table.json", last] if file["kind"] == "jpeg" else ["table.json", last, "source/init.mp4", "320/frame/17.jpg"]
                answers += [client.get(f"/take/{file['id']}/{part}") for part in parts]
            assert {answer.status_code for answer in answers} == {200}
            seen.append([answer.content for answer in answers])
    assert seen[0] == seen[1]


def test_srv_16_the_app_is_busy(tmp_path: Path) -> None:
    """A thread of the app runs Python with no pause. A server that needs Python for each frame gives about 23 each second."""
    write(tmp_path / "take", take(12, 50))
    with running(tmp_path, "busy") as (_, player), httpx.Client(base_url=player, timeout=30) as client:
        files = client.get("/take").json()["files"]
        begin = time.monotonic()
        for k in range(50):
            for file in files:
                assert client.get(f"/take/{file['id']}/source/frame/{k}.jpg").status_code == 200
        assert time.monotonic() - begin <= 5


@pytest.mark.bench
def test_srv_9_the_live_messages_keep_their_time(tmp_path: Path) -> None:
    """10 files play, and the page jumps in 2 more, as JPEGs that the server makes. It cancels half of its requests.

    At the same time it opens a recording of 5 minutes, again and again.
    """
    plan = take(12, 90)
    for cam in plan.cameras:
        cam.form, cam.size, cam.index = "group", (1920, 1080), 0
    write(tmp_path / "take", plan)
    long = take(12, 9000)
    picture = takes.payloads(take(1, 1).cameras[0])[0][0]
    for cam in long.cameras:
        for row in cam.rows:
            row.payload = picture
    write(tmp_path / "long", long)

    async def play(client: httpx.AsyncClient, address: Callable[[int], str], count: int, end: float) -> int:
        chance, done, k = random.Random(count), 0, 0
        while time.monotonic() < end:
            request = asyncio.create_task(client.get(address(k % count)))
            if chance.random() < 0.5:
                await asyncio.sleep(chance.random() * 0.02)
                request.cancel()
                await asyncio.gather(request, return_exceptions=True)
            else:
                assert (await request).status_code == 200
                done += 1
            k += 1
        return done

    async def page(host: str, player: str) -> tuple[list[float], list[int]]:
        late, ready = [], asyncio.Event()

        async def listen() -> None:
            async with connect(f"ws://{host}/websocket/connect") as socket_:
                async for message in socket_:
                    late.append(cbor2.loads(message)["late"])
                    ready.set()

        limits = httpx.Limits(max_connections=20)
        async with httpx.AsyncClient(base_url=player, limits=limits, timeout=30) as client:
            listener = asyncio.create_task(listen())
            await ready.wait()
            files = (await client.get("/take")).json()["files"]
            end = time.monotonic() + 10
            plays = [play(client, lambda k, f=f: f"/take/{f['id']}/source/{k}.m4s", 6, end) for f in files[:10]]
            plays += [play(client, lambda k, f=f: f"/take/{f['id']}/1920/frame/{k * 37 % 90}.jpg", 90, end) for f in files[10:]]
            plays.append(play(client, lambda k: "/long", 1, end))
            done = await asyncio.gather(*plays)
            listener.cancel()
        return late, done

    with running(tmp_path) as addresses:
        late, done = asyncio.run(page(*addresses))
    print(f"\n{len(late)} messages, the latest {1000 * max(late):.0f} ms late; answers for each file: {done}")
    assert len(late) >= 280
    assert min(done) > 0
    assert max(late) <= 0.1


@pytest.mark.bench
def test_srv_9_cancelled_requests_do_not_hold_the_next_one(tmp_path: Path) -> None:
    """SRV-16. A server that makes them all needs more than twice the limit, even when each core makes them."""
    plan = take(1, 600)
    plan.cameras[0].form, plan.cameras[0].size = "group", (1920, 1080)
    write(tmp_path / "take", plan)
    with running(tmp_path) as (_, player), httpx.Client(base_url=player, timeout=60) as client:
        base = f"/take/{client.get('/take').json()['files'][0]['id']}"
        name, port = player.removeprefix("http://").split(":")
        order = random.Random(4).sample(range(600), 600)
        begin = time.monotonic()
        for k in order[:20]:
            assert client.get(f"{base}/1920/frame/{k}.jpg").status_code == 200
        alone = (time.monotonic() - begin) / 20
        limit = CANCELLED * alone / os.cpu_count() / 2
        order = [k for k in order[20:] if k != 299] * 10
        for start in range(0, CANCELLED, 50):
            sockets = []
            for k in order[start : start + 50]:
                sockets.append(socket.create_connection((name, int(port))))
                sockets[-1].sendall(f"GET {base}/1920/frame/{k}.jpg HTTP/1.1\r\nHost: {name}:{port}\r\n\r\n".encode())
            for one in sockets:
                one.close()
        begin = time.monotonic()
        answer = client.get(f"{base}/1920/frame/299.jpg")
        seconds = time.monotonic() - begin
    print(f"\none answer: {1000 * alone:.0f} ms; the next answer after {CANCELLED} cancelled requests: {seconds:.1f} s, limit {limit:.1f} s")
    assert read_number(read_jpeg(answer.content)) == 299
    assert seconds <= limit
