# Gate A 실행 체크리스트 (내부 파일럿)

`docs/production-hardening.md` §3의 Gate A 요건을 실제로 통과시키기 위한 순서입니다.
아래 스크립트는 모두 이미 저장소에 포함되어 있습니다 — 이 문서는 실행 순서와
각 단계의 통과 기준만 정리합니다. 실제 실행(Slack 워크스페이스 연결, Ollama
모델 호출 등)은 운영 PC에서 담당자가 직접 수행해야 합니다.

## 0. 사전 준비

- `.env`를 `.env.example` 기준으로 채운다 (Slack 토큰, allowlist, `LOG_HASH_SALT` 등).
- Ollama가 실행 중이고 `OLLAMA_EMBED_MODEL`, `OLLAMA_CHAT_MODEL`(또는 OpenAI 설정)이 준비돼 있어야 한다.

## 1. Preflight

```bash
python scripts/preflight.py
```

통과 기준: 환경설정 / Python 의존성 / 문서 경로 / 문서 ACL / Ollama 임베딩·생성 모델 항목이 모두 ✅.
`REQUIRE_REBUILD_PROBES=true`로 전환하기 전이라면 "재구축 probe" 항목은 아직 실패해도 무방하다.

## 2. 최초 전체 인덱싱

```bash
python scripts/ingest.py
```

통과 기준: 활성화 완료 로그 출력, 검증 실패로 중단되지 않음. 실패 시 기존 활성 인덱스는
그대로 유지되므로(원자적 전환) 서비스 영향 없이 원인을 조사할 수 있다.

## 3. 대표 질의 probe 20개 이상 작성 후 강제 전환

1. `config/rebuild-probes.example.json`을 참고해 `config/rebuild_probes.json`에 실제 업무
   질의 20개 이상을 작성한다 (질문, 기대 출처 패턴, 허용 거리).
2. `.env`에 `REQUIRE_REBUILD_PROBES=true`로 전환한다.
3. `python scripts/preflight.py`와 `python scripts/ingest.py`를 다시 실행해 probe 통과율이
   `minimum_pass_ratio` 이상인지 확인한다.

통과 기준: probe 20개 이상, `REQUIRE_REBUILD_PROBES=true` 상태에서 `ingest.py`가 검증
실패 없이 활성화된다.

## 4. 롤백 드릴 1회

```bash
python scripts/rollback_index.py            # 버전 목록 확인
python scripts/rollback_index.py --previous  # 직전 버전으로 롤백
python scripts/ingest.py                      # 다시 최신으로 복구
```

통과 기준: 롤백 후 봇 재시작 없이 다음 질의부터 이전 버전 인덱스가 적용됨을 `상태` 명령으로 확인.

## 5. Slack 실사용 검증

- 테스트 워크스페이스에서 Socket Mode 연결이 정상인지 확인 (`python app.py` 실행 후 로그에 연결 성공 표시).
- `ALLOWED_USER_IDS`/`ALLOWED_CHANNEL_IDS`에 없는 사용자·채널에서 접근 거부 메시지가 오는지 확인.
- 허용된 채널에서 멘션 질문, DM 질문이 각각 정상 응답하는지 확인.
- 답변에 👎 리액션을 눌러 `data/logs/feedback.log`에 기록되는지 확인.

## 6. 인가 매트릭스 확인

- 관리자(`ADMIN_USER_IDS`)가 문서 ACL로 제한된 질문에도 답을 받는지 확인.
- 일반 사용자가 자신에게 허용되지 않은 문서 관련 질문을 했을 때 해당 출처가 답변에 노출되지
  않는지 확인.

## 7. Windows 자동화 확인

- `scripts/nightly_ingest.ps1`을 작업 스케줄러에 등록하고 1회 수동 실행해 `.env` 로딩, 로그
  회전, 인덱싱 성공 여부를 확인한다.
- `scripts/ollama_watchdog.ps1`, `scripts/health.ps1`, `scripts/bot_monitor.ps1`도 동일하게
  1회 수동 실행해 오류 없이 동작하는지 확인한다.

---

위 7단계가 모두 통과하면 Gate A(내부 파일럿) 요건이 충족된 것으로 간주합니다.
Gate B/C 요건은 `docs/production-hardening.md` §3을 참고하세요.
