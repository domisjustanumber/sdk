"""A real server for the tests: `python player_server.py <port> <folder of recordings> [busy]`.

The app is at `port`, and it gives the address of the player at `/player`. With `busy`, a thread of the app runs Python with no pause.

Each folder below is a recording with its own name as ID. The WebSocket sends 30 messages each second and says how late each one is.
"""

import asyncio
import sys
import threading
from pathlib import Path

from fastapi import APIRouter
from freemocap_sdk.player import PlayerServer, Source

from freemocap_sdk.server import Connection, create_app, run_server


async def send_messages(connection: Connection) -> None:
    clock = asyncio.get_running_loop().time
    start, number = clock(), 0
    while True:
        number += 1
        await asyncio.sleep(max(0, start + number / 30 - clock()))
        await connection.send_message("tick", {"late": clock() - start - number / 30})


def work() -> None:
    number = 0
    while True:
        number += 1


if __name__ == "__main__":
    port, root = int(sys.argv[1]), Path(sys.argv[2])
    with PlayerServer({path.name: Source(path.name, path) for path in root.iterdir()}.get) as player:
        router = APIRouter()
        router.add_api_route("/player", lambda: player.url)
        if sys.argv[3:] == ["busy"]:
            threading.Thread(target=work, daemon=True).start()
        run_server(create_app(title="test", routers=[router], websocket_handler=send_messages), port=port)
