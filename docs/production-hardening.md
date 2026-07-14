# Production Hardening Status

## 1. Implemented in this package

| Area | Implementation | Key files |
|---|---|---|
| Slack access control | User/channel allowlist, admin bypass, deny before thread read | `config.py`, `src/security/access.py`, `src/slack/handlers.py` |
| Document authorization | Path glob ACL sidecar, metadata propagation, pre-prompt filtering | `src/ingest/acl.py`, `document_loader.py`, `vectorstore.py` |
| Safe indexing | Versioned collections, validation, atomic pointer, retention | `src/rag/index_manager.py`, `build.py`, `scripts/ingest.py` |
| Rollback | List and activate previous retained collection | `scripts/rollback_index.py` |
| Quality gate | Minimum count, previous-count ratio, representative query/source probe | `src/rag/build.py` |
| Source integrity | `[S#]` context labels and multi-source mapping | `src/rag/pipeline.py` |
| Prompt injection reduction | Treat document instructions as untrusted data | `src/rag/pipeline.py` |
| Load protection | Fixed worker count and bounded waiting capacity | `src/slack/handlers.py` |
| Error disclosure | User-facing incident ID, detailed rotating error log | `src/slack/handlers.py` |
| Privacy logging | PII masking, Slack identifier pseudonymization, rotation | `src/security/pii.py`, `access.py`, `handlers.py` |
| External LLM minimization | Explicit opt-in, outbound PII masking, source-path omission | `config.py`, `src/providers/__init__.py`, `src/rag/pipeline.py` |
| Slack extraction | Incremental merge, checkpoint, atomic file write, resolved reaction option | `scripts/export_slack.py`, `slack_exporter.py` |
| Windows automation | `.env` loading, dynamic model, log rotation, no broad app.py kill | `scripts/common.ps1`, `nightly_ingest.ps1` |
| Preflight | Configuration, dependency, ACL, probe, Ollama checks | `scripts/preflight.py` |
| Core tests | ACL, PII, chunking, deterministic IDs, atomic manifest | `tests/test_core.py` |
| Event idempotency | SQLite unique-constraint dedup, survives process restart, TTL cleanup | `src/slack/event_store.py` |
| Per-user rate limiting | Token bucket + max-concurrent-per-user, wider admin quota | `src/slack/rate_limiter.py` |
| Hybrid retrieval (opt-in) | RRF fusion of dense rank and BM25 rank within the dense overfetch window | `src/rag/bm25.py`, `src/rag/vectorstore.py` |
| Threshold calibration tooling | Precision/recall/F1 sweep over labeled queries to pick `DISTANCE_MAX` | `scripts/calibrate_thresholds.py` |
| Security-domain isolation (opt-in) | Physically separate Chroma collection per document-ACL `domain`, per-domain independent rebuild/validate/rollback | `src/security/domains.py`, `src/rag/index_manager.py`, `src/rag/vectorstore.py`, `scripts/ingest.py`, `scripts/rollback_index.py` |

## 2. Design-complete but not fully implemented

### 2.1 Security-domain collection isolation — implemented (opt-in)

Set `SECURITY_DOMAIN_ISOLATION=true` and define `config/security-domains.json`
(see `config/security-domains.example.json`) to route documents into
physically separate Chroma collections by the document ACL's `domain` field
(`config/document-acl.example.json`, defaults to `"public"`).

- `src/security/domains.py` resolves which domains a user/channel may query;
  admins get all configured domains.
- `src/rag/index_manager.py` and `src/rag/vectorstore.py` are domain-aware:
  each domain gets its own versioned pointer file (`active_index__<domain>.json`)
  and collection namespace, so hot-reload, rollback, and retention all work
  per domain, independent of other domains.
- `scripts/ingest.py` partitions chunks by domain and builds/validates/activates
  each domain's collection independently — a validation failure in one domain
  does not block another domain's activation (the whole point of isolation is
  reducing blast radius). `scripts/rollback_index.py` takes `--domain` to roll
  back one domain without touching the others.
- `src/rag/pipeline.py` queries only the domains a user is allowed to see,
  merges results by dense distance across domains, then (if
  `HYBRID_RETRIEVAL_ENABLED`) applies the same RRF fusion as the
  single-collection path (§2.4) on the merged set.
- The existing user/channel document ACL (`document_access_allowed`) still
  runs inside each domain query as a second layer — domain isolation narrows
  which collections are ever touched, it does not replace the per-document check.

Default (`SECURITY_DOMAIN_ISOLATION=false`) behavior is completely unchanged:
single collection, no domain routing, no new files written.

Not implemented: `--append` incremental ingestion is not domain-aware yet (it
still appends to the single default-domain collection regardless of the flag,
with a printed warning) — only full rebuilds (`scripts/ingest.py` without
`--append`) support domain routing.

### 2.2 Persistent Slack event idempotency — implemented

