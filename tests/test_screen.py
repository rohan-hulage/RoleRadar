"""The screens for forms on a computer that has none. A small stand-in plays the part of the screen."""

import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.websockets import WebSocketDisconnect

from roleradar import screen
from roleradar.apply import Outcome
from roleradar.screen import ScreenError, Screens
from tests.test_api import FORM, agent, apply_run, client, jobs, ready, search  # noqa: F401

needs_socket_files = pytest.mark.skipif(sys.platform == "win32", reason="Only used on Linux.")


@pytest.fixture
def no_screen(client, monkeypatch):  # noqa: F811
    """A computer without a screen. What is sent to the screen comes back in capitals."""
    monkeypatch.setattr(screen, "is_needed", lambda: True)
    monkeypatch.setattr(screen.shutil, "which", lambda name: name)
    monkeypatch.setattr(screen, "VIEWER", Path(tempfile.gettempdir()))
    stopped = []

    def start(path):
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(path))
        server.listen()

        def answer():
            try:
                connection, _ = server.accept()
            except OSError:  # Nobody looked at the form.
                return
            with connection:
                connection.sendall(b"RFB 003.008\n")
                while data := connection.recv(100):
                    connection.sendall(data.upper())

        threading.Thread(target=answer, daemon=True).start()
        return SimpleNamespace(terminate=lambda: stopped.append(path), wait=lambda _: server.close()), ":7"

    monkeypatch.setattr(screen, "_start", start)
    return stopped


def until(condition):
    for _ in range(250):
        if found := condition():
            return found
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


def test_a_computer_with_a_screen_needs_no_other(monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "darwin")
    with Screens().open("job") as shown:
        assert shown is None
    monkeypatch.setattr(screen.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    assert not screen.is_needed()
    monkeypatch.delenv("DISPLAY")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert screen.is_needed()


def test_without_the_programs_for_it_you_are_told_to_apply_yourself(monkeypatch):
    monkeypatch.setattr(screen, "is_needed", lambda: True)
    monkeypatch.setattr(screen.shutil, "which", lambda _: None)
    with pytest.raises(ScreenError, match="Apply on the site yourself"), Screens().open("job"):
        pass


@needs_socket_files
def test_a_form_that_opens_while_the_app_closes_is_closed_at_once(no_screen):
    screens = Screens()
    with screens.open("one") as one:
        assert screens.find("one") is one and not one.closed.is_set()
        screens.close_all()
        assert one.closed.is_set()
        with screens.open("two") as two:
            assert two.closed.is_set()
    assert screens.find("one") is None and len(no_screen) == 2


@needs_socket_files
def test_you_see_and_use_the_form_on_a_page(ready, agent, no_screen):  # noqa: F811
    agent.outcomes[FORM] = Outcome(note="Not sent.", questions=["Notice period?"])
    search(ready)
    apply_run(ready)
    job_id = jobs(ready)["Quill"]["job_id"]
    ready.post(f"/api/jobs/{job_id}/form")
    until(lambda: agent.calls[-1][0] == "for you" and agent.display)
    form = jobs(ready)["Quill"]["form"]
    assert (form["open"], form["window"], agent.display) == (True, f"/form/{job_id}", ":7")
    run = next(run for run in ready.get("/api/runs").json() if run["kind"] == "form" and run["status"] == "running")
    assert ready.get(f"/api/runs/{run['run_id']}").json()["window"] == f"/form/{job_id}"

    address = f"/api/jobs/{job_id}/form/screen"
    for headers in ({"origin": "https://other.example"}, {"host": "other.example"}):
        with pytest.raises(WebSocketDisconnect), ready.websocket_connect(address, headers=headers):
            pass
    with pytest.raises(WebSocketDisconnect), ready.websocket_connect("/api/jobs/other/form/screen"):
        pass
    with ready.websocket_connect(address, headers={"origin": "http://localhost:8000", "host": "localhost"}) as page:
        assert page.receive_bytes() == b"RFB 003.008\n"
        page.send_bytes(b"typed")
        assert page.receive_bytes() == b"TYPED"

    assert ready.delete(f"/api/jobs/{job_id}/form").status_code == 204
    until(lambda: not jobs(ready)["Quill"]["form"]["open"])
    form = jobs(ready)["Quill"]["form"]
    assert (form["started"], form["window"]) == (True, None)
    assert ready.delete(f"/api/jobs/{job_id}/form").status_code == 204  # Closing it twice changes nothing.
