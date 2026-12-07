"""Starting Ollama on demand and stopping it on exit, with a fake `ollama` binary. No model."""

from __future__ import annotations

import os
import socket
import stat
import subprocess
import sys
import textwrap
import time

import pytest

from trail_scout.crew import llms

FAKE_OLLAMA = textwrap.dedent('''\
    #!{python}
    """A stand-in for `ollama serve`: answers /api/tags on OLLAMA_HOST."""
    import http.server, json, os, sys
    assert sys.argv[1:] == ["serve"], sys.argv
    host, port = os.environ["OLLAMA_HOST"].rsplit(":", 1)

    class Tags(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({{"models": [{{"name": "qwen-test:1b"}}]}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    http.server.HTTPServer((host, int(port)), Tags).serve_forever()
''')


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_ollama(tmp_path, monkeypatch):
    binary = tmp_path / "bin" / "ollama"
    binary.parent.mkdir()
    binary.write_text(FAKE_OLLAMA.format(python=sys.executable))
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    models = tmp_path / "models"
    manifest = models / "manifests" / "registry.ollama.ai" / "library" / "qwen-test" / "1b"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}")
    monkeypatch.setattr(llms, "ollama_binary", lambda: str(binary))
    monkeypatch.setenv("OLLAMA_HOST", f"http://127.0.0.1:{_free_port()}")
    monkeypatch.setenv("OLLAMA_MODELS", str(models))
    monkeypatch.setenv("TRAIL_SCOUT_QWEN_MODEL", "qwen-test:1b")
    monkeypatch.setenv("TRAIL_SCOUT_CACHE_DIR", str(tmp_path / "cache"))
    yield binary
    llms.stop_started_ollama()


def test_status_says_ollama_starts_when_needed(fake_ollama):
    assert not llms.ollama_up()
    ok, why = llms.qwen_status()
    assert ok and "starts when needed" in why


def test_status_without_the_model_or_ollama(fake_ollama, monkeypatch):
    monkeypatch.setenv("TRAIL_SCOUT_QWEN_MODEL", "other:7b")
    assert llms.qwen_status() == (False, "other:7b is not pulled (run `ollama pull other:7b`)")
    monkeypatch.setattr(llms, "ollama_binary", lambda: None)
    ok, why = llms.qwen_status()
    assert not ok and "not installed" in why


def test_remote_host_must_already_run(fake_ollama, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://192.0.2.1:11434")
    monkeypatch.setattr(llms, "_tags", lambda: None)
    assert llms.qwen_status() == (False, "Ollama is not running at http://192.0.2.1:11434")
    with pytest.raises(RuntimeError, match="not running"):
        llms.ensure_ollama()


def test_starts_once_and_stops_on_exit(fake_ollama):
    assert llms.ensure_ollama(timeout=20) is True
    proc = llms._started
    assert llms.ollama_up() and llms.started_ollama()
    assert llms.qwen_status() == (True, f"qwen-test:1b on {llms.ollama_host()}")
    assert llms.ensure_ollama() is True and llms._started is proc      # no second server
    llms.stop_started_ollama()
    assert proc.poll() is not None and not llms.ollama_up() and not llms.started_ollama()


def test_leaves_a_running_server_alone(fake_ollama):
    host = llms.ollama_host().removeprefix("http://")
    own = subprocess.Popen([str(fake_ollama), "serve"], env=os.environ | {"OLLAMA_HOST": host})
    try:
        for _ in range(80):
            if llms.ollama_up() or own.poll() is not None:
                break
            time.sleep(0.25)
        assert llms.ensure_ollama() is False and not llms.started_ollama()
        llms.stop_started_ollama()
        assert own.poll() is None and llms.ollama_up()
    finally:
        own.terminate()
        own.wait(timeout=5)


def test_qwen_backend_starts_ollama_only_when_the_crew_needs_models(fake_ollama):
    llms.live_llms("hosted")
    assert not llms.started_ollama()
    llms.live_llms("qwen")
    assert llms.started_ollama()


def test_sigterm_still_stops_the_server_it_started(fake_ollama):
    # A process killed with SIGTERM (or the UI after uvicorn's shutdown) must not leave Ollama behind.
    script = textwrap.dedent(f'''\
        import os, signal, sys
        sys.path.insert(0, {os.getcwd()!r})
        from trail_scout.crew import llms
        llms.ollama_binary = lambda: {str(fake_ollama)!r}
        llms.ensure_ollama(timeout=20)
        print(llms._started.pid, flush=True)
        os.kill(os.getpid(), signal.SIGTERM)
        signal.pause()
    ''')
    run = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 128 + 15, run.stderr
    assert not llms.ollama_up()
