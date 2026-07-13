# Verification Record

## Completed in this build

- Python 전체 파일 `compileall` 문법 검사 통과
- `unittest` 17개 통과
  - 안전하지 않은 로그 해시 salt 설정 차단
  - Slack 진입 allowlist와 관리자 권한
  - 문서 사용자·채널 ACL
  - PII 마스킹
  - 결정적 청크 ID와 ACL 메타데이터 보존
  - 원자적 활성 인덱스 manifest
  - Markdown/DOCX/XLSX/PPTX 로더 스모크 테스트
  - 유효/무효 `[S#]` 출처 후처리
  - OpenAI 전송 전 PII 마스킹과 소스 경로 미전송
  - ACL 검색 결과 제거와 관리자 우회
  - 버전 포인터가 사라진 컬렉션을 빈 컬렉션으로 자동 생성하지 않는 보호
  - 기존 고정 컬렉션 마이그레이션 호환
- 예시 JSON 파일 파싱 검증
- 실제 토큰 형태의 비밀값 정적 검색: 예시 placeholder 외 발견 없음

## Not executed in this environment

다음 항목은 현재 검증 환경에 관련 패키지·서비스·토큰 또는 PowerShell 실행기가 없어 수행하지 못했습니다.

- 실제 Slack Socket Mode 이벤트 송수신
- 실제 Ollama 임베딩·생성 호출
- 실제 ChromaDB 전체 빌드·핫스위치·롤백
- OpenAI API 실제 호출
- Windows PowerShell 및 작업 스케줄러 실행

운영 PC에서는 `python scripts/preflight.py`, 최초 전체 인덱싱, Slack 테스트 워크스페이스 이벤트, 롤백 훈련을 차례로 수행해야 합니다.
