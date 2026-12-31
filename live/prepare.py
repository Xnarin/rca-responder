"""알림 직전 15분의 쇼핑몰 기록으로 1차 Agent가 읽을 문제 폴더를 만든다 (설계_쇼핑몰.md 5.3절). AI를 부르지 않는다.
Radix/.venv로 실행. 보통은 responder/investigate.py가 부른다.

    python live/prepare.py live-<알림 시각> --out <문제 묶음 폴더> [--collector http://127.0.0.1:8102]

summary.json은 맨 마지막에 만든다. 이 파일이 있으면 자료가 다 된 것이다."""
import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

import pandas as pd
from RCAEval.agent import toolkit
from RCAEval.benchmark.scoring import to_service

SERVICES = ["front", "catalog", "cart", "order", "payment"]
BEFORE, AFTER = 600, 300  # 알림 앞 15분을 평소 10분 + 이상 5분으로 나눈다
STEP, BUCKETS = 15, (BEFORE + AFTER) // 15
# 1차 task.json의 말 그대로
ANSWER_FORMAT = ('Write one JSON line per case to a predictions file: {"case_id": "<case_id>", "ranks": ["<candidate>", ...]}, '
                 "most likely root cause first. A candidate is a service from candidate_services (scored at service level) or a "
                 "<service>_<indicator> column from candidate_indicators (scored at service and indicator level). Optional fields: "
                 'reasoning, model, and usage {"input_tokens", "output_tokens", "cost_usd", "wall_time_s", "tool_calls"}.')


def facts(case_dir):
    """변화량(change)과 계산 규칙이 고른 서비스(rule_service). 평소 값이 0인 지표는 보지 않는다.
    0에서 조금만 늘어도 수억 배가 되어, 원인 대신 실패가 드러난 앞쪽 서비스를 고르기 때문이다."""
    kit = toolkit.CaseToolkit(str(case_dir))
    d, t = kit.metrics(), kit.inject_time
    cols = [c for c in d.columns if c != "time"]
    b = d.loc[(d.time >= kit.window["start"]) & (d.time < t), cols]
    a = d.loc[(d.time >= t) & (d.time < t + AFTER), cols]
    mb, ma, sd = b.mean(), a.mean(), b.std().fillna(0)
    z = ((ma - mb).abs() / (sd + 0.05 * mb.abs() + 1e-9))[mb.abs() > 1e-9]
    order = (to_service(c) for c in z.sort_values(ascending=False).index)
    rule = next((s for s in order if s in set(kit.task["candidate_services"])), None)
    return {"change": round(float(z.max()), 2), "rule_service": rule}


def dump(path, value, **kw):
    path.write_text(json.dumps(value, allow_nan=False, **kw), encoding="utf-8")


def fetch(collector, name, start, end, path):
    with urllib.request.urlopen(f"{collector}/{name}?start={start}&end={end}", timeout=60) as r:
        path.write_bytes(r.read())


def check_metrics(times, start, alert):
    if not len(times):
        sys.exit("지표 기록이 하나도 없음")
    if times[0] > start + 10:
        sys.exit(f"지표 기록이 15분보다 짧음: 첫 줄이 {times[0] - start:.0f}초 늦게 시작")
    if times[-1] < alert - 10:
        sys.exit(f"지표 기록이 알림 직전까지 없음: 마지막 줄이 알림 {alert - times[-1]:.0f}초 전")
    gap = max((b - a for a, b in zip(times, times[1:])), default=0)
    if gap > 10:
        sys.exit(f"지표 기록이 중간에 {gap:.0f}초 빔")


def series(path, start, frame, how, columns, empty=None):
    """frame(bucket, name, v)을 15초 묶음 표로 만든다. 요청이나 줄이 없던 칸은 empty (None이면 빈칸)."""
    wide = getattr(frame.groupby(["bucket", "name"])["v"], how[0])(*how[1:]).unstack()
    wide = wide.reindex(index=range(BUCKETS), columns=columns)
    if empty is not None:
        wide = wide.fillna(empty).astype(int)
    wide.insert(0, "time", [start + STEP * i for i in range(BUCKETS)])
    wide.to_csv(path, index=False)


def bucketed(table, column, start, per_second):
    return (table[column].astype("int64") - start * per_second) // (STEP * per_second)


