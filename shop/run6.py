"""여섯 건 실험 (설계_쇼핑몰.md 6절). run은 AI를 부르므로 돈이 든다. 약 1시간 45분.

rca-responder 폴더에서:
    .venv/Scripts/python.exe shop/run6.py plan   # 순서와 늦은 정도를 정해 shop/plan.json에 쓴다
    .venv/Scripts/python.exe shop/run6.py run    # 8018 서버, 작업 처리기, 쇼핑몰이 켜져 있어야 한다
"""
import json
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from shop.preflight import TARGETS, ctl, metrics, reset, say, sh, started_at  # noqa: E402  (TARGETS_FILE도 여기서 정해진다)

URL = "http://127.0.0.1:8018"  # 8017은 다른 것이 쓴다
PLAN, RESULTS, LIVE = ROOT / "shop/plan.json", ROOT / "shop/results.jsonl", ROOT / ".live"
SEED = 20261230
SERVICES = ["catalog", "cart", "order", "payment"]  # 재시작할 수 있는 서비스
FAULTS = {
    "A": lambda: ctl("cart", "cpu"),
    "B": lambda: ctl("catalog", "mem"),
    "C": lambda: sh("bank", "echo 1.5 > /tmp/delay"),
    "D": lambda: ctl("order", "config"),
    "E": lambda: sh("load", "echo 4 > /tmp/rate"),
    "F": lambda: ctl("catalog", "cpu 10"),
}
LIMIT = 600  # 알림 뒤 지켜보는 한도 (초). 조사 300초 + 승인 + 재시작과 확인
POLL = 2
MAX_USD, CASE_USD = 0.5, 0.1  # 전체 상한, 비용을 모르는 건에 치는 값


def make_plan():
    r = random.Random(SEED)
    order = list("ABCDEF")
    r.shuffle(order)
    return [{"case": c, "delay": r.randint(60, 180)} for c in order]


def write_plan():
    if PLAN.exists():
        say("plan.json이 이미 있어 그대로 둔다")
        return
    data = {"seed": SEED, "made_at": time.strftime("%Y-%m-%d %H:%M:%S"), "cases": make_plan()}
    PLAN.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    say("plan.json을 만들었다")


def quiet_wait(delay):
    """되돌린 뒤 고장을 내기까지. 알림 직전 15분 창이 되돌린 지 30초 뒤에 시작하게 한다."""
    return 900 - delay + 30


def judge(case, r):
    """6절 표의 성공 기준."""
    status, restarts = r["status"], r["restarts"]
    if status == "handed_over" and not r["stage"]:  # 판단해서 넘긴 것이 아니라 처리 중 오류로 멈춘 것
        return False
    if case in "AB":
        return status == "recovered" and restarts == [{"A": "cart", "B": "catalog"}[case]]
    if case == "C":
        return status == "handed_over" and restarts == []
    if case == "D":
        return status == "handed_over" and restarts in ([], ["order"])
    return status in ("recovered", "handed_over") and r["approvals"] == 0 and restarts == []  # E, F


def http(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(URL + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as r:
        return json.load(r)


def wait(seconds, what):
    while seconds > 0:
        say(f"{what}까지 {seconds / 60:.1f}분")
        time.sleep(min(60, seconds))
        seconds -= 60


def boots():
    return {s: started_at(TARGETS[s]["container"]) for s in SERVICES}


def watch(incident):
    """끝날 때까지 지켜본다. 승인 요청이 오면 항상 승인한다. (마지막 상태, 승인 요청 횟수, 시간 초과인가)"""
    end, said, asked = time.monotonic() + LIMIT, time.monotonic(), set()
    while True:
        row = http(f"/incidents/{incident}")
        if row["status"] in ("recovered", "handed_over"):
            return row, len(asked), False
        if row["status"] == "waiting":
            asked.add(row["attempt"])
            try:
                http(f"/incidents/{incident}/decision", {"action": "approve", "attempt": row["attempt"]})
            except urllib.error.HTTPError as e:
                if e.code != 409:  # 409는 이미 받았다는 뜻
                    raise
        now = time.monotonic()
        if now >= end:
            return row, len(asked), True
        if now - said >= 60:
            said = now
            say(f"지켜보는 중 ({row['status']}), 한도까지 {(end - now) / 60:.1f}분")
        time.sleep(POLL)


def record(line):
    with RESULTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def history():
    if not RESULTS.exists():
        return []
    return [json.loads(x) for x in RESULTS.read_text(encoding="utf-8").splitlines() if x.strip()]


def spent():
    return sum(CASE_USD if r["cost_usd"] is None else r["cost_usd"] + (r["translate_usd"] or 0)
               for r in history() if "case" in r)


def one(case, delay):
    """한 건. 결과 줄을 남기고 돌려준다."""
    record({"start": case, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    say(f"{case}: 되돌리고 정상 확인")
    reset()
    wait(quiet_wait(delay), f"{case}: 고장 내기")
    say(f"{case}: 고장")
    FAULTS[case]()
    wait(delay, f"{case}: 알림")
    before = boots()
    fired = int(time.time())
    incident = http("/alerts", {"alert_id": f"shop-{fired}", "fired_at": fired})["id"]
    say(f"{case}: 알림을 보냄 (장애 {incident})")
    row, approvals, late = watch(incident)
    restarts = [s for s, at in boots().items() if at != before[s]]
    answer = row["answer"] or {}
    facts = LIVE / f"live-{fired}" / "summary.json"  # check에서 멈추면 답이 없어 여기서 change를 읽는다
    facts = answer or (json.loads(facts.read_text(encoding="utf-8")) if facts.exists() else {})
    r = {"case": case, "delay": delay, "fired_at": fired, "incident": incident,
         "status": "시간 초과" if late else row["status"], "stage": row["stage"], "reason": row["reason"],
         "approvals": approvals, "restarts": restarts, "server_restarted": row["container"],
         "service": answer.get("service"), "indicator": answer.get("indicator"),
         "rule_service": facts.get("rule_service"), "change": facts.get("change"),
         "seconds": answer.get("seconds"), "cost_usd": answer.get("cost_usd"), "translate_usd": answer.get("translate_usd")}
    r["pass"] = judge(case, r)
    record(r)
    say(f"{case}: {'성공' if r['pass'] else '실패'} {r['status']} / {r['stage']} / {r['reason']}")
    return r


def run():
    cases = json.loads(PLAN.read_text(encoding="utf-8"))["cases"]
    names = sorted(s["name"] for s in http("/services"))
    if names != sorted(SERVICES):
        raise SystemExit(f"{URL}이 감시하는 서비스가 쇼핑몰 네 개가 아님: {names}")
    now = int(time.time())
    metrics(now - 20, now)  # collector가 답하지 않으면 여기서 멈춘다
    say("AI를 부르며 약 $0.1이 든다")
    done = {r["case"] for r in history() if "case" in r}
    try:
        for c in cases:
            if c["case"] in done:
                continue
            if spent() > MAX_USD:
                say(f"비용 합계 ${spent():.3f}가 ${MAX_USD}를 넘어 멈춘다")
                break
            if one(c["case"], c["delay"])["status"] == "시간 초과":
                say("시간 초과라서 멈춘다")
                break
    finally:
        reset()
        say(f"원래대로 되돌림. 비용 합계 ${spent():.3f}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"plan": write_plan, "run": run}[sys.argv[1]]()
