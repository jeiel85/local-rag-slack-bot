from __future__ import annotations

import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch

# 외부 패키지가 설치되지 않은 정적 검증 환경에서도 파이프라인 후처리 로직을 테스트한다.
if "ollama" not in sys.modules:
    ollama = types.ModuleType("ollama")
    ollama.Client = object
    sys.modules["ollama"] = ollama
if "chromadb" not in sys.modules:
    chromadb = types.ModuleType("chromadb")
    chromadb.PersistentClient = object
    sys.modules["chromadb"] = chromadb

import src.rag.pipeline as pipeline_module  # noqa: E402
from src.rag.pipeline import RagPipeline  # noqa: E402


class FakeEmbedding:
    def embed(self, texts):
        return [[0.1, 0.2]]


class FakeLLM:
    def __init__(self, answer: str):
        self.answer = answer
        self.calls = []

    def chat(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.answer


class FakeStore:
    def __init__(self, hits):
        self.hits = hits
        self.query_args = None

    def query(self, vector, top_k, **kwargs):
        self.query_args = kwargs
        return self.hits


class PipelineCitationTests(unittest.TestCase):
    def _pipeline(self, answer: str, hits: list[dict]) -> RagPipeline:
        pipeline = RagPipeline.__new__(RagPipeline)
        pipeline.embedding = FakeEmbedding()
        pipeline.llm = FakeLLM(answer)
        pipeline.store = FakeStore(hits)
        return pipeline

    def test_only_valid_cited_source_is_mapped(self):
        hits = [
            {"text": "첫 자료", "metadata": {"source": "docs/a.md", "section": "A"}, "distance": 0.2},
            {"text": "둘째 자료", "metadata": {"source": "docs/b.md", "section": "B"}, "distance": 0.3},
        ]
        pipeline = self._pipeline("조치 방법은 재시작입니다. [S2]", hits)
        result = pipeline.answer("오류 조치", user_id="U1", channel_id="C1")
        self.assertIn("[S2] docs/b.md > B", result)
        self.assertNotIn("[S1] docs/a.md > A", result)
        self.assertEqual(pipeline.store.query_args["user_id"], "U1")
        self.assertEqual(pipeline.store.query_args["channel_id"], "C1")

    def test_missing_inline_citation_is_labeled_as_reviewed_sources(self):
        hits = [
            {"text": "자료", "metadata": {"source": "docs/a.md", "section": "A"}, "distance": 0.2},
        ]
        pipeline = self._pipeline("문서에 따르면 재시작합니다.", hits)
        result = pipeline.answer("오류 조치")
        self.assertIn("검토한 출처", result)
        self.assertIn("docs/a.md > A", result)

    def test_invalid_citation_number_is_not_exposed_as_source(self):
        hits = [
            {"text": "자료", "metadata": {"source": "docs/a.md", "section": "A"}, "distance": 0.2},
        ]
        pipeline = self._pipeline("답변 [S99]", hits)
        result = pipeline.answer("오류 조치")
        self.assertIn("검토한 출처", result)
        self.assertNotIn("[S99]", result)

    def test_openai_prompt_masks_pii_and_omits_source_paths(self):
        hits = [
            {
                "text": "담당자 이메일은 agent@example.com이고 연락처는 010-1234-5678입니다.",
                "metadata": {"source": "secret/customers.xlsx", "section": "VIP"},
                "distance": 0.2,
            },
        ]
        pipeline = self._pipeline("연락처를 확인했습니다. [S1]", hits)
        fake_config = SimpleNamespace(
            llm_backend="openai",
            mask_external_pii=True,
            top_k=5,
            distance_max=0.47,
            fallback_distance_max=0.40,
            slack_workspace="",
            security_domain_isolation=False,
        )
        with patch.object(pipeline_module, "config", fake_config):
            result = pipeline.answer("010-9999-8888로 연락해줘")

        sent_prompt = pipeline.llm.calls[0][1]
        self.assertNotIn("010-9999-8888", sent_prompt)
        self.assertNotIn("agent@example.com", sent_prompt)
        self.assertNotIn("010-1234-5678", sent_prompt)
        self.assertNotIn("secret/customers.xlsx", sent_prompt)
        self.assertIn("[전화번호]", sent_prompt)
        self.assertIn("[이메일]", sent_prompt)
        # 실제 검증된 출처는 로컬 후처리 단계에서만 사용자에게 표시된다.
        self.assertIn("secret/customers.xlsx > VIP", result)


class DomainMergeTests(unittest.TestCase):
    def _pipeline_with_domains(self, stores: dict) -> RagPipeline:
        pipeline = RagPipeline.__new__(RagPipeline)
        pipeline._domain_stores = stores
        return pipeline

    def test_merges_and_sorts_by_distance_across_domains(self):
        public_store = FakeStore([{"text": "p1", "metadata": {"source": "public/a.md"}, "distance": 0.30}])
        finance_store = FakeStore([{"text": "f1", "metadata": {"source": "finance/b.md"}, "distance": 0.10}])
        pipeline = self._pipeline_with_domains({"public": public_store, "finance": finance_store})
        fake_config = SimpleNamespace(hybrid_retrieval_enabled=False, hybrid_rrf_k=60)
        with patch.object(pipeline_module, "config", fake_config):
            hits = pipeline._query_domains(
                {"public", "finance"}, [0.1, 0.2], 5,
                user_id="U1", channel_id="C1", admin=False,
            )
        self.assertEqual([h["text"] for h in hits], ["f1", "p1"])

    def test_respects_top_k_after_merge(self):
        public_store = FakeStore([
            {"text": "p1", "metadata": {"source": "a"}, "distance": 0.10},
            {"text": "p2", "metadata": {"source": "b"}, "distance": 0.20},
        ])
        finance_store = FakeStore([{"text": "f1", "metadata": {"source": "c"}, "distance": 0.15}])
        pipeline = self._pipeline_with_domains({"public": public_store, "finance": finance_store})
        fake_config = SimpleNamespace(hybrid_retrieval_enabled=False, hybrid_rrf_k=60)
        with patch.object(pipeline_module, "config", fake_config):
            hits = pipeline._query_domains(
                {"public", "finance"}, [0.1], 2,
                user_id=None, channel_id=None, admin=True,
            )
        self.assertEqual([h["text"] for h in hits], ["p1", "f1"])

    def test_disallowed_domain_is_never_queried(self):
        public_store = FakeStore([{"text": "p1", "metadata": {"source": "a"}, "distance": 0.10}])
        finance_store = FakeStore([{"text": "f1", "metadata": {"source": "b"}, "distance": 0.05}])
        pipeline = self._pipeline_with_domains({"public": public_store, "finance": finance_store})
        fake_config = SimpleNamespace(hybrid_retrieval_enabled=False, hybrid_rrf_k=60)
        with patch.object(pipeline_module, "config", fake_config):
            hits = pipeline._query_domains(
                {"public"}, [0.1], 5,
                user_id="U1", channel_id="C1", admin=False,
            )
        self.assertEqual([h["text"] for h in hits], ["p1"])
        self.assertIsNone(finance_store.query_args)


if __name__ == "__main__":
    unittest.main()
