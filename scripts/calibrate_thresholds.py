"""검색 신뢰도 임계값(DISTANCE_MAX) 보정 도구.

라벨링된 대표 질의(질문 + 정답 출처 패턴) 집합에 대해 여러 DISTANCE_MAX 후보값의
precision/recall/F1을 계산해 운영 임계값 선택을 돕는다. 활성 인덱스와 임베딩 모델을
그대로 사용하므로 preflight/ingest가 끝난 뒤 실행한다.

라벨 데이터(실제 업무 질의)는 운영자가 직접 작성해야 한다.
config/threshold-calibration.example.json을 참고해 config/threshold_calibration.json을
작성한 뒤 실행한다.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from src.providers import get_embedding  # noqa: E402
from src.rag.vectorstore import VectorStore  # noqa: E402


def _load_queries(path: Path) -> list[dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    queries = raw.get("queries", []) if isinstance(raw, dict) else []
    if not queries:
        raise ValueError(f"라벨링된 질의가 없습니다: {path}")
    return queries


def _matches(source: str, patterns: list[str]) -> bool:
    if not patterns:
        return True
    return any(fnmatch.fnmatch(source, pattern) for pattern in patterns)


def _collect_top1(queries: list[dict], top_n: int) -> list[dict]:
    embedding = get_embedding()
    store = VectorStore()
    results: list[dict] = []
    for item in queries:
        question = str(item.get("question", "")).strip()
        patterns = [str(p) for p in item.get("relevant_source_patterns", []) if str(p)]
        if not question:
            continue
        vec = embedding.embed([question])[0]
        hits = store.query(vec, top_n, admin=True)
        if not hits:
            results.append({"question": question, "distance": None, "relevant": False, "patterns": patterns})
            continue
        top = hits[0]
        source = str(top["metadata"].get("source", ""))
        results.append({
            "question": question,
            "distance": float(top["distance"]),
            "relevant": _matches(source, patterns),
            "patterns": patterns,
        })
    return results


def _score_at(results: list[dict], threshold: float) -> dict:
    """상위 1건만 보는 현재 파이프라인의 confidence gate(hits[0].distance <= DISTANCE_MAX)를
    그대로 흉내 내어 threshold별 precision/recall/F1을 계산한다."""
    tp = fp = fn = tn = 0
    for r in results:
        answered = r["distance"] is not None and r["distance"] <= threshold
        if answered and r["relevant"]:
            tp += 1
        elif answered and not r["relevant"]:
            fp += 1
        elif not answered and r["relevant"]:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "threshold": threshold, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision, "recall": recall, "f1": f1,
    }


def _thresholds(start: float, stop: float, step: float) -> list[float]:
    values = []
    t = start
    while t <= stop + 1e-9:
        values.append(round(t, 4))
        t += step
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description="DISTANCE_MAX 임계값 보정")
    parser.add_argument("--labels", default="config/threshold_calibration.json", help="라벨링된 질의 JSON 경로")
    parser.add_argument("--top-n", type=int, default=5, help="질의당 조회할 후보 수")
    parser.add_argument("--start", type=float, default=0.30)
    parser.add_argument("--stop", type=float, default=0.60)
    parser.add_argument("--step", type=float, default=0.02)
    args = parser.parse_args()

    path = Path(args.labels)
    if not path.exists():
        print(f"라벨 파일이 없습니다: {path}")
        print("config/threshold-calibration.example.json을 참고해 작성하세요.")
        return 1
    queries = _load_queries(path)
    print(f"라벨링된 질의 {len(queries)}개 로드")

    results = _collect_top1(queries, args.top_n)
    scored = [_score_at(results, t) for t in _thresholds(args.start, args.stop, args.step)]

    print(f"{'threshold':>10} {'precision':>10} {'recall':>10} {'f1':>8} {'tp':>4} {'fp':>4} {'fn':>4} {'tn':>4}")
    for s in scored:
        print(
            f"{s['threshold']:>10.3f} {s['precision']:>10.3f} {s['recall']:>10.3f} {s['f1']:>8.3f} "
            f"{s['tp']:>4} {s['fp']:>4} {s['fn']:>4} {s['tn']:>4}"
        )

    best = max(scored, key=lambda s: (s["f1"], s["threshold"]))
    print(
        f"\nF1 최대 임계값: DISTANCE_MAX={best['threshold']:.3f} "
        f"(precision={best['precision']:.3f}, recall={best['recall']:.3f})"
    )
    print("FALLBACK_DISTANCE_MAX는 통상 이 값보다 0.05~0.10 낮게 설정해 '참고용 안내'만 더 보수적으로 노출하는 것을 권장합니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
