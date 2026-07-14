"""문서 인덱싱 스크립트.

기본 전체 재구축은 새 버전 컬렉션에 빌드/검증한 뒤 활성 포인터만 교체한다.
기존 정상 인덱스는 즉시 삭제하지 않으므로 중간 실패 시 서비스에 영향이 없다.

SECURITY_DOMAIN_ISOLATION=true이면 청크의 domain 메타데이터별로 별도 컬렉션을
빌드/검증/활성화한다. 한 도메인의 검증 실패가 다른 도메인의 활성화를 막지 않는다
(도메인 분리의 목적 자체가 장애 반경 축소이므로).
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import chromadb  # noqa: E402

from config import config, validate_config  # noqa: E402
from src.ingest.document_loader import summarize_by_ext  # noqa: E402
from src.rag.build import collect_chunks, embed_chunks, validate_collection  # noqa: E402
from src.rag.index_manager import (  # noqa: E402
    activate_index,
    cleanup_old_versions,
    collection_exists,
    new_version_name,
    read_active_manifest,
)
from src.rag.vectorstore import VectorStore  # noqa: E402
from src.security.domains import DEFAULT_DOMAIN  # noqa: E402


def _partition_by_domain(chunks: list[dict]) -> dict[str, list[dict]]:
    by_domain: dict[str, list[dict]] = {}
    for chunk in chunks:
        domain = str(chunk["metadata"].get("domain") or DEFAULT_DOMAIN)
        by_domain.setdefault(domain, []).append(chunk)
    return by_domain


def _build_and_activate(
    client,
    domain_chunks: list[dict],
    fingerprint: str,
    args: argparse.Namespace,
    *,
    domain: str | None,
    no_cleanup: bool,
) -> bool:
    label = f"[{domain}] " if domain else ""
    manifest = read_active_manifest(domain)
    previous_count = 0
    if collection_exists(client, manifest["collection"]):
        previous_count = client.get_collection(manifest["collection"]).count()

    version = new_version_name(domain=domain)
    collection = client.create_collection(version, metadata={"hnsw:space": "cosine"})
    started = time.time()
    print(f"{label}새 버전 빌드: {version}")
    try:
        embed_chunks(collection, domain_chunks)
        valid, validation = validate_collection(collection, previous_count=previous_count)
        if not valid and not args.force_activate:
            print(f"{label}검증 실패로 활성화하지 않습니다: {validation}")
            client.delete_collection(version)
            return False
        if not valid:
            validation["forced"] = True
        activate_index(
            version,
            chunk_count=collection.count(),
            embedding_model=config.ollama_embed_model,
            source_fingerprint=fingerprint,
            validation=validation,
            domain=domain,
        )
        deleted = [] if no_cleanup else cleanup_old_versions(client, active_name=version, domain=domain)
        print(
            f"{label}활성화 완료: {version} / {collection.count()}청크 / "
            f"{time.time() - started:.1f}초 / 이전 버전 정리 {len(deleted)}개"
        )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"{label}인덱싱 실패. 기존 활성 인덱스는 유지됩니다: {exc}")
        try:
            client.delete_collection(version)
        except Exception:  # noqa: BLE001
            pass
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="기반 데이터를 안전하게 벡터DB에 인덱싱")
    parser.add_argument("--source", default=config.documents_path, help=f"인덱싱할 폴더 (기본: {config.documents_path})")
    parser.add_argument("--append", action="store_true", help="활성 인덱스에 추가/갱신. 삭제된 문서는 제거되지 않음")
    parser.add_argument("--force-activate", action="store_true", help="검증 실패를 무시하고 새 버전을 활성화(비권장)")
    parser.add_argument("--no-cleanup", action="store_true", help="오래된 버전 컬렉션 정리를 생략")
    args = parser.parse_args()

    errors = validate_config(require_slack=False)
    # 인덱싱 자체에는 Slack allowlist 미설정이 치명적이지 않으므로 해당 오류만 제외한다.
    errors = [e for e in errors if "ALLOWED_USER_IDS" not in e]
    if errors:
        print("설정 오류:\n- " + "\n- ".join(errors))
        return 2

    print(f"소스 폴더: {args.source}")
    counts = summarize_by_ext(args.source)
    if counts:
        print("발견된 지원 파일:", ", ".join(f"{k} {v}개" for k, v in sorted(counts.items())))

    chunks, fingerprint, document_count = collect_chunks(args.source)
    print(f"문서 {document_count}개 → 청크 {len(chunks)}개")
    if not chunks:
        print("인덱싱할 청크가 없습니다.")
        return 1

    if args.append:
        if config.security_domain_isolation:
            print("경고: --append는 아직 도메인 분리를 지원하지 않습니다. 기본 활성 컬렉션에만 추가됩니다.")
        store = VectorStore()
        embed_chunks(store.collection, chunks)
        print(f"추가/갱신 완료. 활성 컬렉션 {store.collection.name}, 누적 {store.count()}청크")
        return 0

    client = chromadb.PersistentClient(path=config.chroma_path)

    if not config.security_domain_isolation:
        ok = _build_and_activate(client, chunks, fingerprint, args, domain=None, no_cleanup=args.no_cleanup)
        return 0 if ok else 1

    by_domain = _partition_by_domain(chunks)
    print("도메인별 청크: " + ", ".join(f"{d} {len(c)}개" for d, c in sorted(by_domain.items())))
    overall_ok = True
    for domain, domain_chunks in sorted(by_domain.items()):
        ok = _build_and_activate(client, domain_chunks, fingerprint, args, domain=domain, no_cleanup=args.no_cleanup)
        overall_ok = overall_ok and ok
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
