"""The host rule and the UI folder of `create_app`: APP-1 and APP-2 of specs/app-server.md."""

import mimetypes
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi import APIRouter, WebSocketDisconnect
from fastapi.testclient import TestClient

from freemocap_sdk.server import create_app


def assert_live(client: TestClient) -> None:
    with client.websocket_connect("ws://localhost/websocket/connect") as socket:
        socket.send_text("ping")
        assert socket.receive_text() == "pong"


def test_app_1_only_this_computer() -> None:
    router = APIRouter()
    router.add_api_route("/state", lambda: {"ready": True})
    with TestClient(create_app(title="test", routers=[router]), base_url="http://localhost") as client:
        for host in ("localhost", "localhost:8006", "127.0.0.1", "127.0.0.1:8006", "[::1]:8006"):
            assert client.get("/state", headers={"host": host}).status_code == 200, host
        for host in ("evil.example", "192.168.1.20:8006", "localhost.evil.example", "127.0.0.1.evil.example", ""):
            assert client.get("/state", headers={"host": host}).status_code == 400, host
        assert_live(client)
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("ws://evil.example/websocket/connect"):
            pass
    with TestClient(create_app(title="test", routers=[router], allowed_hosts=["studio.example"]), base_url="http://studio.example") as client:
        assert client.get("/state").status_code == 200
        assert client.get("/state", headers={"host": "evil.example"}).status_code == 400


def test_app_2_ui_folder(tmp_path: Path) -> None:
    mimetypes.add_type("text/plain", ".js")  # As a program that changed the Windows registry.
    ui = tmp_path / "ui"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<title>page</title>", encoding="utf-8")
    (ui / "assets" / "app.js").write_text("run()", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")
    router = APIRouter()
    router.add_api_route("/state", lambda: {"ready": True})
    app = create_app(title="test", routers=[router], ui_folder=ui)
    with TestClient(app, base_url="http://localhost") as client:
        assert_live(client)
        assert client.get("/").text == "<title>page</title>"
        assert client.get("/").headers["content-type"].startswith("text/html")
        assert client.get("/assets/app.js").text == "run()"
        assert "javascript" in client.get("/assets/app.js").headers["content-type"]
        for address in ("/", "/assets/app.js"):
            assert client.get(address).headers["cache-control"] == "no-cache", "after an update of the app, the old page must not stay"
        assert client.get("/state").json() == {"ready": True}, "the routes come before the UI"
        absolute = quote((tmp_path / "secret.txt").as_posix(), safe="")
        for address in ("none.js", "../secret.txt", "%2e%2e/secret.txt", "..%2fsecret.txt", "..%5csecret.txt", "assets/%2e%2e/%2e%2e/secret.txt", absolute):
            response = client.get("/" + address)
            assert response.status_code == 404, address
            assert "SECRET" not in response.text
        assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    with TestClient(create_app(title="test"), base_url="http://localhost") as client:
        assert client.get("/").status_code == 404
