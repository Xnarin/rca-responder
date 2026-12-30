"""손님 흉내. 초당 5번 front에 요청한다. /tmp/rate에 숫자를 쓰면 그 배수가 된다."""
import random
import socket
import threading
import time
import urllib.request
from pathlib import Path

RATE, PER_SECOND = Path("/tmp/rate"), 5


def send(method, path):
    try:
        req = urllib.request.Request("http://front:8080" + path, method=method)
        urllib.request.urlopen(req, timeout=10).close()
    except OSError as e:
        print(f"{time.strftime('%X')} failed {method} {path}: {e}", flush=True)


def wait_ready():
    # 요청 없이 연결만 해 본다. 그래야 켜지는 중의 실패가 기록에 남지 않는다
    for host in ("catalog", "cart", "order", "payment", "bank", "front"):
        while True:
            try:
                socket.create_connection((host, 8080), timeout=1).close()
                break
            except OSError:
                time.sleep(0.5)


def next_request():
    user, item = f"user{random.randint(1, 50)}", random.randint(1, 20)
    return random.choices(
        [("GET", "/products"), ("GET", f"/products/{item}"),
         ("POST", f"/cart/{user}"), ("POST", f"/checkout/{user}")],
        weights=[35, 35, 15, 15])[0]


wait_ready()
print("ready", flush=True)
due = time.monotonic()
while True:
    # 앞 요청이 늦어도 다음 손님은 제때 온다
    threading.Thread(target=send, args=next_request(), daemon=True).start()
    try:
        times = float(RATE.read_text())
    except (OSError, ValueError):
        times = 1
    due += 1 / (PER_SECOND * max(times, 0.1))
    time.sleep(max(0, due - time.monotonic()))
