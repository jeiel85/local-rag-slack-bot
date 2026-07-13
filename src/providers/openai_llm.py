"""OpenAI(클라우드) LLM 구현.

전환: .env 의 LLM_BACKEND=openai + ALLOW_EXTERNAL_LLM=true + OPENAI_API_KEY 설정.
외부 전송 직전 최소화/PII 마스킹은 RAG 파이프라인 계층에서 수행한다.
나머지 코드(RAG, 슬랙, 벡터DB)는 전혀 손대지 않는다.
openai 패키지는 팩토리(get_llm)에서 지연 import 되므로, ollama 전용 환경은 영향 없다.
"""
from openai import OpenAI

from .llm_base import LLMProvider


class OpenAILLM(LLMProvider):
    def __init__(self, api_key: str, model: str):
        if not api_key:
            raise ValueError("OPENAI_API_KEY 가 .env 에 설정되어야 합니다.")
        self.client = OpenAI(api_key=api_key)
        self.model = model

    def chat(self, system: str, user: str) -> str:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return resp.choices[0].message.content or ""
