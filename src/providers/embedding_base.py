"""임베딩(문서 벡터화) 추상 인터페이스.

주의: 인덱싱할 때와 질문할 때 반드시 '같은' 임베딩 모델을 써야 한다.
모델을 바꾸면 벡터DB를 다시 인덱싱해야 한다.
"""
from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """텍스트 목록을 임베딩 벡터 목록으로 변환한다."""
        ...
