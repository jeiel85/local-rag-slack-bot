# Changelog

## Unreleased

- Added persistent (SQLite) Slack event idempotency, replacing the in-memory dedup cache.
- Added per-user rate limiting (token bucket) and per-user concurrency cap.
- Added opt-in hybrid retrieval: BM25 reciprocal-rank-fusion reranking within the dense overfetch window.
- Added opt-in security-domain collection isolation with independent per-domain rebuild/validate/rollback.
- Added `scripts/calibrate_thresholds.py` for precision/recall/F1-based `DISTANCE_MAX` calibration.
- Pinned `requirements.txt` to exact installed versions.
- Added GitHub Actions CI running the unit test suite.
- Added `__version__` and exposed it in `상태`/preflight output.
- Added `docs/gate-a-checklist.md` execution runbook.

## 2.0.0-hardening

- Added secure-by-default Slack allowlist configuration.
- Added path-based document ACL metadata and retrieval filtering.
- Replaced destructive collection reset/rename with versioned indexes and atomic activation manifest.
- Added index validation probes, count regression checks, retention, and rollback.
- Added bounded worker pool and queue saturation handling.
- Added deterministic chunk IDs, sentence-aware splitting, and overlap.
- Added validated multi-source citation mapping.
- Added prompt-injection resistance instructions for retrieved documents.
- Added shared PII masking, pseudonymous IDs, and rotating logs.
- Added explicit external-LLM opt-in, outbound PII masking, and source-path minimization.
- Added Slack incremental export, checkpoints, atomic writes, and resolved-thread filtering.
- Updated PowerShell automation to load `.env`, use configured model names, rotate logs, and avoid broad process termination.
- Added preflight checks, migration-compatible rollback, and core unit tests.
- Corrected documentation for OpenAI hybrid mode and Slack events/scopes.
