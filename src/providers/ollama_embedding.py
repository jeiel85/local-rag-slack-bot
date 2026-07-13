"""ollama 기반 임베딩 구현 (로컬)."""
import ollama

from config import config

from .embedding_base import EmbeddingProvider


class OllamaEmbedding(EmbeddingProvider):
    def __init__(self, host: str, model: str):
        self.client = ollama.Client(host=host)
        self.model = model

    def embed(self, texts: list[str]) -> list[list[float]]:
        # CPU 스레드 제한(설정 시) — 인덱싱/질의가 PC를 독점하지 않게
        options = {"num_thread": config.ollama_num_thread} if config.ollama_num_thread > 0 else None
        vectors: list[list[float]] = []
        for t in texts:
            resp = self.client.embeddings(
                model=self.model, prompt=t, options=options,
                keep_alive=config.ollama_keep_alive,  # 모델을 메모리에 유지 → 콜드스타트 방지
            )
            vectors.append(resp["embedding"])
        return vectors
