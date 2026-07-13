"""LLM 백엔드 추상 인터페이스.

ollama든 외부 API든, 이 인터페이스만 만족하면
RAG 파이프라인이나 슬랙 핸들러는 전혀 손대지 않고 교체할 수 있다.
(보안 승인 후 클라우드 전환의 핵심 지점)
"""
from abc import ABC, abstractmethod


class LLMProvider(ABC):
    @abstractmethod
    def chat(self, system: str, user: str) -> str:
        """system/user 프롬프트를 받아 모델 응답 텍스트를 반환한다."""
        ...
