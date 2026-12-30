"""느림 기준을 대상마다 다르게 쓰는지. DB도 컨테이너도 필요 없다."""
import json
import os
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from responder import app, restart


@pytest.fixture
def url():
    """0.2초 걸려 답하는 서버."""
    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(0.2)
            try:
                self.send_response(200)
                self.end_headers()
            except OSError:
                pass  # 기다리던 쪽이 먼저 끊었다

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


@pytest.mark.parametrize("extra, ok", [({}, True), ({"slow": 0.05}, False), ({"slow": 0.8}, True)])
def test_slow_per_target(url, monkeypatch, extra, ok):
    target = {"container": "x", "url": url} | extra
    assert restart.healthy(target) is ok
    monkeypatch.setitem(restart.TARGETS, "x", target)
    monkeypatch.setitem(app.beats, "x", deque())
    app.probe("x")
    assert (app.beats["x"][0][1] is not None) is ok


def test_shop_targets_file():
    root = Path(__file__).parents[1]
    code = "import json; from responder.restart import TARGETS; print(json.dumps(TARGETS))"
    out = subprocess.run([sys.executable, "-c", code], cwd=root, env=os.environ | {"TARGETS_FILE": "targets.shop.json"}, capture_output=True, text=True, check=True).stdout
    shop = json.loads(out)
    assert set(shop) == {"catalog", "cart", "order", "payment"}  # front는 재시작 대상이 아니다
    assert all(t["slow"] < restart.SLOW and t["container"] == f"shop-{name}" for name, t in shop.items())
