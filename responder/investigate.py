"""AI 조사. case_id가 live-로 시작하면 쇼핑몰의 실제 기록으로 자료를 만들고 1차 Agent를 부른다 (API 비용이 든다).
아니면 1차 Agent가 낸 답을 저장해 둔 파일에서 꺼낸다 (0원)."""
import json
import os
import subprocess
import time
from functools import cache
from pathlib import Path

ROOT = Path(__file__).parents[1]
LIVE = ROOT / ".live"  # 장애마다 폴더 하나: 자료, summary.json, chart.json, runs/<몇 번째 조사>
PYTHON = ROOT.parent / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")  # 1차 Agent와 pandas가 있는 파이썬
PREPARE, ASK = [PYTHON, ROOT / "live/prepare.py"], [PYTHON, ROOT / "live/ask.py"]
ASK_LIMIT = 300  # 조사 제한 시간 (초). 1차 기록에서 가장 오래 걸린 것이 178초


@cache
def saved():
    return json.loads((ROOT / "data/saved_answers.json").read_text(encoding="utf-8"))


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summary(case_id):
    """변화량(change)과 계산 규칙이 고른 서비스(rule_service). live-면 자료부터 만든다. 이미 만들었으면 다시 만들지 않는다."""
    if not case_id.startswith("live-"):
        return saved()[case_id]
    path = LIVE / case_id / "summary.json"  # prepare.py가 맨 마지막에 쓴다
    if not path.exists():
        r = subprocess.run([*PREPARE, case_id, "--out", path.parent], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=120, env=os.environ | {"PYTHONUTF8": "1"})
        if r.returncode:
            raise RuntimeError("자료를 만들지 못함: " + r.stderr.strip()[-500:])
    return read(path)


def investigate(case_id, hints):
    if not case_id.startswith("live-"):
        return saved()[case_id]  # 저장된 답이라 사람의 의견(hints)이 반영되지 않는다
    facts = summary(case_id)
    return ask(LIVE / case_id, case_id, hints) | {k: facts[k] for k in ("rule_service", "change")}


def ask(tasks, case_id, hints):
    """AI를 부르기 전에 '시작함' 표시부터 남긴다. 도중에 꺼졌다 켜지면 새로 부르지 않고, 먼저 부른 조사의 답을 기다린다.
    그 조사도 함께 꺼졌다면 시간이 다 됐을 때 오류가 되어 사람에게 넘어간다."""
    n = len(hints) + 1
    out, proc = tasks / "runs" / str(n), None
    out.mkdir(parents=True, exist_ok=True)
    started, answer = out / "started", out / "answer.json"
    try:
        started.touch(exist_ok=False)
    except FileExistsError:
        pass
    else:
        (out / "hints.json").write_text(json.dumps(hints, ensure_ascii=False), encoding="utf-8")
        with (out / "run.log").open("w", encoding="utf-8") as log:
            # 작업 처리기에서 Ctrl+C를 눌러도 조사는 끝까지 간다
            proc = subprocess.Popen([*ASK, tasks, case_id, str(n)], cwd=ROOT.parent / "context-rca", stdout=log, stderr=log,
                                    env=os.environ | {"PYTHONUTF8": "1"}, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    end = started.stat().st_mtime + ASK_LIMIT
    while not answer.exists():
        if proc and proc.poll() is not None and not answer.exists():
            raise RuntimeError(f"AI 조사가 답 없이 끝남. {out / 'run.log'}")
        if time.time() > end:
            if proc:
                proc.kill()
            raise TimeoutError(f"AI 조사가 {ASK_LIMIT}초 안에 끝나지 않음")
        time.sleep(0.2)
    return read(answer)
