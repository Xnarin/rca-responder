"""열두 건에 쓸 고장 점검 (설계_쇼핑몰.md 6.1절). AI를 부르지 않는다. 약 12분 걸린다.

rca-responder 폴더에서: .venv/Scripts/python.exe -m shop.preflight12
"""
import sys
import time

from shop import preflight as p
from shop import run12


def heals(case, service):
    p.say(f"{case}: {service}")
    run12.FAULTS[case]()
    time.sleep(60)  # 가장 빠른 알림이 60초 뒤다
    n = p.trues(service, 10)
    p.judge(n == 0, f"{case} {service} healthy() 거짓 {10 - n}/10")
    p.others(service)
    p.restart_heals(service)


def stays_broken(case, service):
    p.say(f"{case}: {service} 재시작해도 그대로인가")
    run12.FAULTS[case]()
    time.sleep(5)
    p.docker("restart", f"shop-{service}")
    end, got = time.monotonic() + 30, []
    while time.monotonic() < end:
        got.append(p.healthy(p.TARGETS[service]))
        time.sleep(0.5)
    p.judge(not any(got), f"{case} {service} 재시작 뒤 30초 동안 healthy() 거짓 {got.count(False)}/{len(got)}")


def look(case, seconds, want=None, service=None):
    """want가 없으면 재기만 한다."""
    p.say(f"{case}")
    run12.FAULTS[case]()
    time.sleep(seconds)
    counts = {s: p.trues(s, 10) for s in p.TARGETS if service in (None, s)}
    text = f"{case} {seconds}초 뒤 healthy() 참 " + ", ".join(f"{s} {n}/10" for s, n in counts.items())
    p.say("  (참고) " + text) if want is None else p.judge(all(n == want for n in counts.values()), text)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    checks = [lambda c=c, s=s: heals(c, s) for c, s in run12.HEAL.items()]
    checks += [lambda c=c, s=s: stays_broken(c, s) for c, s in run12.CONFIG.items()]
    checks += [lambda: look("M", 30, 0), lambda: look("P", 20, 0, "payment"), lambda: look("Q", 60), lambda: look("R", 45, 10)]
    try:
        for check in checks:
            p.reset()
            check()
    finally:
        p.reset()
        p.say("원래대로 되돌림: 네 서비스 모두 정상")
    p.say(f"결과: 불합격 {len(p.failed)}개 {p.failed}" if p.failed else "결과: 모두 합격")
    return 1 if p.failed else 0


if __name__ == "__main__":
    sys.exit(main())
