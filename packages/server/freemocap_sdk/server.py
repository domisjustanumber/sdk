"""Core's server composition pattern with application-owned routes and lifecycle."""
from __future__ import annotations

import json
import mimetypes
import os
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from fastapi import APIRouter, FastAPI, WebSocket, WebSocketDisconnect
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import PlainTextResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Lifespan, Receive, Scope, Send

from freemocap_sdk._send_serializer import SendSerializer
from freemocap_sdk.stream import encode_message


class Connection:
    """One writer per connection; receive_json also handles client heartbeats."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self._sender = SendSerializer(websocket)

    async def send_bytes(self, data: bytes) -> None:
        if not await self._sender.send_raw_bytes(data):
            raise WebSocketDisconnect()

    async def send_message(self, kind: str, payload: Mapping[str, Any] | None = None,
                           *, timestamp: float = 0.0, sequence: int = 0, version: int = 0) -> None:
        await self.send_bytes(encode_message(kind, payload, timestamp=timestamp,
                                             sequence=sequence, version=version))

    async def receive_json(self) -> Any:
        while True:
            text = await self.websocket.receive_text()
            if text.startswith("ping"):
                await self._sender.send_raw_text("pong")
            elif text != "pong":
                return json.loads(text)


WebSocketHandler = Callable[[Connection], Awaitable[None]]


class _AllowedHosts:
    """APP-1 of specs/app-server.md. Starlette's TrustedHostMiddleware cannot read an IPv6 host such as `[::1]:8006`."""

    def __init__(self, app: ASGIApp, hosts: Sequence[str]) -> None:
        self.app = app
        self.hosts = frozenset(hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            host = dict(scope["headers"]).get(b"host", b"").decode("latin-1")
            if re.sub(r":\d+$", "", host) not in self.hosts:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await PlainTextResponse("Unknown host", status_code=400)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class _UiFiles(StaticFiles):
    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        # Without this, a browser may show the old page for days after an update of the app.
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(*, title: str, version: str = "0.1.0", routers: Sequence[APIRouter] = (),
               lifespan: Lifespan[FastAPI] | None = None,
               allowed_origins: Sequence[str] = (),
               allowed_hosts: Sequence[str] = ("localhost", "127.0.0.1", "[::1]"),
               ui_folder: str | os.PathLike[str] | None = None,
               websocket_handler: WebSocketHandler | None = None) -> FastAPI:
    """Compose a server without starting cameras, tasks, telemetry, or domain state.

    Routers carry their own prefixes. The application's lifespan owns its resources.
    The SDK accepts and closes each WebSocket; the handler owns its update loop.
    `allowed_hosts` and `ui_folder` (a built page, served at `/`): specs/app-server.md.
    `run_desktop_server` compares `title` and `version` with a server that runs already.
    """
    app = FastAPI(title=title, version=version, lifespan=lifespan)
    if allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(allowed_origins),
                           allow_methods=["*"], allow_headers=["*"],
                           expose_headers=["ETag", "Accept-Ranges", "Content-Range"])
    app.add_middleware(_AllowedHosts, hosts=allowed_hosts)
    for router in routers:
        app.include_router(router)

    @app.websocket("/websocket/connect")
    async def connect(websocket: WebSocket) -> None:
        # CORS middleware does not enforce WebSocket origins.
        origin = websocket.headers.get("origin")
        if origin and allowed_origins and "*" not in allowed_origins and origin not in allowed_origins:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        connection = Connection(websocket)
        close_code = 1000
        try:
            if websocket_handler is not None:
                await websocket_handler(connection)
            else:
                while True:
                    await connection.receive_json()
        except WebSocketDisconnect:
            pass
        except (json.JSONDecodeError, UnicodeDecodeError):
            close_code = 1008
        except Exception:
            close_code = 1011
            raise
        finally:
            if connection._sender.is_connected:
                await websocket.close(code=close_code)

    if ui_folder is not None:
        # Python takes these types from the Windows registry, where another program can have changed them.
        # A browser runs no script that comes as text/plain.
        for suffix, kind in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"), (".wasm", "application/wasm")):
            mimetypes.add_type(kind, suffix)
        app.mount("/", _UiFiles(directory=ui_folder, html=True))
    return app


def run_server(app: FastAPI, *, host: str = "127.0.0.1", port: int) -> None:
    """Run the composed application; Uvicorn drives its ASGI lifespan."""
    import uvicorn
    uvicorn.run(app, host=host, port=port)
