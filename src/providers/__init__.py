"""백엔드 팩토리.

config.llm_backend 값에 따라 적절한 구현을 골라준다.
파이프라인은 get_llm() / get_embedding() 만 호출하므로,
백엔드를 바꿔도 호출하는 쪽 코드는 바뀌지 않는다.
"""
from config import config

from .embedding_base import EmbeddingProvider
from .llm_base import LLMProvider
from .ollama_embedding import OllamaEmbedding
from .ollama_llm import OllamaLLM


def get_llm() -> LLMProvider:
    if config.llm_backend == "ollama":
        return OllamaLLM(config.ollama_host, config.ollama_chat_model)
    if config.llm_backend == "openai":
        if not config.allow_external_llm:
            raise ValueError("OpenAI 사용은 ALLOW_EXTERNAL_LLM=true 명시가 필요합니다.")
        from .openai_llm import OpenAILLM  # 지연 import (openai 미설치 환경 보호)

        return OpenAILLM(config.openai_api_key, config.openai_chat_model)
    raise ValueError(f"알 수 없는 LLM_BACKEND: {config.llm_backend}")


def get_embedding() -> EmbeddingProvider:
    """임베딩은 백엔드와 무관하게 로컬 ollama를 사용한다.

    OpenAI 모드는 생성만 클라우드로 전환하는 하이브리드 모드이므로 재인덱싱이 필요 없다.
    """
    return OllamaEmbedding(config.ollama_host, config.ollama_embed_model)
