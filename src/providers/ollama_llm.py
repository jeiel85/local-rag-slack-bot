"""ollama 기반 LLM 구현 (로컬, 외부 전송 없음)."""
import ollama

from config import config

from .llm_base import LLMProvider


class OllamaLLM(LLMProvider):
    def __init__(self, host: str, model: str):
        self.client = ollama.Client(host=host)
        self.model = model

    def chat(self, system: str, user: str) -> str:
        # CPU 스레드 제한(설정 시) — GPU 없는 PC에서 작업 방해 줄이기
        options = {"num_thread": config.ollama_num_thread} if config.ollama_num_thread > 0 else None
        resp = self.client.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            options=options,
        )
        return resp["message"]["content"]
