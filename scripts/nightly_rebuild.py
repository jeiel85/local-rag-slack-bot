"""야간 무인 전체 재구축.

새 버전 컬렉션 빌드 → 양/회귀/probe 검증 → 활성 포인터 원자 교체.
빌드 또는 검증 실패 시 기존 인덱스는 계속 사용된다.
"""
from __future__ import annotations

import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import chromadb  # noqa: E402

from config import config  # noqa: E402
from src.rag.build import collect_chunks, embed_chunks, validate_collection  # noqa: E402
from src.rag.index_manager import (  # noqa: E402
    activate_index,
    cleanup_old_versions,
    collection_exists,
    new_version_name,
    read_active_manifest,
)

DRY = os.getenv("NIGHTLY_DRY") == "1"
DRY_N = int(os.getenv("NIGHTLY_DRY_CHUNKS", "100"))


def log(message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def notify(message: str) -> None:
    if not config.slack_bot_token or not config.report_slack_user:
        log("슬랙 통보 설정 없음 — 콘솔 로그만 기록")
        return
    try:
        from slack_sdk import WebClient
        client = WebClient(token=config.slack_bot_token)
        ims = client.conversations_list(types="im", limit=200)["channels"]
        dm = next((x for x in ims if x.get("user") == config.report_slack_user), None)
        if dm:
            client.chat_postMessage(channel=dm["id"], text=message)
            log("슬랙 통보 발송")
        else:
            log("기존 DM 채널을 찾지 못해 통보 생략")
    except Exception as exc:  # noqa: BLE001
        log(f"슬랙 통보 실패: {exc}")


def main() -> int:
    started = time.time()
    client = chromadb.PersistentClient(path=config.chroma_path)
    active = read_active_manifest()
    previous_count = 0
    if collection_exists(client, active["collection"]):
        previous_count = int(client.get_collection(active["collection"]).count())

    try:
        chunks, fingerprint, document_count = collect_chunks(config.documents_path)
    except Exception as exc:  # noqa: BLE001
        notify(f"⚠️ 야간 재구축 중단: 문서 로드 실패({exc}). 기존 인덱스 유지.")
        return 1
    log(f"{document_count}문서 → {len(chunks)}청크")
    if DRY:
        chunks = chunks[:DRY_N]
        log(f"[DRY] {len(chunks)}청크로 제한, 활성화 생략")
    if not chunks:
        notify("⚠️ 야간 재구축 중단: 청크가 0개입니다. 기존 인덱스 유지.")
        return 1

    version = new_version_name()
    collection = client.create_collection(version, metadata={"hnsw:space": "cosine"})
    try:
        embed_chunks(collection, chunks, log=log)
        # dry-run은 소량이므로 기존 대비 비율 검증을 하지 않는다.
        valid, validation = validate_collection(
            collection,
            previous_count=0 if DRY else previous_count,
            log=log,
        )
        if DRY:
            log(f"[DRY] 검증 결과={valid}, details={validation}")
            client.delete_collection(version)
            notify(f"🧪 야간 재구축 dry-run 완료: {len(chunks)}청크, 검증={valid}. 실제 활성화는 생략.")
            return 0 if valid else 1
        if not valid:
            client.delete_collection(version)
            notify(f"⚠️ 야간 재구축 검증 실패: {validation}. 기존 인덱스 유지.")
            return 1

        manifest = activate_index(
            version,
            chunk_count=collection.count(),
            embedding_model=config.ollama_embed_model,
            source_fingerprint=fingerprint,
            validation=validation,
        )
        deleted = cleanup_old_versions(client, active_name=version)
        minutes = (time.time() - started) / 60
        notify(
            f"✅ 야간 재구축 완료: {manifest['chunk_count']}청크, {minutes:.1f}분, "
            f"probe={validation.get('probe_status', 'n/a')}, 이전 버전 정리 {len(deleted)}개"
        )
        log(f"활성 포인터 교체 완료: {version}")
        return 0
    except Exception as exc:  # noqa: BLE001
        try:
            client.delete_collection(version)
        except Exception:  # noqa: BLE001
            pass
        notify(f"⚠️ 야간 재구축 실패: {exc}. 기존 인덱스 유지.")
        log(f"실패: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
