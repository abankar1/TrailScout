"""The live preview: the public website (trailscout.fyi) as it would look with this code,
running on this computer beside the local UI.

The local page's "Live preview" link opens GET /preview, which starts the preview on first
use: a second server in public mode, as `python main.py ui --public` runs it, on the first
free port after the local UI's. A port of its own is an origin of its own, so the preview's
browser storage (logged runs, an imported calendar, kept plans) stays apart from the local
page's, as the real site's does. It stops when the local UI stops, and stops itself if the
local UI goes away without stopping it. A public-mode TrailScout already answering on one of
those ports (say one started with ./run.sh) is used as it is and left running.

Usage:
    from trailscout.web import preview
    port = preview.start(8000)   # 8001, once the preview answers there
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = ROOT / "main.py"
HOST = "127.0.0.1"          # the preview is for this computer only
PORTS_TO_TRY = 20
READY_TIMEOUT_S = 60.0

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_port: int | None = None
_stop_registered = False


class PreviewError(RuntimeError):
    """The preview couldn't start."""


def is_public_trailscout(port: int, timeout: float = 1.0) -> bool:
    """Whether a TrailScout in public mode answers on this port."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/options", timeout=timeout) as r:
            return json.load(r).get("public") is True
    except (OSError, ValueError):
        return False


def port_is_free(port: int) -> bool:
    """Whether the preview can listen on this port: nothing answers there (a server on all
    interfaces counts) and it binds as uvicorn binds, so a port just let go of, still in
    TIME_WAIT, is free again."""
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((HOST, port)) == 0:
            return False
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, port))
        except OSError:
            return False
    return True


def start(local_port: int) -> int:
    """The preview's port, after starting the preview if nothing serves it yet.
    Returns once it answers; raises PreviewError if it can't start."""
    global _proc, _port, _stop_registered
    with _lock:
        if _proc is not None and _proc.poll() is None and _port is not None:
            port = _port
        else:
            port = None
            for candidate in range(local_port + 1, local_port + 1 + PORTS_TO_TRY):
                if is_public_trailscout(candidate):
                    return candidate             # someone else's preview: use it, leave it be
                if port_is_free(candidate):
                    port = candidate
                    break
            if port is None:
                raise PreviewError(f"no free port from {local_port + 1} to {local_port + PORTS_TO_TRY}")
            _proc = subprocess.Popen(
                [sys.executable, str(MAIN), "ui", "--public", "--host", HOST, "--port", str(port),
                 "--stop-with", str(os.getpid())],
                cwd=ROOT,
            )
            _port = port
            if not _stop_registered:
                atexit.register(stop)
                _stop_registered = True
        deadline = time.monotonic() + READY_TIMEOUT_S
        while not is_public_trailscout(port):
            if _proc.poll() is not None:
                raise PreviewError(f"it exited with code {_proc.returncode}; the terminal shows why")
            if time.monotonic() > deadline:
                raise PreviewError(f"it didn't answer on port {port} within {READY_TIMEOUT_S:g} s")
            time.sleep(0.25)
        return port


def stop() -> None:
    """Stop the preview this process started, if it is running."""
    global _proc
    proc, _proc = _proc, None
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def exit_with_parent(pid: int, every_s: float = 2.0) -> None:
    """In the preview: shut down once the local UI that started it (process `pid`) is gone,
    even if it was killed before it could stop the preview."""
    def watch() -> None:
        while os.getppid() == pid:
            time.sleep(every_s)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=watch, name="exit-with-parent", daemon=True).start()
