"""의존성 없는 경량 Okapi BM25.

Chroma는 키워드 검색을 지원하지 않으므로, 이미 dense 검색으로 좁혀진 후보군
안에서만 BM25 점수를 계산해 하이브리드 재랭킹에 사용한다(전체 코퍼스 인덱스를
따로 구축하지 않는다). 한국어는 공백 기반 토큰화만으로는 정확도가 낮으므로
한글 구간은 문자 bigram으로 보강한다.
"""
from __future__ import annotations

import math
import re

_TOKEN = re.compile(r"[A-Za-z0-9]+")
_HANGUL_RUN = re.compile(r"[가-힣]+")


def tokenize(text: str) -> list[str]:
    tokens = [t.lower() for t in _TOKEN.findall(text or "")]
    for run in _HANGUL_RUN.findall(text or ""):
        if len(run) < 2:
            tokens.append(run)
            continue
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def bm25_scores(query: str, documents: list[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    """documents와 같은 순서로 정렬된 BM25 점수 리스트를 반환한다."""
    n = len(documents)
    query_tokens = tokenize(query)
    if n == 0 or not query_tokens:
        return [0.0] * n

    doc_tokens = [tokenize(doc) for doc in documents]
    doc_lens = [len(tokens) for tokens in doc_tokens]
    avgdl = (sum(doc_lens) / n) if n else 0.0

    df: dict[str, int] = {}
    for tokens in doc_tokens:
        for term in set(tokens):
            df[term] = df.get(term, 0) + 1

    idf = {term: math.log(1 + (n - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()}

    scores: list[float] = []
    for tokens, doc_len in zip(doc_tokens, doc_lens):
        if not tokens:
            scores.append(0.0)
            continue
        tf: dict[str, int] = {}
        for term in tokens:
            tf[term] = tf.get(term, 0) + 1
        score = 0.0
        for term in query_tokens:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            denom = freq + k1 * (1 - b + b * (doc_len / avgdl if avgdl else 0.0))
            score += idf.get(term, 0.0) * (freq * (k1 + 1)) / (denom if denom else 1.0)
        scores.append(score)
    return scores
