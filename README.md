# Solar Bear — 메탄 경보 트리아지 서비스

2026-11-26 · solarbear-mars의 연결 서버(bridge)와 디자인 언어(어두운 배경, Pretendard Light, DSEG14 숫자, 유리 패널)를 메탄 워크플로우용으로 옮긴 것

## 1. 한눈에 보기

```
[사이트 index.html]  ──CASE──▶  [연결 서버 bridge.py]  ──Studio API v2──▶  [워크플로우 "[환경] 메탄 경보 증빙 대조 자동화"]
  수신함 / 브리핑 / 보드           업로드·실행·조회·저장·알림              Parse → … → 계산·최종 판정 → 액션 카드 → 판정 형식 검증
        ▲  1.5초마다 진행 상황 조회      │
        └──────────────────────────────┘── 결과 저장(results/) + Slack/Teams 웹훅 알림
```

- 판정은 전부 Studio 워크플로우가 한다. 서버는 **올리고, 기다리고, 저장하고, 보여 주고, 알리는 일**만 한다.
- 파이썬 표준 라이브러리만 쓴다(설치할 패키지 없음).
- API 키가 없으면 **mock 모드**로 돈다. 업로드한 파일 이름에 `CASE-012`나 `set12`처럼 번호가 있으면, 저장해 둔 설정 #9 실행 결과(`bridge/mock_cases.json`)를 단계별로 재생한다.

## 2. 실행

```
cd bridge
copy .env.example .env      (키를 넣으면 live, 비우면 mock)
python bridge.py            → http://127.0.0.1:8770
```

`index.html`을 서버 없이(GitHub Pages나 아무 정적 서버) 열면 **데모 모드**가 된다. `bridge/mock_cases.json`을 읽고, "검토하기"를 누르면 8단계 진행을 화면에서 재현한 뒤 저장된 설정 #9 결과를 보여 준다. 전달·승인 기록은 그 브라우저(localStorage)에만 남는다.

## 3. 파일

| 파일 | 내용 |
| --- | --- |
| `index.html` | 화면 하나(HTML/CSS/JS 한 파일). 외부 의존은 Pretendard 글꼴(jsDelivr)과 three.js r128(cdnjs) |
| `docs/CASE-0NN/pNN.jpg`, `docs/index.json` | 증빙 카드와 원본 보기에 쓰는 페이지 이미지(164쪽, 약 9MB) |
| `cases/` | 24개 케이스 PDF. live 모드의 "검토하기"가 이 파일을 Studio로 보낸다 |
| `tools/render_pages.py` | `python tools/render_pages.py <setNN PDF 폴더>` → `cases/`와 `docs/`를 만든다(PyMuPDF 필요) |
| `bridge/bridge.py` | 연결 서버 |
| `bridge/mock_cases.json` | CASE-001~024(제출 데이터셋 set01~24)의 설정 #9 실제 실행 결과(추출값, 페이지, 증빙 대조, 판정, 액션 카드, 검증). 24건 모두 정답 클래스와 같음 |
| `tools/build_mock.py` | Studio에서 받은 실행 결과 덤프를 `mock_cases.json`으로 바꾸는 스크립트 |
| `bridge/.env.example` | 환경변수 견본. `.env`는 절대 커밋하지 않는다(키가 사람 단위라 그 사람의 워크플로우 전부에 접근 가능) |

## 4. 서버 API

| 메서드·경로 | 하는 일 |
| --- | --- |
| `GET /api/health` | `{ok, mode: live/mock, config_label, webhook}` |
| `POST /api/run` | 본문 = PDF 바이트, 헤더 `X-Filename`. `{run}` 반환 후 백그라운드에서 업로드→실행 |
| `GET /api/runs/{run}` | `{state: queued/uploading/studio/saving/done/error, stages[8], case, notice, error}` |
| `GET /api/cases` | 이 서버에서 실행했거나 승인한 케이스 목록 |
| `GET /api/archive` | 저장된 설정 #9 결과 24건 (데모용) |
| `POST /api/review/{CASE-NNN}` | 수신함의 "검토하기". `cases/`의 해당 PDF로 `/api/run`과 같은 실행을 시작하고 `{run}` 반환 |
| `POST /api/cases/{id}/dispatch` | "현장 관리자에게 전달". 웹훅(등급별 채널 우선)으로 브리핑을 보내고 `notifications.jsonl`에 기록 |
| `GET /docs/CASE-NNN/pNN.jpg` | 페이지 이미지 (`cases/` PDF는 외부에 내보내지 않음) |
| `POST /api/cases/{id}/signoff` | `{decision: approve/return, by, note}` → 케이스에 기록 |

