"""Chroma 벡터 스토어 래퍼.

활성 인덱스 포인터가 바뀌면 질의 직전에 새 컬렉션 핸들로 자동 전환한다.
문서 ACL은 검색 결과가 LLM 컨텍스트에 들어가기 전에 강제 적용한다.
"""
from __future__ import annotations

from pathlib import Path

import chromadb

from config import config
from src.rag.bm25 import bm25_scores
from src.rag.index_manager import pointer_path, read_active_manifest
from src.security.access import document_access_allowed


def hybrid_rerank(query_text: str, candidates: list[dict]) -> list[dict]:
    """dense 순위(=candidates의 기존 순서)와 BM25 순위를 RRF로 융합해 재정렬한다.

    각 hit의 dense distance 값 자체는 바꾸지 않는다 — 파이프라인의 confidence
    gate(distance_max)는 계산된 순서상 1위 hit의 distance를 그대로 사용한다.
    """
    texts = [c["text"] for c in candidates]
    scores = bm25_scores(query_text, texts)
    bm25_order = sorted(range(len(candidates)), key=lambda i: scores[i], reverse=True)
    bm25_rank_of = {idx: rank for rank, idx in enumerate(bm25_order)}
    k = config.hybrid_rrf_k
    fused_order = sorted(
        range(len(candidates)),
        key=lambda idx: (1.0 / (k + idx)) + (1.0 / (k + bm25_rank_of[idx])),
        reverse=True,
    )
    return [candidates[idx] for idx in fused_order]


class VectorStore:
    def __init__(self, collection_name: str | None = None, *, create: bool = True, domain: str | None = None) -> None:
        self.client = chromadb.PersistentClient(path=config.chroma_path)
        self._fixed_name = collection_name
        self._domain = domain
        self._pointer_mtime_ns: int | None = None
        self._manifest: dict = {}
        self.collection = self._open(collection_name, create=create)

    def _open(self, name: str | None, *, create: bool):
        if name is None:
            self._manifest = read_active_manifest(self._domain)
            name = self._manifest["collection"]
            self._pointer_mtime_ns = self._pointer_mtime()
            # 버전 포인터가 가리키는 컬렉션이 사라졌다면 빈 컬렉션을 자동 생성하지 않는다.
            # 포인터 손상을 숨기지 않고 시작 단계에서 실패시켜 운영자가 롤백/복구하게 한다.
            if not self._manifest.get("legacy"):
                return self.client.get_collection(name=name)
        if create:
            return self.client.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})
        return self.client.get_collection(name=name)

    def _pointer_mtime(self) -> int | None:
        try:
            return Path(pointer_path(self._domain)).stat().st_mtime_ns
        except OSError:
            return None

    def _refresh_active(self) -> None:
        if self._fixed_name is not None:
            return
        mtime = self._pointer_mtime()
        if mtime == self._pointer_mtime_ns:
            return
        manifest = read_active_manifest(self._domain)
        next_name = manifest["collection"]
        if next_name != self.collection.name:
            # 포인터가 잘못됐을 경우 기존 정상 핸들을 유지한다.
            try:
                next_collection = self.client.get_collection(name=next_name)
            except Exception:  # noqa: BLE001
                return
            self.collection = next_collection
        self._manifest = manifest
        self._pointer_mtime_ns = mtime

    @property
    def active_manifest(self) -> dict:
        self._refresh_active()
        return dict(self._manifest or read_active_manifest(self._domain))

    def add(self, ids, documents, embeddings, metadatas) -> None:
        self.collection.add(ids=ids, documents=documents, embeddings=embeddings, metadatas=metadatas)

    def upsert(self, ids, documents, embeddings, metadatas) -> None:
        self.collection.upsert(ids=ids, documents=documents, embeddings=embeddings, metadatas=metadatas)

    def query(
        self,
        query_embedding,
        top_k: int,
        *,
        user_id: str | None = None,
        channel_id: str | None = None,
        admin: bool = False,
        query_text: str | None = None,
    ) -> list[dict]:
        self._refresh_active()
        total = self.collection.count()
        if total <= 0:
            return []
        requested = min(total, max(top_k, top_k * config.retrieval_overfetch))
        res = self.collection.query(query_embeddings=[query_embedding], n_results=requested)
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        candidates: list[dict] = []
        for document, metadata, distance in zip(docs, metas, dists):
            metadata = metadata or {}
            if not document_access_allowed(metadata, user_id, channel_id, admin=admin):
                continue
            candidates.append({"text": document, "metadata": metadata, "distance": distance})
        if config.hybrid_retrieval_enabled and query_text and len(candidates) > 1:
            candidates = hybrid_rerank(query_text, candidates)
        return candidates[:top_k]

    def count(self) -> int:
        self._refresh_active()
        return self.collection.count()
