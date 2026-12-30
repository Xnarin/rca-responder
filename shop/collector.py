"""기록 모으기 (설계_쇼핑몰.md 4.2절).

1초마다 다섯 서비스의 cgroup을 읽어 samples.jsonl에 쓰고,
HTTP로 /metrics.csv, /logs.csv, /traces.csv?start=&end= (유닉스 초, end 미포함)를 준다.
"""
import csv
import io
import json
import math
import threading
import time
from bisect import bisect_left, bisect_right
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

SERVICES = ["front", "catalog", "cart", "order", "payment"]
COLUMNS = ["cpu", "mem", "diskio", "workload", "error", "latency-90"]
TELEMETRY, CGROUP = Path("/telemetry"), Path("/cgroup/docker")
WINDOW = 15


def read_cgroup(service):
    """[CPU 누적 us, 메모리 바이트, 디스크 누적 바이트]. 재시작 중이라 못 읽으면 None."""
    try:
        cid = (TELEMETRY / f"{service}.id").read_text().strip()  # 컨테이너를 다시 만들면 바뀐다
        if len(cid) < 12 or not cid.isalnum():
            return None
        folder = next(CGROUP.glob(cid + "*"))
        cpu = dict(line.split() for line in (folder / "cpu.stat").read_text().splitlines())
        disk = sum(int(v) for part in (folder / "io.stat").read_text().split()
                   for k, _, v in [part.partition("=")] if k in ("rbytes", "wbytes"))
        return [int(cpu["usage_usec"]), int((folder / "memory.current").read_text()), disk]
    except (OSError, ValueError, KeyError, StopIteration):
        return None


def sample_forever():
    t = 0
    with (TELEMETRY / "samples.jsonl").open("a") as out:
        out.write("\n")  # 앞에서 쓰다 만 줄이 있으면 끊어 준다
        while True:
            t = max(t + 1, math.ceil(time.time()))  # 정수 초에 맞추고, 같은 초는 두 번 쓰지 않는다
            time.sleep(max(0, t - time.time()))
            row = {"t": t, "at": time.time(), "s": {s: read_cgroup(s) for s in SERVICES}}
            out.write(json.dumps(row) + "\n")
            out.flush()


def read_lines(name):
    try:
        text = (TELEMETRY / name).read_text(errors="replace")
    except OSError:
        return
    for line in text.split("\n")[:-1]:  # 마지막 조각은 비었거나 쓰는 중인 줄
        try:
            yield json.loads(line)
        except ValueError:
            pass


def rate(samples, index):
    """창 안 표본들의 누적값 증가분 / 실제 시간. samples는 (실제 시각, 값들)."""
    if len(samples) < 2:
        return ""
    grown = 0
    for (_, a), (_, b) in zip(samples, samples[1:]):
        grown += b[index] - a[index] if b[index] >= a[index] else b[index]  # 줄었으면 재시작: 0부터
    return grown / (samples[-1][0] - samples[0][0])


def p90(values):
    values = sorted(values)
    pos = 0.9 * (len(values) - 1)
    low = int(pos)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (pos - low)


def metrics(start, end):
    # ponytail: 요청마다 파일 전체를 읽는다. 며칠씩 켜 둘 거면 파일을 시간별로 나눈다
    samples = {r["t"]: r for r in read_lines("samples.jsonl") if start - WINDOW <= r["t"] < end}
    times = sorted(samples)
    requests = {}
    for s in SERVICES:
        spans = sorted((r["start_us"] + r["dur_us"], r["dur_us"], r["status"])
                       for r in read_lines(f"{s}.jsonl")
                       if r["kind"] == "span"
                       and (start - WINDOW) * 1e6 < r["start_us"] + r["dur_us"] <= end * 1e6)
        requests[s] = ([x[0] for x in spans], [x[1] for x in spans], [x[0] for x in spans if x[2] >= 500])
    yield ["time"] + [f"{s}_{c}" for s in SERVICES for c in COLUMNS]
    for t in times[bisect_left(times, start):]:
        window = times[bisect_left(times, t - WINDOW):bisect_right(times, t)]
        row = [t]
        for s in SERVICES:
            now = samples[t]["s"].get(s)
            if now:
                seen = [(samples[u]["at"], samples[u]["s"][s]) for u in window if samples[u]["s"].get(s)]
                cpu, disk = rate(seen, 0), rate(seen, 2)
                row += [cpu if cpu == "" else round(cpu / 1e4, 3), now[1],  # us/초 -> 코어 하나 = 100
                        disk if disk == "" else round(disk, 1)]
            else:
                row += ["", "", ""]
            ends, durs, errors = requests[s]
            low, high = bisect_right(ends, (t - WINDOW) * 1e6), bisect_right(ends, t * 1e6)
            failed = bisect_right(errors, t * 1e6) - bisect_right(errors, (t - WINDOW) * 1e6)
            row += [round((high - low) / WINDOW, 4), round(failed / WINDOW, 4),
                    round(p90(durs[low:high]) / 1e6, 6) if high > low else ""]
        yield row


def logs(start, end):
    rows = sorted((r["ts_ns"], s, r["message"]) for s in SERVICES for r in read_lines(f"{s}.jsonl")
                  if r["kind"] == "log" and start * 1e9 <= r["ts_ns"] < end * 1e9)
    return [("timestamp", "container_name", "message")] + rows


def traces(start, end):
    rows = sorted(((r["trace"], r["span"], r["parent"], s, r["op"], r["start_us"], r["dur_us"], r["status"])
                   for s in SERVICES for r in read_lines(f"{s}.jsonl")
                   if r["kind"] == "span" and r["start_us"] >= start * 1e6
                   and r["start_us"] + r["dur_us"] < end * 1e6),  # 끝난 시각이 end 앞인 것만
                  key=lambda row: row[5])
    return [("traceID", "spanID", "parentSpanID", "serviceName", "operationName",
             "startTime", "duration", "statusCode")] + rows


PAGES = {"/metrics.csv": metrics, "/logs.csv": logs, "/traces.csv": traces}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path not in PAGES:
            return self.send_error(404)
        try:
            query = parse_qs(url.query)
            start, end = float(query["start"][0]), float(query["end"][0])
            if not (math.isfinite(start) and math.isfinite(end)):
                raise ValueError
        except (KeyError, ValueError):
            return self.send_error(400, "start and end must be unix seconds")
        buffer = io.StringIO()
        csv.writer(buffer).writerows(PAGES[url.path](start, end))
        data = buffer.getvalue().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def check():
    """python collector.py check: 재시작 뒤 누적값이 줄어도 튀지 않는지."""
    assert rate([(0, [100]), (1, [200]), (2, [30]), (3, [50])], 0) == (100 + 30 + 20) / 3
    assert rate([(0, [100])], 0) == ""
    assert p90([5]) == 5 and p90(range(11)) == 9
    print("ok")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["check"]:
        check()
    else:
        threading.Thread(target=sample_forever, daemon=True).start()
        ThreadingHTTPServer(("", 8080), Handler).serve_forever()