Studio 쪽 호출(이전 MARS 서버와 동일):
1. `POST /v2/files` (multipart, `purpose=user_data`) → 파일 ID, 변환 끝날 때까지 상태 조회
2. `POST /v2/responses` `{model: 워크플로우 ID, config_id, input: [input_file], background: true, include: ["all"]}` → Job ID
3. `GET /v2/responses/{Job ID}?include=all`을 3초마다 → 완료되면 노드별 출력에서 결과를 골라냄

## 5. 케이스 데이터 모양 (화면이 읽는 형태)

```json
{
  "id": "CASE-002", "file": "CASE-002.pdf", "alert_id": "SYN-SAT-…", "job": "job_…", "config": "#9",
  "ex":       { "alert_card": {…}, "permit_to_work": {"permits": […]}, "work_order": {…}, "blowdown_record": {…},
                "shift_log": {"entries": […]}, "equipment_register": {…}, "open_case_list": {"cases": […]} },
  "evidence": { "증빙 대조" 노드 출력 (time_utc, candidates, matched_permit, log_hits, open_cases …) },
  "final":    { "계산·최종 판정" 출력: trace_* 9개 + 채점 키 10개 },
  "card":     { "액션 카드" 출력: 10개 키 + owner, next_action, findings[], documents_to_supplement[] },
  "validate": { "verdict": "green|yellow|red", "checks": [{name, severity, passed}] },
  "signoff":  null | { "decision", "by", "note", "at" }
}
```

노드 출력은 **키 모양으로 구분**한다(`bridge.py`의 `classify`). 노드 이름이나 키를 바꾸면 이 함수와 `STAGES`만 고치면 된다.
- `final_class` + `trace_class` → 판정 / `owner` + `next_action` → 액션 카드 / `candidates` + `open_cases` → 증빙 대조 / `verdict` + `checks` → 검증 / 나머지는 추출 스키마 7종의 최상위 키로 구분

## 6. 화면 흐름

화면 전체는 설비 부지의 디지털 트윈(three.js r128로 그린 흰색 3D 모형, 색 없음)이다. 경보 목록은 왼쪽 패널, 경보 상세는 오른쪽 패널에 뜬다.

1. **설비 모형**: 파이프랙을 따라 유닛 210(입구 분리), 230(탈수), 250(압축), 290(방출과 벤트)이 놓여 있고, 탱크 부지와 제어동, 카메라(CAM-210-03, CAM-230-01, CAM-250-02)가 있다. 10 m 측량 격자 위에 그렸다. 미검토 경보가 있는 유닛 바닥에 물결 표시가 퍼지고(MARS 지도처럼), 유닛 이름표에 미검토 수가 붙는다. 이름표를 누르면 그 유닛의 경보만 목록에 남는다. 드래그로 회전, 오른쪽 드래그(또는 Shift 드래그)로 이동, 휠로 확대한다.
   - **시점과 레이어(위)**: 조감, 평면, 정면 시점. 배관, 카메라 시야, 장비 태그, 수목 레이어를 켜고 끈다.
   - **장비 속성**: 장비에 포인터를 올리면 선택 상자가 생기고 속성 카드가 뜬다. 값은 모두 케이스 문서에서 모은 것이다. 유닛, 공정 연결, 유량계와 교정 기한은 설비 대장에서, 구역 경보 수는 그 장비를 보는 카메라의 경보에서, 작업 허가 수는 허가서의 장비 태그에서 센다. 누르면 그 유닛의 경보만 남는다.
   - **타임라인(아래)**: 24건의 경보 시각을 한 축에 놓는다. 막대 높이는 배출량(로그), 진한 막대는 미검토다. 막대를 누르면 그 경보가 열린다. 재생을 누르면 12초 동안 기간 전체를 되감아 경보가 들어온 순서대로 해당 유닛에 물결이 뜬다. 방위 표시와 포인터 지점의 좌표(동, 북, 높이, m)도 여기 있다.
