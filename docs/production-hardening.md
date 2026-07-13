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

## 2. Design-complete but not fully implemented

### 2.1 Security-domain collection isolation

Current document ACL is enforced after vector retrieval. It prevents restricted text from entering the LLM context, but retrieval quality can decline when restricted hits dominate the overfetch set.

Recommended next design:

```text
public/internal collection
support collection
finance collection
executive collection
        │
        ▼
Access resolver selects permitted collection set
        │
        ▼
Parallel retrieval per collection
        │
        ▼
Global rerank and top-k merge
```

This also reduces the blast radius of metadata or application-layer ACL defects.

### 2.2 Persistent Slack event idempotency

Current duplicate event cache is in memory and holds the latest 1,000 IDs. A process restart can allow Slack retries to be processed again.

Recommended implementation:

- SQLite table: `event_id`, `received_at`, `status`, `response_ts`
- unique constraint on `event_id`
- transactionally insert before queueing
- TTL cleanup after 7 days
- mark completed/failed for audit

### 2.3 Per-user rate limiting and fair scheduling

The global bounded queue prevents resource exhaustion but one user can occupy all slots.

Recommended implementation:

- token bucket per Slack user
- maximum one active generation per user
- global queue split by user and round-robin dispatcher
- administrator-specific higher quota

### 2.4 Hybrid retrieval and reranking

Current retrieval is dense vector search only.

Recommended implementation:

- Korean-aware BM25 index
- dense top 30 + BM25 top 30
- reciprocal rank fusion
- local cross-encoder reranker top 20 → top 5
- thresholds calibrated from labeled queries rather than fixed intuition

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
