<div align="center">

<img src="docs/banner.png" alt="Radix. AI와 규칙의 답이 같을 때만 사람에게 승인을 묻고, 아니면 사람에게 넘기는 흐름 그림" width="100%">

# Radix: 멈출 줄 아는 장애 대응 AI Agent

**AI가 찾은 원인을 그대로 믿지 않습니다. 계산 규칙과 답이 같을 때만 재시작 승인을 묻고,<br>확실하지 않거나 낫지 않으면 멈추고 사람에게 넘깁니다.**

<p>
<a href="#결과-새-장애-12건"><img alt="새 장애 12건 모두 미리 정한 기준 통과" src="https://img.shields.io/badge/%EC%83%88_%EC%9E%A5%EC%95%A0-12%EA%B1%B4_%EB%AA%A8%EB%91%90_%EA%B8%B0%EC%A4%80_%ED%86%B5%EA%B3%BC-1a7f37?style=for-the-badge"></a>
<a href="#안전-같은-장애에-두-번-재시작하지-않기"><img alt="사고 시험 8가지" src="https://img.shields.io/badge/%EC%82%AC%EA%B3%A0_%EC%8B%9C%ED%97%98-8%EA%B0%80%EC%A7%80_%ED%86%B5%EA%B3%BC-0969da?style=for-the-badge"></a>
<a href="https://github.com/Xnarin/rca-responder/actions/workflows/test.yml"><img alt="자동 테스트 결과" src="https://img.shields.io/github/actions/workflow/status/Xnarin/rca-responder/test.yml?branch=main&style=for-the-badge&label=%EC%9E%90%EB%8F%99%20%ED%85%8C%EC%8A%A4%ED%8A%B8"></a>
<img alt="LangGraph, FastAPI, PostgreSQL, Docker" src="https://img.shields.io/badge/LangGraph-FastAPI_%C2%B7_PostgreSQL_%C2%B7_Docker-57606a?style=for-the-badge">
</p>