`src/slack/event_store.py` now backs deduplication with a SQLite table
(`event_id` unique, `received_at`) instead of an in-memory deque, so a process
restart no longer allows Slack retries to be reprocessed. `EVENT_STORE_PATH`
and `EVENT_STORE_RETENTION_DAYS` (default 7) control location and TTL cleanup,
which runs once at handler registration.

Not implemented: per-event `status`/`response_ts` audit columns — the current
table only proves "seen or not," not full request/response audit history.
That remains future work if audit-grade traceability is needed (see §2.5).

### 2.3 Per-user rate limiting — implemented (fair scheduling not implemented)

`src/slack/rate_limiter.py` adds a per-user token bucket
(`RATE_LIMIT_PER_USER_PER_MIN`, `RATE_LIMIT_BURST`) and a
max-concurrent-per-user cap (`MAX_CONCURRENT_PER_USER`, default 1) so one user
can no longer occupy every worker slot. Admins get a separate, wider quota
(`RATE_LIMIT_ADMIN_PER_MIN`).

Not implemented: the global queue is still FIFO, not split per user with
round-robin dispatch. The rate limit and concurrency cap bound how much of the
queue one user can consume, but a burst of distinct users can still queue
ahead of a slower one. Round-robin dispatch remains future work if that proves
insufficient in practice.

### 2.4 Hybrid retrieval and reranking — partially implemented

`src/rag/bm25.py` (dependency-free, Hangul-bigram-aware Okapi BM25) and
`src/rag/vectorstore.py`'s `_hybrid_rerank` now fuse dense rank and BM25 rank
via reciprocal rank fusion, gated by `HYBRID_RETRIEVAL_ENABLED` (default off).
`scripts/calibrate_thresholds.py` computes precision/recall/F1 over labeled
queries to help choose `DISTANCE_MAX`.

Scoped differently from the original recommendation, deliberately:

- BM25 is computed only over the dense overfetch candidate window (already
  fetched for the existing ACL filter step), not a separately maintained
  full-corpus BM25 index. This avoids a second index to keep in sync with the
  versioned Chroma collections, at the cost of not surfacing BM25-only matches
  that dense search misses entirely.
- No local cross-encoder reranker: adding one means a new heavy ML dependency
  and a model download, and without a labeled evaluation set in this
  environment there was no way to validate it actually improves ranking here.
  `scripts/calibrate_thresholds.py` gives an operator the tooling to build
  that evaluation set first.
- The confidence gate (`hits[0].distance` vs `DISTANCE_MAX`) still reads the
  literal dense distance of whichever hit ends up ranked first after fusion —
  it was not redefined against a fused score, since that would change
  hallucination-avoidance behavior without empirical calibration.

### 2.5 Immutable audit logging

Rotating local logs are operational logs, not tamper-evident audit records.

Recommended implementation:

- append-only SQLite or central log service
- hash chain per record
- restricted administrator access
- explicit retention and deletion policy
- separate security audit events from question content logs

### 2.6 High availability

Current Chroma `PersistentClient` and pointer file assume one trusted host.

For multi-host operation:

- managed/server vector database
- object storage for immutable index manifests
- distributed lock for rebuild activation
- health probes and service supervisor
- secret manager instead of `.env`

### 2.7 Full integration tests

The package includes pure logic tests, but the following require a controlled test workspace and local models:

- Slack Socket Mode event receipt
- channel/DM authorization matrix
- reaction feedback event
- Ollama embedding dimensions and latency
- Chroma build, pointer hot-switch, rollback
- OpenAI external-transmission safeguard
- PowerShell Task Scheduler execution

## 3. Recommended release gates

### Gate A — Internal pilot

Step-by-step execution order: [`docs/gate-a-checklist.md`](gate-a-checklist.md).

- Preflight passes
- allowlist configured
- document ACL reviewed
- at least 20 representative probe questions
- `REQUIRE_REBUILD_PROBES=true`
- one successful rebuild and rollback drill
- no restricted document leakage in authorization tests

### Gate B — Department-wide use

- persistent event idempotency
- per-user rate limits
- calibrated threshold dataset
- resolved-only Slack corpus or human-curated source corpus
- documented log retention and privacy owner

### Gate C — Company-wide or regulated data

- security-domain collection isolation
- central identity/authorization source
- immutable audit trail
- secrets manager
- high-availability vector service
- formal threat model and penetration test

## 4. Known operational cautions

- `--force-activate` bypasses validation and should be restricted to emergency recovery.
- `ACCESS_CONTROL_MODE=allow_all` disables Slack allowlisting.
- `ADMIN_USER_IDS` bypasses document ACL; membership must be minimal.
- OpenAI mode transmits masked retrieved text and questions externally; heuristic masking cannot guarantee complete de-identification.
- PII masking is heuristic and cannot guarantee removal of all names, addresses, or organization-specific identifiers.
- Monthly full Slack extraction is recommended even when nightly incremental extraction is enabled.
