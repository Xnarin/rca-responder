"""작은 쇼핑몰의 서비스. 환경변수 NAME으로 역할을 고른다 (front, catalog, cart, order, payment, bank).

기록은 /telemetry에 쓰고, /tmp/ctl에 적힌 말을 읽어 상태를 바꾼다 (설계_쇼핑몰.md 4.2, 4.3절).
기록과 주소에는 고장을 냈다는 말을 쓰지 않는다. 조사 Agent가 읽는다.
"""
import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from pathlib import Path

# 고장의 세기 (4.4절 점검에서 조절한다)
WORKERS = 24        # cpu: 쉬지 않고 계산하는 자식 수
CACHE_MB = 200     # mem: 캐시 최대 크기
GROW_MB = 3        # mem: 초당 늘어나는 크기
SCANS = 3          # mem: 요청마다 캐시 전체를 훑는 횟수

WORK = 0.005 if os.environ["NAME"] == "front" else 0.010  # 요청 하나에 쓰는 CPU 초
SLOW_MS = 500
NAME = os.environ["NAME"]
TELEMETRY = Path("/telemetry")
CTL, CONF, DELAY = Path("/tmp/ctl"), Path("/tmp/workers.conf"), Path("/tmp/delay")

PRODUCTS = [{"id": i, "name": f"item-{i}", "price": 1000 + i * 100} for i in range(1, 21)]
carts = {}
order_no = count(1001)
cache, workers = [], []
write_lock = threading.Lock()
here = threading.local()  # 지금 처리 중인 요청의 trace, span


def record(row):
    with write_lock:  # 여러 스레드의 줄이 섞이지 않게
        out.write(json.dumps(row) + "\n")
        out.flush()


def log(message):
    if NAME != "bank":
        record({"kind": "log", "ts_ns": time.time_ns(), "message": message})


class Failed(Exception):
    pass


