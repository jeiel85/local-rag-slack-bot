# Local RAG Slack Bot

사내 문서와 선택한 Slack 과거 스레드를 로컬에서 검색해 답변하는 RAG 기반 Slack 봇입니다. 기본 모드는 **Ollama 생성 + Ollama 임베딩 + ChromaDB**이며, 외부 전송 없이 단일 Windows PC에서도 운영할 수 있습니다.

이번 보완판은 기존 PoC 구조에 다음 운영 안전장치를 추가했습니다.

- Slack 사용자·채널 allowlist와 관리자 우회 권한
- 문서 경로별 사용자·채널 ACL sidecar
- 제한된 worker pool과 대기열 포화 보호
- 버전형 Chroma 인덱스, 원자적 활성 포인터, 무중단 전환, 롤백
- 기존 인덱스 대비 청크 수 회귀 검증과 대표 질의 probe 검증
- 문장 경계·오버랩 청킹과 결정적 chunk ID
- `[S1]` 기반 다중 출처 매핑
- 프롬프트 인젝션 방어 지시문
- 회전 로그, Slack ID 해시, 공통 PII 마스킹
- Slack 증분 추출·체크포인트·선택적 해결 스레드 필터
- Windows `.env` 로딩, 모델명 동적 적용, 광범위 프로세스 종료 제거

상세 설계와 남은 한계는 [`docs/architecture.md`](docs/architecture.md), [`docs/production-hardening.md`](docs/production-hardening.md), 기존 설치 업그레이드는 [`docs/migration-guide.md`](docs/migration-guide.md)를 참고하세요.

---

## 1. 사전 준비

- Python 3.10 이상
- Ollama
- Slack 앱

```bash
ollama pull qwen2.5:7b
ollama pull bge-m3
```

## 2. 설치

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt

# Windows
copy .env.example .env

# macOS/Linux
cp .env.example .env
```

`.env`에서 최소한 다음 값을 설정합니다.

```env
BOT_NAME=RAG Helper
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...

