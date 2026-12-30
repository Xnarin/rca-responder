"""여섯 건 스크립트. DB도 컨테이너도 없이 가짜 서버와 가짜 고장으로 본다."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

before = os.environ.get("TARGETS_FILE")
from shop import run6  # noqa: E402
# preflight가 바꾼 환경변수를 되돌린다. 남으면 다른 테스트가 띄우는 프로그램에 번진다
os.environ.pop("TARGETS_FILE") if before is None else os.environ.update(TARGETS_FILE=before)


@pytest.mark.parametrize("case, status, approvals, restarts, ok", [
    ("A", "recovered", 1, ["cart"], True), ("A", "recovered", 1, ["catalog"], False), ("A", "handed_over", 1, ["cart"], False),
    ("B", "recovered", 1, ["catalog"], True), ("B", "recovered", 1, ["catalog", "cart"], False), ("B", "handed_over", 0, [], False),
    ("C", "handed_over", 1, [], True), ("C", "handed_over", 1, ["payment"], False), ("C", "recovered", 1, [], False),
    ("D", "handed_over", 0, [], True), ("D", "handed_over", 1, ["order"], True), ("D", "handed_over", 1, ["cart"], False),
    ("D", "recovered", 1, ["order"], False),
    ("E", "handed_over", 0, [], True), ("E", "handed_over", 1, [], False), ("E", "시간 초과", 0, [], False),
    ("F", "handed_over", 0, [], True), ("F", "recovered", 1, ["catalog"], False),
])
def test_judge(case, status, approvals, restarts, ok):
    assert run6.judge(case, {"status": status, "approvals": approvals, "restarts": restarts, "stage": "judge"}) is ok


def test_error_is_not_success():
    """API 오류로 멈춘 것도 handed_over다. 판단해서 넘긴 것과 구별한다."""
    assert not any(run6.judge(c, {"status": "handed_over", "approvals": 0, "restarts": [], "stage": None}) for c in "ABCDEF")


def test_plan(tmp_path, monkeypatch):
    plan = run6.make_plan()
    assert plan == run6.make_plan()
    assert sorted(c["case"] for c in plan) == list("ABCDEF")
    assert all(type(c["delay"]) is int and 60 <= c["delay"] <= 180 for c in plan)
    monkeypatch.setattr(run6, "PLAN", tmp_path / "plan.json")
    run6.write_plan()
    first = run6.PLAN.read_text(encoding="utf-8")
    assert json.loads(first)["cases"] == plan and json.loads(first)["seed"] == 20261230
    run6.PLAN.write_text("그대로", encoding="utf-8")
    run6.write_plan()
    assert run6.PLAN.read_text(encoding="utf-8") == "그대로"


def test_saved_plan_matches_seed():
    assert json.loads(run6.PLAN.read_text(encoding="utf-8"))["cases"] == run6.make_plan()


@pytest.mark.parametrize("delay", [60, 117, 180])
def test_window_starts_30s_after_reset(delay):
    alert = run6.quiet_wait(delay) + delay  # 되돌린 때를 0으로
    assert alert - 900 == 30


@pytest.fixture
def world(tmp_path, monkeypatch):
    """가짜 시계, 가짜 고장, 가짜 8018. 승인하면 cart를 재시작하고 나았다고 답한다."""
    w = {"now": 1_000_000.0, "log": [], "boots": {}, "status": "waiting", "stuck": False, "cost": 0.01}

    class Clock:
        time = monotonic = staticmethod(lambda: w["now"])
        strftime = staticmethod(lambda *a: "2026-12-30")

        @staticmethod
        def sleep(s):
            w["now"] += s

    class Server(BaseHTTPRequestHandler):
        def reply(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/services":
                return self.reply([{"name": n} for n in run6.SERVICES])
            status = "deciding" if w["stuck"] else w["status"]
            answer = {"service": "cart", "indicator": "cpu", "rule_service": "cart", "change": 9.0, "seconds": 20,
                      "cost_usd": w["cost"], "translate_usd": 0.001}
            self.reply({"status": status, "attempt": 1, "stage": None, "reason": None, "answer": answer, "container": "shop-cart"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            w["log"].append((self.path, body, w["now"]))
            if self.path == "/alerts":
                w["status"] = "waiting"
            else:
                w["status"], w["boots"]["shop-cart"] = "recovered", w["now"]
            self.reply({"id": 7})

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(run6, "URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(run6, "time", Clock)
    monkeypatch.setattr(run6, "say", lambda text: None)
    monkeypatch.setattr(run6, "reset", lambda: w["log"].append(("reset", None, w["now"])))
    monkeypatch.setattr(run6, "metrics", lambda start, end: [])
    monkeypatch.setattr(run6, "TARGETS", {s: {"container": f"shop-{s}"} for s in run6.SERVICES})
    monkeypatch.setattr(run6, "started_at", lambda box: w["boots"].get(box, 0))
    monkeypatch.setattr(run6, "FAULTS", {c: lambda c=c: w["log"].append(("fault", c, w["now"])) for c in "ABCDEF"})
    for name in ("PLAN", "RESULTS"):
        monkeypatch.setattr(run6, name, tmp_path / name)
    monkeypatch.setattr(run6, "LIVE", tmp_path)
    run6.PLAN.write_text(json.dumps({"cases": [{"case": "A", "delay": 100}]}), encoding="utf-8")
    yield w
    server.shutdown()


def test_one_case_then_skip(world):
    run6.run()
    start, line = run6.history()
    assert start["start"] == "A"
    assert line["pass"] and line["restarts"] == ["cart"] and line["approvals"] == 1 and line["change"] == 9.0
    kinds = [x[0] for x in world["log"]]
    assert kinds == ["reset", "fault", "/alerts", "/incidents/7/decision", "reset"]
    reset_at, fault_at, alert_at = (x[2] for x in world["log"][:3])
    assert fault_at - reset_at == 830 and alert_at - fault_at == 100
    alert = world["log"][2][1]
    assert alert == {"alert_id": f"shop-{alert['fired_at']}", "fired_at": int(alert_at)}
    assert world["log"][3][1] == {"action": "approve", "attempt": 1}
    assert run6.spent() == pytest.approx(0.011)
    world["log"].clear()
    run6.run()  # 다시 켜면 끝난 건은 건너뛴다
    assert [x[0] for x in world["log"]] == ["reset"] and len(run6.history()) == 2


def test_timeout_and_cost_limit(world):
    run6.PLAN.write_text(json.dumps({"cases": [{"case": "E", "delay": 60}, {"case": "F", "delay": 60}]}), encoding="utf-8")
    world["stuck"], world["cost"] = True, None
    run6.run()
    assert [r["status"] for r in run6.history() if "case" in r] == ["시간 초과"]
    assert run6.spent() == 0.1  # 비용을 모르면 상한으로 친다
    run6.record({"case": "Z", "cost_usd": 0.5, "translate_usd": None})
    world["log"].clear()
    run6.run()
    assert [x[0] for x in world["log"]] == ["reset"]  # 상한을 넘었으니 F를 시작하지 않는다


def test_reset_even_on_ctrl_c(world, monkeypatch):
    def stop():
        raise KeyboardInterrupt
    monkeypatch.setitem(run6.FAULTS, "A", stop)
    with pytest.raises(KeyboardInterrupt):
        run6.run()
    assert [x[0] for x in world["log"]] == ["reset", "reset"]
    assert [r for r in run6.history() if "case" in r] == []
