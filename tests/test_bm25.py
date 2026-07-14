from __future__ import annotations

import unittest

from src.rag.bm25 import bm25_scores, tokenize


class TokenizeTests(unittest.TestCase):
    def test_hangul_becomes_bigrams(self):
        tokens = tokenize("결제 오류")
        self.assertIn("결제", tokens)
        self.assertIn("오류", tokens)

    def test_ascii_tokens_lowercased(self):
        self.assertEqual(tokenize("Error 1004"), ["error", "1004"])


class Bm25ScoresTests(unittest.TestCase):
    def test_relevant_document_scores_higher(self):
        query = "결제 승인 오류"
        docs = [
            "결제 승인 오류 코드 1004 해결 방법",
            "신규 단말 설치 순서 안내",
        ]
        scores = bm25_scores(query, docs)
        self.assertGreater(scores[0], scores[1])

    def test_empty_query_returns_zeros(self):
        self.assertEqual(bm25_scores("", ["아무 문서"]), [0.0])

    def test_no_documents_returns_empty_list(self):
        self.assertEqual(bm25_scores("질문", []), [])


if __name__ == "__main__":
    unittest.main()
