"""Owned desktop backend: announce readiness and stop when its parent releases stdin."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
import errno
from http.client import HTTPException
import json
import os
import socket
import sys
import threading
from urllib.request import ProxyHandler, build_opener

from fastapi import FastAPI
import uvicorn


def run_desktop_server(app: FastAPI, *, port: int = 0) -> None:
    """Serve loopback HTTP/WS until the desktop parent sends shutdown or closes stdin.

    The ready line is emitted only after ASGI lifespan startup and socket binding.
    `port=0` takes any free port and never attaches to another server.
    Another `port` is the first choice, and the same app that runs there already is used: EL-17 and EL-18 of specs/electron.md.
    """
    listener = _listen(app, port)
    if isinstance(listener, int):
        _use_running_server(listener)
    else:
        asyncio.run(_serve(app, listener))


async def _serve(app: FastAPI, listener: socket.socket) -> None:
    listener.setblocking(False)
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="info", timeout_graceful_shutdown=5))
    loop = asyncio.get_running_loop()

    def stop() -> None:
        if not loop.is_closed():
            loop.call_soon_threadsafe(setattr, server, "should_exit", True)

    _when_parent_stops(stop)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        while not server.started and not task.done():
            await asyncio.sleep(0.01)
        if server.started and not server.should_exit:
            _tell_ready(port)
        await task
    finally:
        listener.close()


def _listen(app: FastAPI, preferred: int) -> socket.socket | int:
    """A listening socket, or the port where the same app runs already."""
    for port in (*range(preferred, min(preferred + 50, 65536)), 0) if preferred else (0,):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform != "win32":
            # Without it, the closed connections of the last run keep the port for a while. On Windows it would share a port in use.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", port))
            listener.listen(128)
            return listener
        except OSError as error:
            listener.close()
            if port == 0:
                raise
            # Windows also refuses ports that it reserves for itself. No server answers there, and each question takes 2 seconds.
            if error.errno == errno.EADDRINUSE and _runs_on(app, port):
                return port
    raise AssertionError("port 0 returns or raises")


def _runs_on(app: FastAPI, port: int) -> bool:
    try:
        with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/openapi.json", timeout=2) as answer:
            info = json.load(answer)["info"]
            return (info["title"], info["version"]) == (app.title, app.version)
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return False


def _use_running_server(port: int) -> None:
    """Stand in for the server of another process, until the parent stops or that server ends."""
    stopped = threading.Event()
    _when_parent_stops(stopped.set)
    _tell_ready(port)
    while not stopped.wait(1):
        try:
            # Only a connection: a server that is busy does not answer in time, and it has not ended.
            socket.create_connection(("127.0.0.1", port), timeout=5).close()
        except ConnectionRefusedError:
            sys.exit("The server that this app used has ended")
        except OSError:
            pass


def _tell_ready(port: int) -> None:
    print(json.dumps({"event": "freemocap_ready", "url": f"http://127.0.0.1:{port}", "pid": os.getpid()}), flush=True)


def _when_parent_stops(stop: Callable[[], None]) -> None:
    def receive_control() -> None:
        try:
            for line in sys.stdin:
                try:
                    command = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if command == {"command": "shutdown"}:
                    break
        finally:
            stop()

    threading.Thread(target=receive_control, daemon=True, name="DesktopParentControl").start()