def chart(case_dir, alert):
    """화면 그래프용. 2차_실험1/export_metrics.py와 같은 식 ('평소에서 벗어난 정도'). AI의 답이 아직 없어 서비스를 모두 넣는다."""
    kinds = {"cpu": "cpu", "mem": "mem", "latency": "latency-90", "socket": "socket", "diskio": "diskio"}
    step, t = 10, alert - AFTER
    m = pd.read_csv(case_dir / "metrics.csv").drop_duplicates("time").set_index("time").sort_index()
    m = m.reindex(range(t - BEFORE, alert)).ffill(limit=60)
    base = m.loc[t - BEFORE:t - 1]
    mean, sd = base.mean(), base.std().fillna(0)
    smooth = m.rolling(60, min_periods=10).mean().bfill().ffill()
    dev = ((smooth - mean).abs() / (sd + .05 * mean.abs() + 1e-9)).loc[:, mean.abs() > 1e-9].iloc[::step].round(1).fillna(0)
    lines = {}
    for service in SERVICES:
        got = {k: dev[f"{service}_{c}"].tolist() for k, c in kinds.items() if f"{service}_{c}" in dev}
        if got:
            lines[service] = got
    order = sorted(lines, key=lambda s: max(max(v) for v in lines[s].values()), reverse=True)
    return {"step": step, "before": BEFORE, "after": AFTER, "services": {s: lines[s] for s in order}, "watched": len(lines)}


def prepare(case_id, out, collector):
    match = re.fullmatch(r"live-(\d+)", case_id)
    if not match:
        sys.exit(f"case_id는 live-<알림 시각> 모양이어야 함: {case_id}")
    alert = int(match[1])
    start = alert - BEFORE - AFTER
    case = out / "cases" / case_id
    case.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").unlink(missing_ok=True)

    for name in ("metrics.csv", "logs.csv", "traces.csv"):
        fetch(collector, name, start, alert, case / name)  # end는 포함하지 않으므로 알림 뒤의 자료는 없다
    metrics = pd.read_csv(case / "metrics.csv")
    check_metrics(sorted(metrics["time"]), start, alert)

    # 작업별 90% 시간(ms)과 실패 수
    spans = pd.read_csv(case / "traces.csv", keep_default_na=False)
    spans = spans.assign(bucket=bucketed(spans, "startTime", start, 1_000_000),
                         name=spans["serviceName"].astype(str) + "_" + spans["operationName"].astype(str),
                         v=spans["duration"].astype(float) / 1000)
    ops = sorted(set(spans["name"]))
    series(case / "tracets_lat.csv", start, spans, ("quantile", 0.9), ops)
    series(case / "tracets_err.csv", start, spans.assign(v=spans["statusCode"].astype(int) >= 500), ("sum",), ops, empty=0)

    # 로그 종류별 줄 수. 번호는 (서비스, 종류) 가나다순
    logs = pd.read_csv(case / "logs.csv", dtype=str, keep_default_na=False)
    kinds = list(zip(logs["container_name"], logs["message"].map(toolkit.mask_message)))
    number = {k: n for n, k in enumerate(sorted(set(kinds)), 1)}
    logs = logs.assign(bucket=bucketed(logs, "timestamp", start, 1_000_000_000),
                       name=[f"{s}_{number[s, p]}" for s, p in kinds], v=1)
    series(case / "logts.csv", start, logs, ("sum",), [f"{s}_{n}" for (s, _), n in number.items()], empty=0)
    dump(case / "log_templates.json", {str(n): {"template": p, "container": [s]} for (s, p), n in number.items()}, indent=4)

    names = [c.replace("_latency-90", "_latency") for c in metrics.columns if c != "time"]  # 도구가 바꾸는 이름
    files = {k: f"{k}.csv" for k in ("metrics", "logs", "logts", "traces", "tracets_err", "tracets_lat")}
    dump(case / "task.json", {
        "schema_version": 1, "case_id": case_id, "dataset": "shop", "system": "Online shop",
        "inject_time": alert - AFTER, "standard_window": {"start": start, "end": alert},
        "files": files | {"log_templates": "log_templates.json"},
        "candidate_services": SERVICES, "candidate_indicators": names, "answer_format": ANSWER_FORMAT}, indent=2)
    dump(out / "manifest.json", {"schema_version": 1, "dataset": "shop", "system": "Online shop",
                                 "n_cases": 1, "case_ids": [case_id]}, indent=2)

    summary = facts(case)
    dump(out / "chart.json", chart(case, alert), separators=(",", ":"))
    part = out / "summary.part"
    dump(part, summary)  # 변화량이 NaN이면 여기서 실패한다
    os.replace(part, out / "summary.json")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("case_id")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--collector", default="http://127.0.0.1:8102")
    a = p.parse_args()
    prepare(a.case_id, a.out, a.collector)
