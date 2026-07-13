# Architecture

## 1. Runtime overview

```text
Slack Socket Mode
        │
        ▼
Access gate
(user/channel allowlist)
        │
        ▼
Bounded worker pool
        │
        ▼
Question embedding ───────────────┐
        │                         │
        ▼                         │
Active Chroma collection          │
        │                         │
        ▼                         │
Post-retrieval document ACL       │
        │                         │
        ▼                         │
Top-k context with [S1..Sn]       │
        │                         │
        ▼                         │
Ollama or OpenAI generation       │
        │                         │
        ▼                         │
Validated source mapping          │
        │                         │
        ▼                         │
Slack thread response             │
                                  │
Documents / Slack export          │
        │                         │
        ▼                         │
Normalize → chunk → embed ────────┘
```

## 2. Security boundaries

### 2.1 Slack access gate

`src/security/access.py`가 이벤트 진입점에서 사용자와 채널을 확인합니다.

- `ACCESS_CONTROL_MODE=allowlist`: 사용자와 채널을 명시적으로 허용
- DM: 사용자 allowlist만 적용
- 채널 멘션: 사용자와 채널 allowlist를 모두 적용
- `ADMIN_USER_IDS`: Slack 진입 제한과 문서 ACL을 우회

권한 확인은 스레드 과거 메시지를 읽기 전에 실행됩니다.

### 2.2 Document ACL

`DOCUMENTS_PATH/.rag-acl.json`의 glob 규칙을 각 청크 메타데이터에 복제합니다.

```text
acl_users="U1,U2"
acl_channels="C1"
sensitivity="restricted"
```

검색은 ACL 필터 전에 `TOP_K × RETRIEVAL_OVERFETCH`만큼 가져오고, 허용된 결과만 top-k까지 남깁니다. 제한 문서는 LLM 프롬프트에 들어가지 않습니다.

이 방식은 단일 로컬 컬렉션에서 운영하기 위한 1단계 보안 모델입니다. 제한 문서 비율이 매우 높으면 허용 문서가 overfetch 범위 밖에 있어 검색 누락이 발생할 수 있습니다. 높은 보안 등급 또는 대규모 환경에서는 보안 도메인별 컬렉션 분리가 권장됩니다.

### 2.3 External LLM safeguard

`LLM_BACKEND=openai`만으로는 실행되지 않습니다. `ALLOW_EXTERNAL_LLM=true`를 추가로 설정해야 하며, 이는 문서 청크와 질문의 외부 전송을 명시적으로 승인하는 스위치입니다.

임베딩은 항상 로컬 Ollama를 사용합니다. `MASK_EXTERNAL_PII=true`이면 외부 생성 요청 직전에 질문과 검색 본문을 다시 마스킹하며, 로컬에서 관리하는 실제 파일 경로와 Slack URL은 프롬프트에 포함하지 않습니다. 이 보호는 휴리스틱이므로 조직 정책상 민감 문서는 외부 생성 모드 자체를 금지하는 것이 더 안전합니다.

## 3. Versioned index lifecycle

### 3.1 Build

새 전체 인덱스는 고유한 컬렉션에 작성됩니다.

```text
docs_qa__vYYYYMMDDTHHMMSSZ_<random>
```

청크 ID는 `source + section + text`의 SHA-256으로 결정됩니다. 동일한 입력은 동일한 ID를 가지며 `upsert`가 가능합니다.

### 3.2 Validation

활성화 전 다음을 확인합니다.

1. `MIN_CHUNKS` 이상인가
2. 기존 활성 인덱스의 `MIN_CHUNK_RATIO` 이상인가
3. 각 대표 질의의 top 결과 거리가 허용값 이내인가
4. 대표 질의 결과에 예상 source glob이 포함되는가
5. 전체 probe 통과 비율이 `minimum_pass_ratio` 이상인가

`REQUIRE_REBUILD_PROBES=true`인 경우 probe가 비어 있거나 읽기 실패해도 활성화가 차단됩니다.

### 3.3 Atomic activation

Chroma 컬렉션을 rename하거나 기존 컬렉션을 먼저 삭제하지 않습니다.

```text
data/chroma/active_index.json.tmp
        │ 파일 닫기
        ▼
os.replace(..., active_index.json)
```