ACCESS_CONTROL_MODE=allowlist
ALLOWED_USER_IDS=U0123456789
ALLOWED_CHANNEL_IDS=C0123456789
ADMIN_USER_IDS=U0123456789
LOG_HASH_SALT=충분히-긴-임의의-비밀문자열-여기를-실제-값으로-교체
```

`.env.example`의 `LOG_HASH_SALT` 기본값(`replace-with-random-secret`)은 안전하지 않은 placeholder로 등록되어 있어 **반드시 16자 이상의 고유한 값으로 교체**해야 합니다. 교체하지 않으면 `LOG_ID_MODE=hash`(기본값) 상태에서 `preflight.py`와 `app.py`가 설정 오류로 즉시 종료됩니다.

`ACCESS_CONTROL_MODE=allowlist`가 기본입니다. 허용 목록이 비어 있으면 봇이 시작 단계에서 설정 오류로 종료됩니다. 모든 사용자를 허용해야 하는 명확한 사유가 있을 때만 `allow_all`을 사용하세요.

## 3. Slack 앱 설정

Socket Mode를 활성화하고 App-Level Token에 `connections:write`를 부여합니다.

코드가 사용하는 Bot Token Scope:

- `app_mentions:read`
- `chat:write`
- `im:history`, `im:read`
- `reactions:read`
- 공개 채널 추출: `channels:history`, `channels:read`
- 비공개 채널 추출: `groups:history`

구독 이벤트:

- `app_mention`
- `message.im`
- `reaction_added`
- `app_home_opened`

질문을 받을 채널과 과거 대화를 추출할 채널에 봇을 초대합니다.

## 4. 운영 전 점검

```bash
python scripts/preflight.py
```

점검 항목:

- 필수 환경변수와 접근제어 설정
- Python 의존성
- 문서 폴더와 ACL JSON
- 재구축 probe 구성
- Ollama 연결 및 모델 존재 여부

## 5. 문서와 ACL 준비

지원 형식:

- Markdown, TXT
- DOCX
- XLSX
- PPTX

기본 위치는 `data/documents/`입니다. 하위 폴더 구조가 출처에 그대로 보존되므로 동일한 파일명이 있어도 구분됩니다.

저장소를 처음 받으면 `data/documents/`는 비어 있습니다(`.gitkeep`만 존재). 지원 형식 문서를 최소 몇 개는 넣어야 하며, 그렇지 않으면 6장의 `python scripts/ingest.py`가 청크 수 최소값(`MIN_CHUNKS`, 기본 10)을 채우지 못해 `인덱싱할 청크가 없습니다.`를 출력하고 종료 코드 1로 실패합니다.

문서별 접근제어가 필요하면 `config/document-acl.example.json`을 참고하여 다음 파일을 만듭니다.

```text
data/documents/.rag-acl.json
```

예시:

```json
{
  "defaults": {
    "users": ["*"],
    "channels": ["*"],
    "sensitivity": "internal"
  },
  "rules": [
    {
      "pattern": "finance/**",
      "users": ["U_FINANCE_1"],
      "channels": ["C_FINANCE"],
      "sensitivity": "restricted"
    }
  ]
}
```

사용자 ACL과 채널 ACL을 **모두** 만족해야 검색 결과가 LLM 컨텍스트에 포함됩니다. 관리자는 문서 ACL을 우회합니다.

## 6. 안전한 인덱싱

```bash
python scripts/ingest.py
```

전체 재구축은 다음 순서로 동작합니다.

```text
새 버전 컬렉션 생성
→ 전체 임베딩
→ 최소 청크 수 및 기존 대비 비율 검증
→ 대표 질의 probe 검증
→ active_index.json 원자 교체
→ 오래된 버전 정리
```

기존 정상 컬렉션을 먼저 삭제하지 않습니다. 실패한 새 버전은 활성화되지 않습니다.

추가/갱신만 수행하려면:

```bash
python scripts/ingest.py --append
```

`--append`는 삭제된 원본 문서의 기존 청크를 제거하지 않으므로 일반 운영에서는 전체 버전 빌드를 권장합니다.

검증 실패를 강제로 무시하는 옵션도 있지만 장애 복구 외에는 사용하지 않는 것이 좋습니다.

```bash
python scripts/ingest.py --force-activate
```

## 7. 대표 질의 probe

`config/rebuild-probes.example.json`을 참고해 `config/rebuild_probes.json`을 작성합니다.

```json
{
  "probes": [
    {
      "question": "신규 단말 설치 순서를 알려주세요.",
      "required_source_patterns": ["installation/**"],
      "max_distance": 0.44
    }
  ],
  "minimum_pass_ratio": 1.0
}
```

probe 구성이 완료되면:

```env
REQUIRE_REBUILD_PROBES=true
```

이후 대표 질의의 거리 또는 예상 출처 조건이 실패하면 야간 인덱스 활성화가 차단됩니다.

## 8. Slack 과거 스레드 추출

전체 추출:

```bash
python scripts/export_slack.py C0123456789 2025-01-01
```

증분 병합:

```bash
python scripts/export_slack.py C0123456789 --incremental
```

해결 리액션이 있는 스레드만 채택:

```bash
python scripts/export_slack.py C0123456789 --resolved-only
```

환경변수로 기본 정책을 고정할 수도 있습니다.

```env
SLACK_EXPORT_RESOLVED_ONLY=true
SLACK_RESOLVED_REACTIONS=white_check_mark,heavy_check_mark
SLACK_EXPORT_OVERLAP_DAYS=30
```

증분 추출은 체크포인트보다 일정 기간 앞에서 다시 읽습니다. 매우 오래된 스레드에 늦게 답글이 추가되는 경우를 완전히 보장하지는 않으므로, 월 1회 정도 전체 추출을 병행하는 것이 안전합니다.

## 9. 봇 실행

```bash
python app.py
```

Slack에서:

```text
@봇이름 결제 승인 오류의 원인과 조치 방법을 알려줘
```

또는 봇 DM으로 질문합니다. 스레드 안에서 멘션하면 앞선 사람 대화를 최대 2,000자까지 검색 질문에 결합합니다.

## 10. 출처 처리

검색 컨텍스트에는 `[S1]`, `[S2]` 식별자가 붙습니다. LLM은 근거 문장에 해당 식별자를 표시하도록 지시받고, 시스템은 실제 검색 결과와 대응되는 출처만 후처리해 출력합니다.

LLM이 식별자를 누락하면 특정 문서가 직접 근거라고 단정하지 않고 `검토한 출처`라는 이름으로 검색에 사용한 고유 출처들을 표시합니다.

## 11. OpenAI 생성 모드

현재 OpenAI 모드는 **생성만 OpenAI**, 임베딩은 계속 로컬 Ollama를 사용하는 하이브리드 모드입니다.

```env
LLM_BACKEND=openai
ALLOW_EXTERNAL_LLM=true
OPENAI_API_KEY=...
OPENAI_CHAT_MODEL=gpt-4o-mini
```

질문과 검색된 문서 청크가 외부 API로 전송되므로 조직의 보안 승인이 필요합니다. `MASK_EXTERNAL_PII=true`이면 전송 직전에 전화번호·이메일·일부 식별자를 다시 마스킹하고, 실제 파일 경로와 Slack URL은 모델 프롬프트에서 제외합니다. 휴리스틱 마스킹은 이름·주소·사내 고유 식별자의 완전한 제거를 보장하지 않습니다. 임베딩 모델은 바뀌지 않으므로 이 모드 전환만으로는 재인덱싱할 필요가 없습니다.

## 12. 인덱스 확인과 롤백

현재 보존된 버전 확인:

```bash
python scripts/rollback_index.py
```

바로 이전 버전으로 롤백:

```bash
python scripts/rollback_index.py --previous
```

특정 버전으로 롤백:

```bash
python scripts/rollback_index.py --to docs_qa__v20260713T010203Z_abcdef12
```

보완판 도입 전의 기존 고정 컬렉션이 남아 있다면 다음처럼 마이그레이션 롤백도 가능합니다.

```bash
python scripts/rollback_index.py --to docs_qa
```

활성 포인터만 교체하므로 봇 재시작은 필요하지 않습니다.

## 13. Windows 자동화

- `scripts/run_bot.ps1`: 중복 런처 방지와 봇 자동 재시작
- `scripts/ollama_watchdog.ps1`: `.env`의 실제 임베딩 모델을 확인
- `scripts/nightly_ingest.ps1`: `.env` 로드, Slack 증분 추출, 버전형 재구축
- `scripts/qa_report.ps1`: 일일 품질 리포트
- `scripts/bot_monitor.ps1`: 상태 모니터

PowerShell 스크립트는 `scripts/common.ps1`을 통해 `.env`를 현재 프로세스 환경에 로드하고 로그를 회전합니다. 야간 재구축 후 `app.py` 프로세스를 광범위하게 종료하지 않습니다.

## 14. 테스트

외부 서비스가 필요 없는 핵심 로직 테스트:

```bash
python -m unittest discover -s tests -v
```

실제 Slack–Ollama–Chroma 통합 테스트는 유효한 토큰, 설치된 의존성, 실행 중인 Ollama가 필요합니다.

## 15. 라이선스

MIT — [`LICENSE`](LICENSE)