def call(service, method, path, dry=False):
    headers = {"X-Trace": here.trace, "X-Span": here.span}
    if dry:
        headers["X-Dry"] = "1"
    req = urllib.request.Request(f"http://{service}:8080{path}", method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=3) as res:
            return json.load(res)
    except (OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(e, urllib.error.HTTPError):
            reason = f"status {e.code}"
        elif isinstance(reason, TimeoutError):
            reason = "timeout"
        log(f"call to {service} failed: {reason}")
        raise Failed


def route(method, parts, dry):
    """(op, 처리 함수)를 돌려준다. 모르는 주소면 None."""
    head, arg = (parts + ["", ""])[:2]
    if NAME == "front":
        if method == "GET" and head == "products":
            path = f"/products/{arg}" if arg else "/products"
            return "GET /products/{id}" if arg else "GET /products", lambda: call("catalog", "GET", path)
        if head == "cart" and arg:
            return f"{method} /cart/{{user}}", lambda: call("cart", method, f"/cart/{arg}")
        if method == "POST" and head == "checkout" and arg:
            return "POST /checkout/{user}", lambda: call("order", "POST", f"/orders/{arg}")
        if method == "GET" and head == "check":
            checks = {
                "catalog": lambda: call("catalog", "GET", "/products"),
                "cart": lambda: call("cart", "GET", "/cart/check"),
                "order": lambda: call("order", "POST", "/orders/check", dry=True),
                "payment": lambda: call("order", "GET", "/check/payment"),
            }
            if arg in checks:
                return f"GET /check/{arg}", checks[arg]
    elif NAME == "catalog" and method == "GET" and head == "products":
        if not arg:
            return "GET /products", lambda: PRODUCTS
        if arg.isdigit() and 1 <= int(arg) <= len(PRODUCTS):
            return "GET /products/{id}", lambda: PRODUCTS[int(arg) - 1]
    elif NAME == "cart" and head == "cart" and arg:
        def cart():
            if method == "POST":
                items = carts.setdefault(arg, [])
                items.append(1)
                del items[:-20]
                log(f"item added to cart, {len(items)} items")
            elif method == "DELETE":
                carts.pop(arg, None)
            return {"items": len(carts.get(arg, []))}
        return f"{method} /cart/{{user}}", cart
    elif NAME == "order":
        if method == "POST" and head == "orders" and arg:
            def order():
                items = call("cart", "GET", f"/cart/{arg}")["items"]
                call("catalog", "GET", "/products")
                call("payment", "POST", "/pay")
                if not dry:
                    call("cart", "DELETE", f"/cart/{arg}")
                    number = next(order_no)
                    log(f"order {number} placed, {items} items")
                return {"items": items}
            return "POST /orders/{user}", order
        if method == "GET" and parts == ["check", "payment"]:
            return "GET /check/payment", lambda: call("payment", "POST", "/pay")
    elif NAME == "payment" and method == "POST" and head == "pay":
        def pay():
            start = time.monotonic()
            try:
                call("bank", "POST", "/charge")
            finally:
                log(f"bank call took {(time.monotonic() - start) * 1000:.0f} ms")
            log("payment completed")
            return {"paid": True}
        return "POST /pay", pay
    elif NAME == "bank" and method == "POST" and head == "charge":
        def charge():
            try:
                time.sleep(float(DELAY.read_text()))
            except (OSError, ValueError):
                time.sleep(0.02)
            return {"ok": True}
        return "POST /charge", charge


def work():
    # 벽시계가 아니라 이 스레드가 실제로 쓴 CPU 시간으로 잰다
    end = time.thread_time() + WORK
    while time.thread_time() < end:
        pass
    for _ in range(SCANS):
        for chunk in list(cache):
            chunk.count(b"y")


class Handler(BaseHTTPRequestHandler):
    def handle_request(self):
        start_us, start = time.time_ns() // 1000, time.monotonic()
        found = route(self.command, self.path.strip("/").split("/"), "X-Dry" in self.headers)
        if not found:
            return self.send_error(404)
        op, handle = found
        here.trace = self.headers.get("X-Trace") or uuid.uuid4().hex
        parent, here.span = self.headers.get("X-Span", ""), uuid.uuid4().hex[:16]
        try:
            if NAME != "bank":
                work()
            status, body = 200, handle()
        except Failed:
            status, body = 503, {"error": "unavailable"}
        took = time.monotonic() - start
        if NAME != "bank":
            if took * 1000 > SLOW_MS:
                log(f"slow request {op} {took * 1000:.0f} ms")
            record({"kind": "span", "trace": here.trace, "span": here.span, "parent": parent,
                    "op": op, "start_us": start_us, "dur_us": int(took * 1e6), "status": status})
        data = json.dumps(body).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:
            pass  # 부른 쪽이 먼저 끊었다

    do_GET = do_POST = do_DELETE = handle_request

    def log_message(self, *a):
        pass


def start_workers():
    if not workers:
        workers.extend(subprocess.Popen(["sh", "-c", "while :; do :; done"])  # 파이썬보다 메모리를 훨씬 덜 쓴다
                       for _ in range(WORKERS))


def stop_workers():
    for p in workers:
        p.kill()
    for p in workers:
        p.wait()  # 좀비가 남지 않게
    workers.clear()


def watch():
    """0.5초마다 /tmp/ctl을 읽고 지운다."""
    mem_since = stop_at = None
    while True:
        time.sleep(0.5)
        try:
            text = CTL.read_text()
        except OSError:
            text = ""
        if text.endswith("\n"):  # 쓰는 중인 파일은 다음에 읽는다
            CTL.unlink(missing_ok=True)
            word = text.split()
            if word[:1] == ["cpu"]:
                start_workers()
                stop_at = time.monotonic() + float(word[1]) if word[1:] else None
            elif word == ["mem"]:
                mem_since = time.monotonic()
            elif word == ["config"]:
                CONF.touch()
                stop_at = None
                start_workers()
            elif word == ["none"]:
                mem_since = stop_at = None
                CONF.unlink(missing_ok=True)
                cache.clear()
                stop_workers()
        if stop_at and time.monotonic() >= stop_at:
            stop_at = None
            stop_workers()
        if mem_since:
            target = min(CACHE_MB, int((time.monotonic() - mem_since) * GROW_MB))
            while len(cache) < target:
                cache.append(b"x" * (1 << 20))


class Server(ThreadingHTTPServer):
    request_queue_size = 512  # 손님이 몰려도 연결을 거절하지 않게


if __name__ == "__main__":
    if NAME != "bank":
        out = (TELEMETRY / f"{NAME}.jsonl").open("a")
        (TELEMETRY / f"{NAME}.id").write_text(socket.gethostname())
    if CONF.exists():
        start_workers()
    threading.Thread(target=watch, daemon=True).start()
    Server(("", 8080), Handler).serve_forever()
