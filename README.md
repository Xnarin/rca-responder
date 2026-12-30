# Radix

Radix는 라틴어로 뿌리라는 뜻이다. 장애의 뿌리 원인을 찾는다.

AI와 계산 규칙이 일치할 때만 재시작 승인을 요청하고, 안 고쳐지면 사람에게 넘기는 장애 대응 Agent.

지금 되는 것: 알림 접수 → 조사(저장된 AI 답) → 믿을지 판단 → 사람 승인 → 컨테이너 재시작 → 복구 확인. 낫지 않으면 다시 재시작하지 않고 사람에게 넘긴다.

로그인이 없는 로컬 시연용이다. 재시작할 수 있는 컨테이너는 `targets.json`에 적은 것뿐이다.

## 실행 (Windows, PostgreSQL 17, uv, Docker Desktop 필요)

처음 한 번:

```powershell
uv sync
& "C:\Program Files\PostgreSQL\17\bin\initdb.exe" -D .pgdata -U responder -A trust -E UTF8 --locale=C
Add-Content .pgdata\postgresql.conf "listen_addresses='127.0.0.1'`nport=5433"
```

켜기 (마지막 두 개는 창을 따로 연다):

```powershell
docker compose up -d
uv run python db.py start
uv run uvicorn responder.app:app --port 8017
uv run python -m responder.worker
```

http://localhost:8017 을 열고 **연습 장애 보내기**를 누른다. 연습용 컨테이너를 실제로 고장 내고 알림을 보낸다. AI의 답은 저장해 둔 것이다.

## 두 번 재시작하지 않는 방법

재시작하기 전에 기록을 먼저 저장한다. 도중에 꺼졌다 켜지면 컨테이너가 켜진 시각을 비교한다. 바뀌었으면 이미 재시작한 것이고, 그대로면 확실하지 않으니 사람에게 넘긴다.

테스트: `uv run pytest` (DB와 연습용 컨테이너가 켜져 있어야 한다). 안전 시험 여덟 가지는 `tests/test_safety.py`에 있다.
