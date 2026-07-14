"""버전형 Chroma 인덱스와 활성 포인터 관리.

컬렉션 자체를 rename/delete하여 교체하지 않고, 새 버전 컬렉션을 완성한 뒤
작은 JSON 포인터 파일만 os.replace로 원자적으로 교체한다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from config import config

_VERSION_MARK = "__v"
_SAFE = re.compile(r"[^a-zA-Z0-9_-]+")


def pointer_path(domain: str | None = None) -> Path:
    suffix = f"__{_safe_base(domain)}" if domain else ""
    return Path(config.chroma_path) / f"active_index{suffix}.json"


def _safe_base(name: str) -> str:
    cleaned = _SAFE.sub("_", name).strip("_-") or "docs_qa"
    return cleaned[:120]


def version_prefix(base_name: str | None = None, domain: str | None = None) -> str:
    base = _safe_base(base_name or config.collection_name)
    if domain:
        base = f"{base}__dom_{_safe_base(domain)}"
    return f"{base}{_VERSION_MARK}"


def new_version_name(base_name: str | None = None, domain: str | None = None) -> str:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{version_prefix(base_name, domain)}{stamp}_{uuid.uuid4().hex[:8]}"


def read_active_manifest(domain: str | None = None) -> dict[str, Any]:
    path = pointer_path(domain)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("collection"), str):
            return raw
    except (OSError, json.JSONDecodeError):
        pass
    # 구버전 호환: 포인터가 없으면 기존 고정 컬렉션명(도메인이 있으면 도메인 접미사 포함)을 사용한다.
    fallback = f"{config.collection_name}__dom_{_safe_base(domain)}" if domain else config.collection_name
    return {"collection": fallback, "legacy": True}


def activate_index(
    collection_name: str,
    *,
    chunk_count: int,
    embedding_model: str,
    source_fingerprint: str,
    validation: dict | None = None,
    domain: str | None = None,
) -> dict[str, Any]:
    path = pointer_path(domain)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "collection": collection_name,
        "activated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "chunk_count": int(chunk_count),
        "embedding_model": embedding_model,
        "source_fingerprint": source_fingerprint,
        "validation": validation or {},
        "domain": domain,
    }
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        # POSIX에서는 디렉터리 엔트리까지 동기화한다. Windows는 디렉터리 open이
        # 지원되지 않을 수 있으므로 실패를 허용하되 파일 교체 자체는 유지한다.
        try:
            directory_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return manifest


def collection_names(client) -> list[str]:
    names: list[str] = []
    for item in client.list_collections():
        if isinstance(item, str):
            names.append(item)
        else:
            name = getattr(item, "name", None)
            if name:
                names.append(str(name))
    return names


def collection_exists(client, name: str) -> bool:
    return name in set(collection_names(client))


def cleanup_old_versions(client, *, active_name: str, domain: str | None = None, keep: int | None = None) -> list[str]:
    """활성 컬렉션과 최신 N개 버전을 보존하고 더 오래된 버전만 삭제한다."""
    keep_n = max(1, keep if keep is not None else config.index_keep_versions)
    prefix = version_prefix(domain=domain)
    versions = sorted((n for n in collection_names(client) if n.startswith(prefix)), reverse=True)
    protected = set(versions[:keep_n]) | {active_name}
    deleted: list[str] = []
    for name in versions:
        if name in protected:
            continue
        try:
            client.delete_collection(name)
            deleted.append(name)
        except Exception:  # noqa: BLE001 - 정리는 활성화 성공을 되돌리지 않는다.
            pass
    return deleted
