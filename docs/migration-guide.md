# Migration Guide

기존 `local-rag-slack-bot` 설치를 보완판으로 교체하는 절차입니다. 기존 문서와 Chroma 데이터는 먼저 복사 보관하세요.

## 1. 백업

```text
.env
data/documents/
data/chroma/
data/logs/        # 필요한 경우
data/state/       # 필요한 경우
```

실행 중인 봇과 야간 작업을 잠시 중지한 뒤 백업하는 것이 안전합니다.

## 2. 코드 교체와 의존성 갱신

새 프로젝트 파일로 코드를 교체하되 기존 `.env`, `data/documents`, `data/chroma`는 유지합니다.

```bash
.venv\Scripts\activate
pip install -r requirements.txt
```

## 3. 신규 환경변수 병합

기존 `.env`에 최소한 다음 값을 추가합니다.

```env
ACCESS_CONTROL_MODE=allowlist
ALLOWED_USER_IDS=U0123456789
ALLOWED_CHANNEL_IDS=C0123456789
ADMIN_USER_IDS=U0123456789

LOG_ID_MODE=hash
LOG_HASH_SALT=16자-이상의-고유한-임의값

WORKER_COUNT=2
WORKER_QUEUE_SIZE=20
RETRIEVAL_OVERFETCH=5
MIN_CHUNK_RATIO=0.80
MIN_CHUNKS=10
INDEX_KEEP_VERSIONS=3
REBUILD_PROBE_FILE=./config/rebuild_probes.json
REQUIRE_REBUILD_PROBES=false
ALLOW_EXTERNAL_LLM=false
MASK_EXTERNAL_PII=true
```

OpenAI 모드를 사용하지 않는다면 `ALLOW_EXTERNAL_LLM=false`를 유지합니다.

## 4. 문서 ACL 준비

문서 접근 범위를 세분화하려면 `config/document-acl.example.json`을 복사해 다음 위치에 둡니다.

```text
data/documents/.rag-acl.json
```

ACL 파일이 없으면 문서 청크의 기본 ACL은 `*`이며, Slack 진입 allowlist만 적용됩니다. 민감 문서가 섞여 있다면 ACL 검토 없이 운영 범위를 확대하지 마세요.

## 5. 사전 점검

```bash
python scripts/preflight.py
python -m unittest discover -s tests -v
```

`preflight.py`가 실패하면 봇을 시작하기 전에 설정·모델·의존성을 수정합니다.

## 6. 첫 버전형 인덱스 생성

활성 포인터가 없을 때 봇은 기존 `COLLECTION_NAME` 고정 컬렉션을 구버전 호환 모드로 읽습니다. 다음 명령은 기존 컬렉션을 삭제하지 않고 새 버전 컬렉션을 만듭니다.

```bash
python scripts/ingest.py
```

성공하면 `data/chroma/active_index.json`이 생성되고, 다음 질의부터 새 버전이 사용됩니다.

## 7. 검증과 복구 훈련

```bash
python scripts/rollback_index.py
python scripts/rollback_index.py --previous
```

보완판 이전 고정 컬렉션으로 직접 되돌리려면:

```bash
python scripts/rollback_index.py --to docs_qa
```

여기서 `docs_qa`는 실제 `COLLECTION_NAME` 값으로 바꿉니다. 새 버전을 다시 활성화하려면 `--to <버전 컬렉션명>`을 사용합니다.

## 8. 대표 질의 게이트 활성화

실제 업무 질문과 예상 출처를 `config/rebuild_probes.json`에 충분히 등록한 뒤 다음 설정을 켭니다.

```env
REQUIRE_REBUILD_PROBES=true
```

운영 전에는 최소 20개 정도의 대표 질의로 검색 회귀를 확인하는 것이 권장됩니다.

## 9. Windows 자동화 교체

작업 스케줄러가 기존 PowerShell 파일을 가리키는 경우 경로는 그대로 두고 스크립트만 교체할 수 있습니다. 실행 계정이 프로젝트 폴더와 `.env`, `data/chroma`, `data/logs`에 접근 가능한지 확인합니다.

PowerShell을 직접 실행해 한 차례 검증한 뒤 작업 스케줄러를 다시 활성화하세요.

## 10. 구버전 컬렉션 정리

마이그레이션 검증과 롤백 훈련이 끝날 때까지 기존 고정 컬렉션을 보존하세요. 자동 보존 정책은 `__v...` 버전 컬렉션만 정리하며, 구버전 고정 컬렉션은 자동 삭제하지 않습니다. 최종 삭제는 별도 백업 후 운영자가 Chroma 관리 절차로 수행해야 합니다.
