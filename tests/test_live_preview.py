"""The local UI's live preview: GET /preview starts the public website beside it on the next
free port and sends the browser there. No server is started here: the child process and the
port checks are stand-ins."""

from __future__ import annotations

import os
import socket

import pytest
from fastapi.testclient import TestClient

from trailscout.web import preview


@pytest.fixture
def fresh(monkeypatch):
    """preview.py with no preview started, nothing registered at exit and a short wait."""
    monkeypatch.setattr(preview, "_proc", None)
    monkeypatch.setattr(preview, "_port", None)
    monkeypatch.setattr(preview, "_stop_registered", True)
    monkeypatch.setattr(preview, "READY_TIMEOUT_S", 2.0)
    monkeypatch.setattr(preview.time, "sleep", lambda _s: None)
    return preview


class FakeChild:
    """A stand-in for the preview process: running, or exited with `code`."""

    def __init__(self, args, code=None):
        self.args = args
        self.returncode = code

    def poll(self):
        return self.returncode


def client():
    from trailscout.web import app as web_app

    return TestClient(web_app.app, follow_redirects=False)


def test_the_local_page_links_to_the_preview_and_the_public_page_hides_it():
    page = client().get("/").text
    assert 'id="live-preview"' in page and 'href="/preview"' in page and 'target="_blank"' in page
    script = client().get("/static/app.js").text
    assert '$("live-preview").classList.toggle("hidden", Boolean(opts.public))' in script


def test_preview_sends_the_browser_to_the_public_site_on_the_next_port(monkeypatch):
    asked = []
    monkeypatch.setattr(preview, "start", lambda port: asked.append(port) or port + 1)
    r = client().get("/preview")
    assert r.status_code == 303
    assert r.headers["location"] == f"http://127.0.0.1:{asked[0] + 1}/"


def test_preview_says_why_when_it_cannot_start(monkeypatch):
    def fail(_port):
        raise preview.PreviewError("no free port from 8001 to 8020")
    monkeypatch.setattr(preview, "start", fail)
    r = client().get("/preview")
    assert r.status_code == 503
    assert r.text == "The live preview didn't start: no free port from 8001 to 8020."


def test_the_public_site_has_no_preview(monkeypatch):
    monkeypatch.setenv("TRAIL_SCOUT_PUBLIC", "1")
    monkeypatch.setattr(preview, "start", lambda _port: pytest.fail("the public site started a preview"))
    assert client().get("/preview").status_code == 404


def test_start_skips_a_busy_port_and_starts_the_public_site_on_the_next(fresh, monkeypatch):
    started = []

    def popen(args, cwd):
        started.append(args)
        return FakeChild(args)
    monkeypatch.setattr(preview.subprocess, "Popen", popen)
    monkeypatch.setattr(preview, "port_is_free", lambda port: port != 8001)
    monkeypatch.setattr(preview, "is_public_trailscout", lambda port: bool(started) and port == 8002)

    assert preview.start(8000) == 8002
    args = started[0]
    assert args[1].endswith("main.py") and args[2:4] == ["ui", "--public"]
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert args[args.index("--port") + 1] == "8002"
    assert args[args.index("--stop-with") + 1] == str(os.getpid())

    assert preview.start(8000) == 8002   # a second click uses the running preview
    assert len(started) == 1


def test_start_uses_a_public_trailscout_already_running(fresh, monkeypatch):
    monkeypatch.setattr(preview.subprocess, "Popen", lambda *a, **k: pytest.fail("started a second one"))
    monkeypatch.setattr(preview, "is_public_trailscout", lambda port: port == 8001)
    assert preview.start(8000) == 8001


def test_start_reports_a_preview_that_exits(fresh, monkeypatch):
    monkeypatch.setattr(preview.subprocess, "Popen", lambda args, cwd: FakeChild(args, code=1))
    monkeypatch.setattr(preview, "port_is_free", lambda port: True)
    monkeypatch.setattr(preview, "is_public_trailscout", lambda port: False)
    with pytest.raises(preview.PreviewError, match="exited with code 1"):
        preview.start(8000)


def test_start_gives_up_when_no_port_is_free(fresh, monkeypatch):
    monkeypatch.setattr(preview, "port_is_free", lambda port: False)
    monkeypatch.setattr(preview, "is_public_trailscout", lambda port: False)
    with pytest.raises(preview.PreviewError, match="no free port from 8001 to 8020"):
        preview.start(8000)


def test_a_port_in_use_is_not_free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not preview.port_is_free(s.getsockname()[1])


def test_a_server_on_all_interfaces_is_not_free():
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        s.listen()
        assert not preview.port_is_free(s.getsockname()[1])


def test_a_port_just_let_go_of_is_free_again():
    """The preview restarted after the local UI did: its old port is in TIME_WAIT, which
    uvicorn binds over, so the preview keeps its port."""
    listener = socket.socket()
    # As uvicorn's listener does. Linux binds over a port in TIME_WAIT only when both the old
    # socket and the new one ask to; macOS lets the new one alone decide.
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    visitor = socket.create_connection(("127.0.0.1", port))
    served, _ = listener.accept()
    served.close()                     # the server closes first, so its side waits in TIME_WAIT
    visitor.recv(1)
    visitor.close()
    listener.close()
    assert preview.port_is_free(port)
