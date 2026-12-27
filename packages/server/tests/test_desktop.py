from contextlib import contextmanager
from queue import Queue
from threading import Thread
import json
from pathlib import Path
import socket
import subprocess
import sys
from urllib.request import urlopen
from urllib.parse import urlparse

import pytest


@pytest.mark.parametrize("explicit_shutdown", [True, False])
def test_owned_backend_readiness_and_shutdown(tmp_path, explicit_shutdown):
    marker = tmp_path / "lifecycle.txt"
    child = subprocess.Popen([sys.executable, str(Path(__file__).with_name("desktop_fixture.py")), str(marker)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    try:
        lines = Queue()
        Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True).start()
        ready = json.loads(lines.get(timeout=15))
        assert ready["event"] == "freemocap_ready"
        # Windows virtualenv python.exe can delegate to a second interpreter process.
        assert ready["pid"] > 0
        assert marker.read_text() == "started"
        assert json.load(urlopen(ready["url"] + "/status", timeout=5)) == {"ready": True}
        if explicit_shutdown:
            child.stdin.write('{"command":"shutdown"}\n')
            child.stdin.flush()
        child.stdin.close()
        assert child.wait(timeout=10) == 0, child.stderr.read()
        assert marker.read_text() == "stopped"
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", urlparse(ready["url"]).port)) != 0
    finally:
        if child.stdin and not child.stdin.closed:
            child.stdin.close()
        if child.poll() is None:
            child.kill()
            child.wait()


# The port and the server that runs already: EL-17 and EL-18 of specs/electron.md.


class Desktop:
    def __init__(self, folder, name, port, version="1.0"):
        self.marker = folder / f"{name}.txt"
        self.process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("desktop_fixture.py")), str(self.marker), str(port), version],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        lines = Queue()
        Thread(target=lambda: lines.put(self.process.stdout.readline()), daemon=True).start()
        try:
            self.url = json.loads(lines.get(timeout=20))["url"]
        except BaseException:
            self.process.kill()
            raise
        self.port = urlparse(self.url).port

    def stop(self):
        if not self.process.stdin.closed:
            self.process.stdin.close()
        return self.process.wait(timeout=10)


@pytest.fixture
def start(tmp_path):
    started = []

    def start(name, port, version="1.0"):
        started.append(Desktop(tmp_path, name, port, version))
        return started[-1]
    yield start
    for desktop in reversed(started):
        desktop.process.kill()
        desktop.process.wait()


@pytest.fixture
def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def other_program(port):
    """It takes connections and never answers."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
        listener.listen()
        yield


def test_el_17_the_same_port_after_a_restart(start, port):
    first = start("first", port)
    assert first.port == port
    with socket.create_connection(("127.0.0.1", port)):  # An open page: on Linux its connection keeps the port for a while.
        first.stop()
    assert start("second", port).port == port


def test_el_17_the_next_port_when_another_program_has_it(start, port):
    with other_program(port):
        assert port < start("first", port).port < port + 50


def test_el_17_the_next_port_for_another_version(start, port):
    first = start("first", port)
    second = start("second", port, "2.0")
    assert second.port > port
    assert second.marker.read_text() == "started"
    assert first.stop() == 0


def test_el_18_the_same_app_uses_the_server_that_runs(start, port):
    first = start("first", port)
    second = start("second", port)
    assert second.url == first.url
    assert not second.marker.exists(), "no second server starts, so nothing opens the cameras twice"
    assert second.stop() == 0
    assert json.load(urlopen(first.url + "/status", timeout=5)) == {"ready": True}, "the stop of the second app leaves the server"
    third = start("third", port)
    assert first.stop() == 0
    assert third.process.wait(timeout=10) != 0, "the end of the server ends the program that used it"
