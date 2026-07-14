"""버전형 Chroma 인덱스 조회 및 롤백."""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import chromadb  # noqa: E402

from config import config  # noqa: E402
from src.rag.index_manager import activate_index, collection_names, read_active_manifest, version_prefix  # noqa: E402
from src.security.domains import known_domains  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="활성 인덱스를 이전 버전으로 롤백")
    parser.add_argument("--domain", help="도메인 분리 사용 시 대상 도메인 (SECURITY_DOMAIN_ISOLATION=true)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--previous", action="store_true", help="현재 활성 버전 바로 이전으로 롤백")
    group.add_argument("--to", help="지정 컬렉션으로 롤백")
    args = parser.parse_args()

    domain = args.domain
    if config.security_domain_isolation and not domain:
        print("SECURITY_DOMAIN_ISOLATION=true 환경에서는 --domain을 지정해야 합니다.")
        print("사용 가능한 도메인: " + ", ".join(known_domains()))
        return 2
    if not config.security_domain_isolation and domain:
        print("SECURITY_DOMAIN_ISOLATION=false 환경에서는 --domain을 사용할 수 없습니다.")
        return 2

    client = chromadb.PersistentClient(path=config.chroma_path)
    active = read_active_manifest(domain)
    prefix = version_prefix(domain=domain)
    current_collection = str(active.get("collection") or "")
    all_names = set(collection_names(client))
    versions = sorted((name for name in all_names if name.startswith(prefix)), reverse=True)
    managed_targets = set(versions)
    if current_collection in all_names:
        managed_targets.add(current_collection)
    if not domain and config.collection_name in all_names:
        # 버전 관리 이전의 고정 컬렉션명도 계속 롤백 대상으로 인정한다(마이그레이션 호환).
        managed_targets.add(config.collection_name)

    print(f"현재 활성{f' ({domain})' if domain else ''}: {active.get('collection')}")
    extra_display: list[str] = []
    if current_collection and current_collection in all_names and current_collection not in versions:
        extra_display.append(current_collection)
    if not domain and config.collection_name in all_names and config.collection_name not in versions:
        if config.collection_name not in extra_display:
            extra_display.append(config.collection_name)
    display_names = versions + extra_display
    for name in display_names:
        marker = "*" if name == active.get("collection") else " "
        try:
            count = client.get_collection(name).count()
        except Exception:  # noqa: BLE001
            count = "?"
        print(f"{marker} {name} ({count}청크)")

    if not args.previous and not args.to:
        return 0

    target = args.to
    if args.previous:
        current = active.get("collection")
        if current in versions:
            index = versions.index(current)
            if index + 1 < len(versions):
                target = versions[index + 1]
            elif not domain and config.collection_name in all_names:
                # 버전 관리 이전의 고정 컬렉션명으로 마이그레이션 호환 폴백. 도메인
                # 분리는 신규 기능이라 대응하는 레거시 컬렉션이 없으므로 적용하지 않는다.
                target = config.collection_name
            else:
                target = None
        else:
            target = versions[0] if versions else None
    if not target or target not in managed_targets:
        print("롤백 가능한 대상이 없습니다. 버전 컬렉션 또는 기존 고정 컬렉션명을 확인하세요.")
        return 1

    collection = client.get_collection(target)
    activate_index(
        target,
        chunk_count=collection.count(),
        embedding_model=str(active.get("embedding_model") or config.ollama_embed_model),
        source_fingerprint=str(active.get("source_fingerprint") or "rollback"),
        validation={"rollback": True, "from": active.get("collection")},
        domain=domain,
    )
    print(f"롤백 완료: {target}. 봇 재시작 없이 다음 질의부터 적용됩니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