2. **수신함(왼쪽)**: 감시 시스템이 보낸 경보 24통. 검색, 필터 칩(전체, 미검토, CLASS별, 별표, 전달함), 판정 보드 탭.
3. **경보 열기(오른쪽)**: 카메라가 해당 유닛으로 이동하고 나머지 유닛은 유리처럼 비친다(x-ray). 원인 장비(예: 210-V-201)에서 회색 가스 기둥이 오르고, 감지한 카메라의 시야가 켜지며, 같은 카메라 구역의 장비 태그가 함께 보인다. 위성 경보는 유닛 단위로 귀속되므로 그 유닛의 장비에 태그를 붙인다. 상세 패널에는 경보 카드가 있다.
4. **현장 증빙 불러오기**: 분류 노드가 나눈 문서 단위가 실제 페이지 이미지 카드로 펼쳐진다. 누르면 원본 보기(← → 키, Esc).
5. **검토하기**: Studio 워크플로우(설정 #9)의 8개 노드가 끝나는 대로 표시된다. mock 모드는 저장 결과를 단계별로 재생, 데모 모드는 화면에서 재현.
6. **판정과 조치**: CLASS, 한국어 조치 문장, 담당, 매칭 허가서, 워크플로우 원문, 확인이 필요한 항목(근거 원본 페이지로 이동), 보완할 문서, C1–C8 검사, 시간 축, 현장 관리자에게 전달, 브리핑 복사, 승인과 반려.
7. **판정 보드(왼쪽 탭)**: 검토한 경보를 CLASS 3 출동, 4 병합, 2 보완, 1 종결로 모아 본다.

CLASS 3은 결과가 나오면 서버가 자동으로 알림을 보낸다(나머지는 사람이 "전달"을 눌러야 보냄). 왼쪽 아래 "데모 처음부터"는 이 브라우저의 검토 기록만 지운다. 설비 배치와 이름은 합성 데이터의 장비 대장(equipment_register)에서 가져온 것이고 실제 설비가 아니다.

디자인 규칙: 흑백만 쓴다(CLASS 3은 검은 칠로 구분). hallmark의 Floor 규칙을 따르고, `sloplint --scope app` 정적 검사를 통과한다(렌더 검사는 puppeteer가 없어 미실행). 결정 기록은 CSS 첫 줄 주석에 있다.

## 7. 배포 방향

- **사이트**: GitHub Pages. 서버 주소는 `index.html`의 `<meta name="bridge" content="https://…">` 또는 `?api=https://…`
- **서버**: Render / Railway 같은 곳에 `python bridge.py`. 환경변수 `HOST=0.0.0.0`, `PORT`, `ALLOW_ORIGIN=https://<계정>.github.io`, `SITE_URL`, 키
- **저장**: 지금은 `results/` 폴더(JSON 파일)와 메모리. 무료 서버는 재시작하면 디스크가 지워지므로, 실제로 쓰려면 SQLite 영구 디스크나 간단한 DB로 바꾼다(`save_case` / `load_cases` / `sign_off` 세 함수만 바꾸면 됨)
- **알림**: `NOTIFY_WEBHOOK_URL`(Slack incoming webhook). 등급별로 다른 채널에 보내려면 `NOTIFY_WEBHOOK_CLASS3` 등. 알림은 워크플로우가 아니라 서버에서 보낸다(검증한 설정을 건드리지 않기 위해)

## 8. 알려진 제약과 다음 단계

1. **새 파일 제약**: 워크플로우는 Studio 파일 목록에 있는 파일만 읽는다. API로 처음 보는 PDF를 올리면 `No access to file`이 난다. 데모는 Studio에 이미 올라간 CASE PDF로 진행한다(서버가 내용으로 원본을 찾아 실행).
2. **트리거 연동(2단계)**: 사이트 업로드 → 서버가 구글 드라이브 `methane-inbox` 폴더에 저장 → Studio 드라이브 트리거가 실행 → 서버가 결과를 가져옴. 마지막 단계에 **"워크플로우의 Job 목록" API가 필요**하다(아직 확인 못 함). 트리거는 베타이고, 반영까지 최대 15분.
3. **Gmail 트리거 주의**: v1은 필터가 없어 받은편지함의 모든 메일(기존 20개 이상 포함)을 실행한다. 쓰려면 전용 계정으로.
4. **설정 버전**: 기본값은 #9(`cfg_EyePdyde4eocDytpUsd3un`, 2026-11-26 기준 기본 설정). 최종 동결 설정이 정해지면 `.env`의 세 줄만 바꾼다.
5. **로그인 없음**: 데모용이라 누구나 승인 버튼을 누를 수 있다. 실제 서비스라면 로그인을 붙인다.
