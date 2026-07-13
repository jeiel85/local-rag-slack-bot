"""인덱스 빌드와 검증 공통 로직."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import time
from pathlib import Path
from typing import Callable

from config import config
from src.ingest.document_loader import load_document_records
from src.providers import get_embedding
from src.rag.chunker import chunk_markdown

LogFn = Callable[[str], None]


def collect_chunks(source: str) -> tuple[list[dict], str, int]:
    records = load_document_records(source)
    chunks: list[dict] = []
    digest = hashlib.sha256()
    for record in records:
        digest.update(record["source"].encode("utf-8"))
        digest.update(hashlib.sha256(record["text"].encode("utf-8")).digest())
        chunks.extend(
            chunk_markdown(
                record["text"],
                source=record["source"],
                base_metadata=record["metadata"],
            )
        )
    return chunks, digest.hexdigest(), len(records)


def embed_chunks(
    collection,
    chunks: list[dict],
    *,
    batch_size: int = 50,
    retries: int = 3,
    log: LogFn = print,
) -> None:
    embedding = get_embedding()
    total = len(chunks)
    started = time.time()
    for i in range(0, total, batch_size):
        batch = chunks[i:i + batch_size]
        texts = [c["text"] for c in batch]
        vectors = None
        last_error: Exception | None = None
        for attempt in range(retries):
            try:
                vectors = embedding.embed(texts)
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if attempt + 1 < retries:
                    log(f"임베딩 실패 {attempt + 1}/{retries}: {exc}; 5초 후 재시도")
                    time.sleep(5)
        if vectors is None:
            assert last_error is not None
            raise last_error
        collection.upsert(
            ids=[c["id"] for c in batch],
            documents=texts,
            embeddings=vectors,
            metadatas=[c["metadata"] for c in batch],
        )
        done = min(i + batch_size, total)
        elapsed = time.time() - started
        eta = (elapsed / done) * (total - done) if done else 0
        log(f"임베딩+저장 {done}/{total} ({done * 100 // total}%) · 경과 {elapsed:.0f}s · ETA {eta:.0f}s")


def _load_probe_config() -> dict:
    path = Path(config.rebuild_probe_file)
    if not path.exists():
        return {"probes": [], "minimum_pass_ratio": 1.0, "missing": True}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"probes": [], "minimum_pass_ratio": 1.0, "error": str(exc)}
    if not isinstance(raw, dict):
        return {"probes": [], "minimum_pass_ratio": 1.0, "error": "root must be object"}
    return raw


def validate_collection(
    collection,
    *,
    previous_count: int,
    log: LogFn = print,
) -> tuple[bool, dict]:
    count = int(collection.count())
    details: dict = {
        "chunk_count": count,
        "previous_chunk_count": previous_count,
        "minimum_chunks": config.min_chunks,
        "minimum_ratio": config.min_chunk_ratio,
    }
    if count < config.min_chunks:
        details["error"] = "minimum_chunks"
        return False, details
    if previous_count > 0 and count < int(previous_count * config.min_chunk_ratio):
        details["error"] = "chunk_ratio"
        return False, details

    probe_cfg = _load_probe_config()
    probes = probe_cfg.get("probes") or []
    if not probes:
        details["probe_status"] = "missing" if probe_cfg.get("missing") else "skipped"
        if probe_cfg.get("error"):
            details["probe_error"] = probe_cfg["error"]
        if config.require_rebuild_probes:
            details["error"] = "probes_required"
            return False, details
        return True, details

    embedding = get_embedding()
    results: list[dict] = []
    passed = 0
    for probe in probes:
        question = str(probe.get("question", "")).strip()
        if not question:
            results.append({"question": "", "passed": False, "reason": "empty_question"})
            continue
        max_distance = float(probe.get("max_distance", config.distance_max))
        patterns = [str(x) for x in probe.get("required_source_patterns", []) if str(x)]
        try:
            qv = embedding.embed([question])[0]
            n_results = min(max(1, config.top_k), max(1, count))
            response = collection.query(query_embeddings=[qv], n_results=n_results)
            metas = (response.get("metadatas") or [[]])[0]
            dists = (response.get("distances") or [[]])[0]
            sources = [str((m or {}).get("source", "")) for m in metas]
            top_distance = float(dists[0]) if dists else 999.0
            source_ok = not patterns or any(
                fnmatch.fnmatch(source, pattern)
                for source in sources
                for pattern in patterns
            )
            ok = bool(dists) and top_distance <= max_distance and source_ok
            result = {
                "question": question,
                "passed": ok,
                "top_distance": top_distance,
                "sources": sources,
                "required_source_patterns": patterns,
            }
            results.append(result)
            if ok:
                passed += 1
        except Exception as exc:  # noqa: BLE001
            results.append({"question": question, "passed": False, "reason": str(exc)})

    ratio = passed / len(probes) if probes else 0.0
    required_ratio = float(probe_cfg.get("minimum_pass_ratio", 1.0))
    details.update({
        "probe_status": "passed" if ratio >= required_ratio else "failed",
        "probe_passed": passed,
        "probe_total": len(probes),
        "probe_pass_ratio": ratio,
        "probe_required_ratio": required_ratio,
        "probe_results": results,
    })
    log(f"probe 검증 {passed}/{len(probes)} (요구 비율 {required_ratio:.2f})")
    if ratio < required_ratio:
        details["error"] = "probe_failure"
        return False, details
    return True, details
