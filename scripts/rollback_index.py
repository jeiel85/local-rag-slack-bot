"""버전형 Chroma 인덱스 조회 및 롤백."""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import chromadb  # noqa: E402

from config import config  # noqa: E402
from src.rag.index_manager import activate_index, collection_names, read_active_manifest, version_prefix  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="활성 인덱스를 이전 버전으로 롤백")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--previous", action="store_true", help="현재 활성 버전 바로 이전으로 롤백")
    group.add_argument("--to", help="지정 컬렉션으로 롤백")
    args = parser.parse_args()

    client = chromadb.PersistentClient(path=config.chroma_path)
    active = read_active_manifest()
    prefix = version_prefix()
    all_names = set(collection_names(client))
    versions = sorted((name for name in all_names if name.startswith(prefix)), reverse=True)
    managed_targets = set(versions)
    if config.collection_name in all_names:
        managed_targets.add(config.collection_name)

    print(f"현재 활성: {active.get('collection')}")
    display_names = versions + ([config.collection_name] if config.collection_name in all_names else [])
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
            elif config.collection_name in all_names:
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
    )
    print(f"롤백 완료: {target}. 봇 재시작 없이 다음 질의부터 적용됩니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