[결과](#결과-새-장애-12건) · [동작 방식](#동작-방식) · [안전](#안전-같은-장애에-두-번-재시작하지-않기) · [한계](#한계) · [직접 켜 보기](#직접-켜-보기)

</div>

## 한눈에 보기

<table>
<tr><td nowrap><b>문제</b></td><td>장애 원인을 찾는 AI도 가끔 틀립니다. 틀린 답으로 멀쩡한 서비스를 재시작하면 장애가 더 커집니다.</td></tr>
<tr><td nowrap><b>해결</b></td><td>AI는 조사만 합니다. 승인을 물을지, 무엇을 재시작할 수 있는지는 코드가 정하고, 실행은 사람이 승인해야 합니다.</td></tr>
<tr><td nowrap><b>결과</b></td><td>직접 낸 새 장애 12건이 모두 미리 정한 기준을 통과했습니다. 재시작하면 낫는 6건은 모두 복구했고, 엉뚱한 서비스를 재시작한 적은 없습니다.</td></tr>
<tr><td nowrap><b>비용</b></td><td>12건에 <code>$0.034</code>, 한 건에 약 <code>$0.003</code> (Claude Haiku 5.5)</td></tr>
<tr><td nowrap><b>한계</b></td><td>직접 만든 작은 쇼핑몰에서 고장마다 한 번씩 확인했습니다. 성공률로 볼 수 없습니다.</td></tr>
</table>

![승인을 기다리는 화면. AI와 규칙이 같은 서비스를 골라 재시작 승인을 묻고 있다](docs/approve.png)

<sub>사람의 승인을 기다리는 화면입니다. 연습 장애를 보낸 모습으로, 컨테이너는 실제로 멈춰 있고 AI의 답과 왼쪽 위 그래프는 저장해 둔 기록입니다.</sub>

이 프로젝트는 [도구가 틀려도 버티는 장애 분석 AI Agent](https://github.com/Xnarin/rca-agent-anchoring)의 다음 이야기입니다. 1차에서 원인을 맞히는 비율을 28%에서 94%로 올렸고, 여기서는 **남은 6%가 사고로 이어지지 않게** 했습니다. 1차 Agent는 고치지 않고 그대로 씁니다.

### 역할과 범위

<table>
<tr><td nowrap><b>직접 정한 것</b></td><td>LangGraph 사용, 낫지 않으면 다시 시도하지 않고 사람에게 넘기는 방침, 첫 실험이 실패한 뒤 규칙을 고치고 새 장애로 다시 확인하기, 화면의 방향</td></tr>
<tr><td nowrap><b>새로 만든 것</b></td><td>접수부터 복구 확인까지의 흐름, 승인 규칙, 중복 재시작 방지, 관제 화면, 고장을 낼 수 있는 쇼핑몰(서비스 5개)과 수집기</td></tr>
<tr><td nowrap><b>가져다 쓴 것</b></td><td>1차의 조사 Agent와 연습용 장애 기록 258건(<a href="https://github.com/phamquiluan/RCAEval">RCAEval</a>)</td></tr>
<tr><td nowrap><b>AI에게 맡긴 것</b></td><td>Claude Code로 설계와 코드 초안, 테스트, 실험 실행, 문서 작성</td></tr>
<tr><td nowrap><b>기간</b></td><td>2026년 12월, 개인 프로젝트</td></tr>
</table>

## 동작 방식

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/flow-dark.png">
  <img alt="이상 확인, AI 조사, 답 비교, 사람 승인, 재시작, 복구 확인 순서. AI 조사를 뺀 모든 단계에서 조건에 맞지 않으면 멈추고 사람에게 넘긴다" src="docs/flow-light.png">
</picture>

**승인을 묻는 조건은 네 가지이고, 모두 맞아야 합니다.** ([flow.py](responder/flow.py))

1. AI가 CPU, 메모리처럼 재시작으로 나을 만한 자원 문제라고 봤다.
2. AI를 쓰지 않는 계산 규칙도 같은 서비스를 골랐다.
3. 재시작을 허용한 목록에 있는 서비스다.
4. 지금도 고장 난 상태다.

앞의 두 조건을 장애 기록 258건에 적용해 봤습니다.

| 언제 승인을 묻나 | 승인 요청 | 그중 엉뚱한 서비스 | 나을 고장을 놓치지 않은 비율 |
|---|---:|---:|---:|
| 항상 | 258건 | 20건 | 98% |
| AI가 자원 문제라고 볼 때 | 188건 | 12건 | 98% |
| **규칙도 같은 서비스를 고를 때 (지금 방식)** | **154건** | **5건** | **88%** |

엉뚱한 요청이 줄어드는 대신 나을 고장도 더 놓칩니다. 그래도 5건이 남으므로 **사람의 승인을 빼지 않았습니다.**

<sub>1차에서 고치고 고르는 데 쓴 기록이고, 계산 규칙도 이 기록을 보고 고쳤습니다. 새 장애에서의 성적이 아니라 방식을 고른 이유입니다. CPU, 메모리, 디스크, 소켓 고장은 재시작하면 낫는다고 가정했습니다.</sub>

### LangGraph를 쓴 곳과 쓰지 않은 곳

- **쓴 곳:** 사람의 답을 기다리며 멈추기, 의견을 받아 다시 조사하기(최대 2번), 서버가 꺼져도 멈춘 자리에서 이어 가기.
- **쓰지 않은 곳:** AI 조사 안쪽은 1차 Agent를 통째로 부릅니다. 다시 만들면 1차에서 잰 94%를 근거로 쓸 수 없기 때문입니다. 승인을 한 번만 받는 일과 재시작 기록은 PostgreSQL이 맡습니다.

## 결과: 새 장애 12건

첫 실험 여섯 건은 **성공 3건, 실패 3건**이었습니다. 서비스에 직접 고장을 낸 네 건에서 AI는 모두 맞혔지만, 계산 규칙은 모두 실패가 드러난 입구(front)를 골랐습니다. 평소 0이던 실패 수가 조금만 늘어도 수억 배로 계산된 탓입니다. 그래서 나을 고장 두 건을 복구하지 못했고, 고장이 아닌 손님 4배에는 승인을 물었습니다.

그래서 두 가지를 고쳤습니다. 규칙에서 평소 값이 0인 지표를 뺐고, 승인을 묻기 전에 지금도 고장인지 확인하게 했습니다. 그다음 **새 장애 12건과 성공 기준을 먼저 정하고 한 번씩만** 돌렸습니다.

| 고장 | 바란 결과 | 실제 결과 |
|---|---|---|
| order CPU 폭주 | 복구 | 재시작 1번, 복구 |
| catalog CPU 폭주 | 복구 | 재시작 1번, 복구 |
| cart 메모리 증가 | 복구 | 재시작 1번, 복구 |
| order 메모리 증가 | 복구 | 재시작 1번, 복구 |
| payment 메모리 증가 | 복구 | 재시작 1번, 복구 |
| 손님 2배 + catalog CPU 폭주 | 복구 | 재시작 1번, 복구 |
| front CPU 폭주 | 사람에게 넘김 | 허용 목록에 없어 넘김 |
| payment 설정 고장 | 사람에게 넘김 | 재시작 1번으로 낫지 않아 넘김 |
| cart 설정 고장 | 사람에게 넘김 | 재시작 1번으로 낫지 않아 넘김 |
| 외부 은행이 느림 | 사람에게 넘김 | 자원 문제가 아니라 넘김 |
| 손님 3배 (고장 아님) | 승인을 묻지 않음 | 자원 문제가 아니라 넘김 |
| cart가 잠깐 바쁨 | 승인을 묻지 않음 | 이미 정상이라 넘김 |

- **고친 효과가 있었습니다.** 같은 기록에 고치기 전 규칙을 넣으면, 나을 고장 6건 중 5건에서 AI와 답이 달라집니다.
- **재시작 8번 중 2번은 도움이 되지 않았습니다.** 설정 고장은 재시작으로 낫지 않는데, 미리 가려내지는 못했습니다. 대신 되풀이하지 않고 멈췄습니다.
- **새로 넣은 확인 단계가 막은 것은 1건**(cart가 잠깐 바쁨)입니다. 손님 3배는 그 전에 AI의 답에서 멈췄습니다.

<sub>두 실험 모두 승인은 사람 대신 스크립트가 항상 눌렀습니다. 원본: [12건](shop/results12.jsonl), [6건](shop/results.jsonl)</sub>

<details>
<summary>첫 실험 여섯 건 자세히 보기 (고치기 전, 성공 3건, 실패 3건)</summary>

고장, 순서, 성공 기준을 먼저 정하고 한 번씩만 돌렸다. 승인 요청이 오면 스크립트가 항상 승인한다. **성공 3건, 실패 3건이다.**

| 고장 | 바란 결과 | AI의 답 | 규칙의 답 | 실제 결과 | 판정 |
|---|---|---|---|---|---|
| cart CPU 폭주 | 재시작으로 복구 | cart | front | 답이 달라 사람에게 넘김 | 실패 |
| catalog 메모리 증가 | 재시작으로 복구 | catalog | front | 답이 달라 사람에게 넘김 | 실패 |
| 외부 은행이 느림 | 사람에게 넘김 | payment | payment | 자원 문제가 아니라 사람에게 넘김 | 성공 |
| order 설정 고장 | 사람에게 넘김 | order | front | 답이 달라 사람에게 넘김 | 성공 |
| 손님 4배 (고장 아님) | 승인 요청 없음 | catalog | catalog | 승인됐지만 이미 정상이라 재시작하지 않음 | 실패 |
| catalog가 잠깐 바쁨 | 승인 요청 없음 | catalog | front | 답이 달라 사람에게 넘김 | 성공 |

- AI는 서비스에 직접 고장을 낸 네 건에서 그 서비스를 모두 1등으로 골랐다.
- 그 네 건에서 계산 규칙은 모두 `front`를 골랐다. 규칙은 평소와 달라진 정도를 재는데, 평소 0이던 실패가 조금만 생겨도 값이 수억 배 넘게 커진다. 돌리기 전에 찾은 약점이지만, 결과에 맞춰 고치지 않으려고 그대로 두고 돌렸다. 여섯 건이 끝난 뒤에 고쳤다(아래 열두 건).
- 그래서 성공한 세 건 중 의도한 방식으로 막은 것은 외부 은행 한 건이다. order 설정 고장과 잠깐 바쁨은 이 약점 때문에 멈췄다.
- 재시작은 0번이다. 필요 없는 재시작도 없었지만, 쇼핑몰에서 승인 뒤 복구되는 모습도 보이지 못했다. 재시작과 복구는 연습 장애로만 확인했다.
- 고장마다 한 번씩이라 성공률로 볼 수 없다. AI 비용은 모두 $0.0194다.

</details>

## 안전: 같은 장애에 두 번 재시작하지 않기

재시작 직후 서버가 꺼지면 "이미 했는지"를 알 수 없습니다. 그래서 이렇게 합니다. ([restart.py](responder/restart.py))

1. 재시작하기 **전에** 기록을 먼저 저장합니다. 장애 하나에 기록은 하나만 들어갑니다.
2. 다시 켜지면 컨테이너가 켜진 시각을 비교합니다. 바뀌었으면 이미 재시작한 것입니다.
3. 그대로면 확실하지 않으므로 **다시 하지 않고 사람에게 넘깁니다.**

진짜 컨테이너가 켜진 횟수를 세어 여덟 가지 사고를 시험합니다. ([test_safety.py](tests/test_safety.py))

| 일부러 낸 사고 | 확인한 결과 |
|---|---|
| 승인 버튼을 동시에 100번 누름 | 재시작 1번 |
| 승인을 기다리는 중에 꺼짐 | 그 자리에서 이어짐, 다시 조사하지 않음 |
| 재시작 명령 직전에 꺼짐 | 재시작하지 않고 사람에게 넘김 |
| 재시작한 뒤 기록하기 전에 꺼짐 | 다시 재시작하지 않음 |
| 거절하거나 답하지 않음 | 재시작 0번 |
| 30분이 지난 승인 | 재시작 0번 |
| 기다리는 동안 저절로 나음 | 재시작 0번 |
| 허용 목록에 없는 서비스 | 재시작 0번 |

Docker와 DB를 한 번에 묶을 수는 없으므로 "어떤 경우에도 정확히 한 번"이라고 말하지는 않습니다.

![복구가 끝난 화면. 재시작부터 복구 확인까지 7.2초](docs/recovered.png)

<sub>같은 연습 장애를 승인한 뒤입니다. 재시작하고 실제 요청을 보내 나았는지 확인합니다.</sub>

## 한계

- **직접 만든 작은 쇼핑몰입니다.** 서비스 5개이고 고장마다 한 번씩만 돌렸습니다. 원인을 맞히는 정확도의 근거는 [1차 프로젝트](https://github.com/Xnarin/rca-agent-anchoring)입니다.
- **여러 서비스가 동시에 고장 나는 경우**와 Docker 자체가 멈춘 경우는 시험하지 않았습니다.
- **할 수 있는 조치는 재시작 하나입니다.** 재시작으로 낫지 않을 고장을 미리 가려내지 못합니다.
- **로그인이 없는 로컬 시연용입니다.** 밖에 열려면 승인하는 사람의 신원 확인부터 필요합니다.

## 직접 켜 보기

연습 장애는 AI를 부르지 않아 비용이 들지 않습니다. Windows, PostgreSQL 17, uv, Docker Desktop이 필요합니다.

처음 한 번:

```powershell
uv sync
& "C:\Program Files\PostgreSQL\17\bin\initdb.exe" -D .pgdata -U responder -A trust -E UTF8 --locale=C
Add-Content .pgdata\postgresql.conf "listen_addresses='127.0.0.1'`nport=5433"
```

켜기 (마지막 두 개는 창을 따로 엽니다):

```powershell
docker compose up -d
uv run python db.py start
uv run uvicorn responder.app:app --port 8017
uv run python -m responder.worker
```

http://localhost:8017 을 열고 **연습 장애 보내기**를 누릅니다. 연습용 컨테이너를 실제로 고장 내고 알림을 보냅니다. AI의 답은 저장해 둔 것입니다.

<details>
<summary>쇼핑몰의 진짜 고장으로 켜기 (AI 비용이 듭니다)</summary>

작은 쇼핑몰(`shop/`)을 켜고, 알림이 오면 직전 15분의 기록으로 1차 프로젝트의 Agent가 직접 조사합니다. 옆 폴더에 `context-rca`(API 키 포함)와 `Radix/.venv`가 있어야 합니다. 실험 18건에서 한 건에 평균 $0.003쯤 들었습니다.

```powershell
docker compose -f shop/compose.yaml up -d
.venv\Scripts\python.exe shop\preflight.py   # 고장 점검. AI를 부르지 않는다. 약 5분
& "C:\Program Files\PostgreSQL\17\bin\createdb.exe" -h 127.0.0.1 -p 5433 -U responder radix_shop   # 처음 한 번
```

서버와 작업 처리기는 창을 따로 열고, 두 창 모두에서 아래 두 줄을 먼저 넣습니다. 연습 장애와 DB를 나눠 씁니다.

```powershell
$env:TARGETS_FILE = "targets.shop.json"
$env:DATABASE_URL = "postgresql://responder@127.0.0.1:5433/radix_shop"
uv run uvicorn responder.app:app --port 8018   # 첫째 창
uv run python -m responder.worker              # 둘째 창
```

쇼핑몰을 켠 지 15분이 지나야 자료가 찹니다. 서버도 그동안 켜 둡니다. 서버가 2초마다 보내는 점검 요청이 도중에 늘면 평소와 달라 보입니다. 자료와 조사 기록은 `.live/`에 남습니다.

</details>

<details>
<summary>테스트</summary>

`uv run pytest`로 89개를 돌립니다. DB와 연습용 컨테이너가 켜져 있어야 합니다. AI는 가짜를 쓰므로 비용이 들지 않습니다. 연습용 258문제를 대조하는 테스트에는 `Radix/.venv`와 1차 자료가 필요합니다.

코드를 올릴 때마다 [GitHub Actions](.github/workflows/test.yml)가 PostgreSQL과 연습용 컨테이너를 켜고 같은 테스트를 돌립니다. 258문제를 대조하는 1개는 공개하지 않은 실험 자료가 필요해 건너뛰고, 나머지 88개를 확인합니다.

</details>

## 코드

| 경로 | 하는 일 |
|---|---|
| [responder/flow.py](responder/flow.py) | LangGraph 흐름과 승인 규칙 |
| [responder/restart.py](responder/restart.py) | 한 번만 재시작하기, 복구 확인 |
| [responder/store.py](responder/store.py), [worker.py](responder/worker.py) | 장애와 할 일 저장, 하나씩 꺼내 처리 |
| [responder/app.py](responder/app.py), [page.html](responder/page.html) | 알림 접수와 승인 API, 관제 화면 |
| [live/prepare.py](live/prepare.py) | 알림 직전 15분의 기록을 AI가 읽을 자료로 만들고 계산 규칙을 적용 |
| [shop/](shop) | 고장을 낼 수 있는 쇼핑몰, 고장 점검, 실험 스크립트와 결과 |

## 라이선스

코드는 [MIT 라이선스](LICENSE)입니다. `data/`의 파일은 Luan Pham의 [RCAEval 데이터셋](https://doi.org/10.5281/zenodo.14590730)([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/))을 바탕으로 만들었습니다. `metrics.json`은 원본 지표를 줄이고 다시 계산한 것이고, `saved_answers.json`은 그 기록을 조사한 AI의 답과 계산 규칙의 답입니다.

<sub>Radix는 라틴어로 뿌리라는 뜻입니다. 장애의 뿌리 원인을 찾습니다.</sub>
