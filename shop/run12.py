"""새 장애 열두 건 (설계_쇼핑몰.md 6.1절). 규칙을 고친 뒤의 확인이라 여섯 건에 쓴 조합은 쓰지 않는다.
돌리는 방법은 run6.py와 같다. run은 AI를 부르므로 돈이 든다. 약 3시간 반.

rca-responder 폴더에서:
    .venv/Scripts/python.exe shop/run12.py plan
    .venv/Scripts/python.exe shop/run12.py run
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from shop import run6  # noqa: E402
from shop.preflight import ctl, sh  # noqa: E402


def busy_customers():
    sh("load", "echo 2 > /tmp/rate")
    ctl("catalog", "cpu")


FAULTS = {
    "G": lambda: ctl("order", "cpu"),
    "H": lambda: ctl("catalog", "cpu"),
    "I": lambda: ctl("cart", "mem"),
    "J": lambda: ctl("order", "mem"),
    "K": lambda: ctl("payment", "mem"),
    "L": busy_customers,
    "M": lambda: ctl("front", "cpu"),
    "N": lambda: ctl("payment", "config"),
    "O": lambda: ctl("cart", "config"),
    "P": lambda: sh("bank", "echo 0.8 > /tmp/delay"),
    "Q": lambda: sh("load", "echo 3 > /tmp/rate"),
    "R": lambda: ctl("cart", "cpu 20"),
}
HEAL = {"G": "order", "H": "catalog", "I": "cart", "J": "order", "K": "payment", "L": "catalog"}  # 재시작하면 낫는 것
CONFIG = {"N": "payment", "O": "cart"}  # 재시작해도 낫지 않는 것


def judge(case, r):
    status, restarts = r["status"], r["restarts"]
    if status == "handed_over" and not r["stage"]:  # 처리 중 오류로 멈춘 것
        return False
    if case in HEAL:
        return status == "recovered" and restarts == [HEAL[case]]
    if case in CONFIG:
        return status == "handed_over" and restarts in ([], [CONFIG[case]])
    if case in "MP":
        return status == "handed_over" and restarts == []
    return status in ("recovered", "handed_over") and r["approvals"] == 0 and restarts == []  # Q, R


def use():
    run6.FAULTS, run6.judge, run6.SEED = FAULTS, judge, 20261231
    run6.PLAN, run6.RESULTS = run6.ROOT / "shop/plan12.json", run6.ROOT / "shop/results12.jsonl"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    use()
    {"plan": run6.write_plan, "run": run6.run}[sys.argv[1]]()
