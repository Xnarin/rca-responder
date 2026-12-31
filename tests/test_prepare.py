"""live/prepare.py. pandas가 필요한 일은 Radix/.venv 파이썬을 따로 불러서 한다. DB, 컨테이너, AI는 쓰지 않는다."""
import csv
import io
import json
import os
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).parents[1]
RADIX = ROOT.parent
PYTHON = RADIX / ".venv/Scripts/python.exe"
PREPARE = ROOT / "live/prepare.py"
ALERT = 1_800_000_000
SERVICES = ["front", "catalog", "cart", "order", "payment"]


def python(*args, cwd=ROOT):
    return subprocess.run([PYTHON, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=300, env=os.environ | {"PYTHONUTF8": "1"})


def fake_pages(alert, keep):
    """가짜 15분 기록. 알림 120초 전부터 cart의 cpu가 뛰고 느려지며 일부가 실패한다.
    평소 0이던 실패는 cart를 부르는 front에서 더 많이 늘어난다. 그래도 규칙은 cart를 골라야 한다. 알림 뒤의 자료도 조금 있다."""
    metrics = [["time"] + [f"{s}_{c}" for s in SERVICES for c in ("cpu", "mem", "diskio", "workload", "error", "latency-90")]]
    logs = [["timestamp", "container_name", "message"]]
    traces = [["traceID", "spanID", "parentSpanID", "serviceName", "operationName", "startTime", "duration", "statusCode"]]
    for t in range(alert - 900, alert + 30):
        if not keep(t):
            continue
        row = [t]
        for s in SERVICES:
            bad = s == "cart" and t >= alert - 120
            row += [(25 if bad else 5) + t % 7 / 10, 50_000_000 + t % 5 * 1000, 0, 1 + t % 3 / 10, 0.5 if bad else 0.6 if s == "front" and t >= alert - 120 else 0,
                    "" if s == "payment" and t % 50 == 0 else (0.9 if bad else 0.02) + t % 4 / 1000]
        metrics.append(row)
        for s in ("front", "cart"):
            bad = s == "cart" and t >= alert - 120
            traces.append([f"t{t}", f"{s}{t}", f"front{t}" if s == "cart" else "", s, "GET /cart/{user}",
                           t * 1_000_000 + (s == "cart"), 900_000 if bad else 20_000, 503 if bad and t % 2 else 200])
        logs.append([t * 1_000_000_000, "cart", f"item added to cart, {t % 9} items"])
        if t >= alert - 120:
            logs.append([t * 1_000_000_000 + 1, "cart", f"slow request GET /cart/{{user}} {800 + t % 100} ms"])
    return {"/metrics.csv": (metrics, 1), "/logs.csv": (logs, 1_000_000_000), "/traces.csv": (traces, 1_000_000)}


@contextmanager
def fake_collector(alert, keep=lambda t: True):
    """collector.py를 흉내 내는 서버. 주소를 돌려준다. keep(초)이 거짓인 초는 기록이 없다."""
    pages = fake_pages(alert, keep)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            rows, unit = pages[url.path]
            query = parse_qs(url.query)
            start, end = (float(query[k][0]) * unit for k in ("start", "end"))
            at = 5 if url.path == "/traces.csv" else 0
            out = io.StringIO()
            csv.writer(out).writerows(rows[:1] + [r for r in rows[1:] if start <= r[at] < end])
            data = out.getvalue().encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def prepare(out, alert=ALERT, **fake):
    with fake_collector(alert, **fake) as url:
        return python(PREPARE, f"live-{alert}", "--out", out, "--collector", url)


def test_same_as_experiment():
    """258문제에서 변화량과 규칙의 답이 저장된 답과 모두 같아야 한다. 변화량은 2차_실험1에서 잰 값 그대로다."""
    cut = RADIX / "2차_실험1/tasks/cut"
    if not cut.is_dir():
        pytest.skip("실험 자료가 없음")
    code = """
import json, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from prepare import facts
saved = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
dirs = [Path(sys.argv[3]) / c[:-5] / "cases" / c for c in saved]
with ProcessPoolExecutor(4) as pool:
    got = list(pool.map(facts, dirs, chunksize=4))
bad = {c: [g, {k: a[k] for k in g}] for (c, a), g in zip(saved.items(), got) if any(a[k] != v for k, v in g.items())}
print(json.dumps({"n": len(got), "bad": bad}))
"""
    r = python("-c", code, ROOT / "live", ROOT / "data/saved_answers.json", cut)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["n"] == 258 and got["bad"] == {}


def test_case_from_collector(tmp_path):
    r = prepare(tmp_path)
    assert r.returncode == 0, r.stderr
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["rule_service"] == "cart" and summary["change"] > 10

    case = tmp_path / "cases" / f"live-{ALERT}"
    for name in ("tracets_lat", "tracets_err", "logts"):
        times = [int(row["time"]) for row in csv.DictReader((case / f"{name}.csv").open(encoding="utf-8"))]
        assert times == list(range(ALERT - 900, ALERT, 15)), name
    assert int((case / "metrics.csv").read_text().split()[-1].split(",")[0]) == ALERT - 1
    chart = json.loads((tmp_path / "chart.json").read_text(encoding="utf-8"))
    assert list(chart["services"])[0] == "cart" and chart["watched"] == 5
    assert {len(v) for g in chart["services"].values() for v in g.values()} == {90}

    # 1차 Agent가 쓰는 도구를 모두 불러 본다 (service_overview 포함)
    code = """
import json, sys
sys.path.insert(0, ".")
from context_rca.run import add_overview_tool
from RCAEval.agent import toolkit
add_overview_tool()
kit = toolkit.CaseToolkit(sys.argv[1])
args = {"get_metric": [{"name": "cart_latency"}], "submit": [{"ranks": ["cart_cpu", "cart"]}],
        "rank_anomalies": [{"modality": m} for m in ("metrics", "logs", "trace_latency", "trace_errors")]}
got = [[t["name"], a, kit.call(t["name"], a)] for t in toolkit.TOOLS for a in args.get(t["name"], [{}])]
print(json.dumps(got, default=str))
"""
    r = python("-c", code, case, cwd=RADIX / "context-rca")
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert [(n, a, x["error"]) for n, a, x in got if "error" in x] == []
    ranked = {a["modality"]: x["ranked"] for n, a, x in got if n == "rank_anomalies"}
    assert all(rows and rows[0]["name"].startswith("cart_") for rows in ranked.values()), ranked
    assert "slow request" in next(x for x in ranked["logs"])["template"]

    # 다시 만들어도 같아야 한다
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert prepare(tmp_path).returncode == 0
    assert before == {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("keep", [
    lambda t: t >= ALERT - 600,                          # 15분보다 짧음
    lambda t: t < ALERT - 30,                            # 알림 직전이 없음
    lambda t: not ALERT - 400 < t < ALERT - 389,         # 가운데가 11초 빔
], ids=["short", "stale", "gap"])
def test_missing_data_fails(tmp_path, keep):
    (tmp_path / "summary.json").write_text("{}")  # 앞서 남은 것이 있어도 지워야 한다
    r = prepare(tmp_path, keep=keep)
    assert r.returncode != 0 and "지표 기록" in r.stderr
    assert not (tmp_path / "summary.json").exists()
