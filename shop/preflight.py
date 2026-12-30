"""고장 점검 (설계_쇼핑몰.md 4.4절). AI를 부르지 않는다. 몇 분 걸린다.

rca-responder 폴더에서: .venv/Scripts/python.exe -m shop.preflight
"""
import csv
import io
import os
import sys
import time
import urllib.request
from pathlib import Path

os.environ["TARGETS_FILE"] = "targets.shop.json"  # restart를 import하기 전에 정해야 한다
sys.path.insert(0, str(Path(__file__).parents[1]))
from responder.restart import TARGETS, docker, healthy, started_at  # noqa: E402

SERVICES = ["front", "catalog", "cart", "order", "payment"]
failed = []


def sh(service, command):
    return docker("exec", f"shop-{service}", "sh", "-c", command)  # 목록으로 넘겨 호스트 셸을 거치지 않는다


def ctl(service, word):
    sh(service, f"echo {word} > /tmp/ctl")


def reset():
    """모두 원래대로 돌리고 네 서비스가 정상이 될 때까지 기다린다. 60초 안에 안 되면 실패."""
    errors = []
    for service, command in [(s, "echo none > /tmp/ctl") for s in SERVICES] + [("bank", "rm -f /tmp/delay"), ("load", "rm -f /tmp/rate")]:
        try:
            sh(service, command)
        except Exception as e:  # 하나가 안 돼도 나머지는 되돌린다
            errors.append(f"{service}: {e}")
    if errors:
        raise RuntimeError("되돌리기 실패 " + "; ".join(errors))
    end = time.monotonic() + 60
    time.sleep(1)  # 서비스는 0.5초마다 /tmp/ctl을 읽는다
    while not all([healthy(t) for t in TARGETS.values()]):
        if time.monotonic() > end:
            raise RuntimeError("되돌린 뒤 60초 안에 정상이 되지 않음")
        time.sleep(1)


def metrics(start, end):
    with urllib.request.urlopen(f"http://127.0.0.1:8102/metrics.csv?start={start}&end={end}", timeout=30) as r:
        rows = list(csv.DictReader(io.StringIO(r.read().decode())))
    if not rows:
        raise RuntimeError("metrics.csv에 줄이 없음")
    return rows


def mean(rows, column):
    values = [float(r[column]) for r in rows if r[column]]
    return sum(values) / len(values)


def say(text):
    print(f"[{time.strftime('%X')}] {text}", flush=True)


def judge(ok, text):
    say(f"{'합격' if ok else '불합격'}: {text}")
    if not ok:
        failed.append(text)


def trues(name, times):
    """healthy()를 times번 불러 참인 횟수."""
    return sum(healthy(TARGETS[name]) for _ in range(times))


def others(name):
    say("  (참고) 다른 서비스 healthy(): " + ", ".join(f"{s}={healthy(t)}" for s, t in TARGETS.items() if s != name))


def fault_cpu(service, since):
    """고장 낸 지 20~35초의 CPU 평균. healthy()를 부르기 전, 손님 요청만 있을 때 잰다."""
    time.sleep(max(0, since + 36 - time.time()))
    return mean(metrics(int(since) + 20, int(since) + 36), f"{service}_cpu")


def restart_heals(service):
    start = time.monotonic()
    docker("restart", f"shop-{service}")
    back = time.monotonic()
    while not (ok := healthy(TARGETS[service])) and time.monotonic() < back + 10:
        time.sleep(0.5)
    judge(ok and time.monotonic() - back <= 10,
          f"{service} 재시작 뒤 healthy()={ok}, {time.monotonic() - back:.1f}초 (재시작 명령 {back - start:.1f}초)")


def normal():
    say("정상 상태를 35초 동안 그대로 둔다")
    time.sleep(35)
    now = int(time.time())
    rows = metrics(now - 20, now)
    cpu = {s: mean(rows, f"{s}_cpu") for s in SERVICES}
    say("  정상 CPU: " + ", ".join(f"{s}={v:.2f}" for s, v in cpu.items()))
    counts = {s: trues(s, 30) for s in TARGETS}
    judge(all(n == 30 for n in counts.values()), "정상 healthy() 참 " + ", ".join(f"{s} {n}/30" for s, n in counts.items()))
    rows += metrics(now, int(time.time()))
    blank = sorted({k for r in rows for k, v in r.items() if v == ""})
    judge(not blank, f"metrics.csv {len(rows)}줄, 빈 열 {blank or '없음'}")
    return cpu


def cart_cpu(cpu):
    say("cart에 cpu")
    since = time.time()
    ctl("cart", "cpu")
    value = fault_cpu("cart", since)
    n = trues("cart", 20)
    judge(n == 0, f"cart healthy() 거짓 {20 - n}/20")
    judge(value >= 3 * cpu["cart"], f"cart CPU {value:.2f} / 정상 {cpu['cart']:.2f} = {value / cpu['cart']:.1f}배 (3배 이상)")
    others("cart")
    restart_heals("cart")


def oom_state():
    events = dict(line.split() for line in sh("catalog", "cat /sys/fs/cgroup/memory.events").splitlines())
    flag = docker("inspect", "--format", "{{.State.OOMKilled}}", "shop-catalog")
    return flag, started_at("shop-catalog"), int(events["oom_kill"])


def catalog_mem(cpu):
    say("catalog에 mem")
    before = oom_state()
    ctl("catalog", "mem")
    time.sleep(61)
    n = trues("catalog", 20)
    judge(n == 0, f"catalog healthy() 거짓 {20 - n}/20")
    others("catalog")
    after = oom_state()
    used = int(sh("catalog", "cat /sys/fs/cgroup/memory.current")) / 2**20
    judge(after == before and after[0] == "false",
          f"catalog OOMKilled={after[0]}, 켜진 시각 {'그대로' if after[1] == before[1] else '바뀜'}, "
          f"oom_kill {before[2]} -> {after[2]}, 메모리 {used:.0f}MB")
    restart_heals("catalog")


def order_config(cpu):
    say("order에 config 뒤 재시작")
    ctl("order", "config")
    time.sleep(5)
    n = trues("order", 1)
    say(f"  재시작 전 order healthy()={bool(n)}")
    docker("restart", "shop-order")
    end, total, ok = time.monotonic() + 30, 0, 0
    while time.monotonic() < end:
        ok += healthy(TARGETS["order"])
        total += 1
        time.sleep(0.5)
    judge(ok == 0, f"order 재시작 뒤 30초 동안 healthy() 거짓 {total - ok}/{total}")
    others("order")


def bank_delay(cpu):
    say("bank 1.5초 지연")
    since = time.time()
    sh("bank", "echo 1.5 > /tmp/delay")
    value = fault_cpu("payment", since)
    n = trues("payment", 20)
    judge(n == 0, f"payment healthy() 거짓 {20 - n}/20")
    judge(value <= 1.5 * cpu["payment"],
          f"payment CPU {value:.2f} / 정상 {cpu['payment']:.2f} = {value / cpu['payment']:.2f}배 (1.5배 이내)")
    others("payment")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        reset()
        cpu = normal()
        for row in (cart_cpu, catalog_mem, order_config, bank_delay):
            row(cpu)
            reset()
    finally:
        reset()
        say("원래대로 되돌림: 네 서비스 모두 정상")
    say(f"결과: 불합격 {len(failed)}개" if failed else "결과: 모두 합격")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