작은 JSON 포인터 파일이 같은 파일시스템 안에서 교체됩니다. 구현은 임시 파일을 `flush`·`fsync`한 뒤 `os.replace`하고, 지원되는 환경에서는 상위 디렉터리도 추가 동기화합니다. 파일시스템·스토리지 하드웨어별 전원 손실 보장 범위는 다를 수 있습니다. `VectorStore`는 질의 직전에 포인터 수정 시각을 확인하고 컬렉션 핸들을 갱신합니다. 포인터가 가리키는 버전 컬렉션이 사라진 경우 빈 컬렉션을 자동 생성하지 않고 시작 오류로 노출합니다.

### 3.4 Retention and rollback

활성 컬렉션과 최신 `INDEX_KEEP_VERSIONS`개를 보존합니다. `scripts/rollback_index.py`는 기존 버전을 다시 활성 포인터로 지정합니다.

## 4. Retrieval and citations

1. 질문 임베딩
2. ACL 필터를 고려한 overfetch
3. top-1 거리 게이트
4. 컨텍스트에는 실제 경로 없이 `[S1]` 라벨만 부여
5. 문서 안의 명령은 무시하도록 system prompt에서 명시
6. LLM 답변의 `[S#]` 번호를 실제 hit 범위와 대조
7. 유효한 인용 출처만 출력

LLM이 인용 번호를 누락한 경우 검색된 문서를 `검토한 출처`로 표시합니다. 이는 특정 문장이 해당 문서에 의해 직접 입증됐다고 과장하지 않기 위한 구분입니다.

## 5. Concurrency and failure handling

`ThreadPoolExecutor`와 `BoundedSemaphore`로 실행 중 작업과 대기 작업의 총량을 제한합니다.

```text
capacity = WORKER_COUNT + WORKER_QUEUE_SIZE
```

대기열이 차면 새 요청은 즉시 재시도 안내를 받습니다. 내부 예외 메시지는 Slack에 직접 노출하지 않고 오류 ID만 표시하며, 상세 스택은 회전 오류 로그에 기록합니다.

## 6. Logging and privacy

- `qa.log`, `feedback.log`, `errors.log`: 크기 기반 회전
- Slack 사용자/채널/메시지 ID: 기본 SHA-256 기반 짧은 가명값
- 질문·답변: 카드번호, 주민등록번호, 전화번호, 이메일, 계좌 문맥 숫자열 마스킹
- 품질 리포트: 현재 로그와 회전 백업을 함께 읽음

`LOG_ID_MODE=plain`은 디버깅 목적 외에는 권장하지 않습니다.

## 7. Slack export lifecycle

- 전체 추출: 지정 날짜 이후의 부모 메시지와 스레드 답변
- 증분 추출: 체크포인트에서 `SLACK_EXPORT_OVERLAP_DAYS`만큼 되돌아가 재조회
- 기존 Markdown: thread timestamp를 키로 병합
- 파일 쓰기: 임시 파일 작성 후 `os.replace`
- 선택적 품질 필터: 지정 해결 리액션이 있는 스레드만 채택

Slack API의 부모 메시지 기준 조회 특성 때문에 매우 오래된 스레드에 새 답글이 달리는 경우 증분만으로 완전 탐지할 수 없습니다. 정기 전체 추출이 필요합니다.

## 8. Main modules

```text
app.py
config.py
src/security/
  access.py
  pii.py
src/ingest/
  acl.py
  document_loader.py
  slack_exporter.py
src/rag/
  build.py
  chunker.py
  index_manager.py
  vectorstore.py
  pipeline.py
src/slack/
  handlers.py
scripts/
  preflight.py
  ingest.py
  nightly_rebuild.py
  rollback_index.py
  export_slack.py
  common.ps1
```

## 9. Deployment boundary

현재 구조는 **한 대의 신뢰된 로컬 PC 또는 단일 사내 서버**를 목표로 합니다.

다중 인스턴스, 고가용성, 중앙 권한 시스템, 감사 로그 불변 저장소가 필요한 경우 Chroma 로컬 파일과 메모리 기반 이벤트 중복 제거를 별도 서비스 계층으로 교체해야 합니다. 구체적인 전환 설계는 `production-hardening.md`에 정리되어 있습니다.
