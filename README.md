# rca-responder

AI와 계산 규칙이 일치할 때만 재시작 승인을 요청하고, 안 고쳐지면 사람에게 넘기는 장애 대응 Agent.

지금 되는 것: 알림 접수 → 조사(저장된 AI 답) → 믿을지 판단 → 사람 승인. **재시작은 아직 없다.**

## 실행 (Windows, PostgreSQL 17과 uv 필요)

처음 한 번:

```powershell
uv sync
& "C:\Program Files\PostgreSQL\17\bin\initdb.exe" -D .pgdata -U responder -A trust -E UTF8 --locale=C
Add-Content .pgdata\postgresql.conf "listen_addresses='127.0.0.1'`nport=5433"
```

켜기 (뒤의 두 개는 창을 따로 연다):

```powershell
uv run python db.py start
uv run uvicorn responder.app:app --port 8017
uv run python -m responder.worker
```

http://localhost:8017 을 열고, 알림을 하나 보낸다:

```powershell
Invoke-RestMethod http://localhost:8017/alerts -Method Post -ContentType application/json -Body '{"alert_id": "a1", "case_id": "re2-ob-0012"}'
```

테스트: `uv run pytest` (DB가 켜져 있어야 한다)
