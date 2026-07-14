from __future__ import annotations

import unittest

from scripts.calibrate_thresholds import _matches, _score_at


class MatchesTests(unittest.TestCase):
    def test_empty_patterns_matches_anything(self):
        self.assertTrue(_matches("random/path.md", []))

    def test_glob_pattern(self):
        self.assertTrue(_matches("troubleshooting/payments.md", ["troubleshooting/**"]))
        self.assertFalse(_matches("installation/setup.md", ["troubleshooting/**"]))


class ScoreAtTests(unittest.TestCase):
    def test_perfect_separation_yields_f1_one(self):
        results = [
            {"question": "q1", "distance": 0.10, "relevant": True},
            {"question": "q2", "distance": 0.90, "relevant": False},
        ]
        score = _score_at(results, threshold=0.5)
        self.assertEqual(score["tp"], 1)
        self.assertEqual(score["tn"], 1)
        self.assertEqual(score["fp"], 0)
        self.assertEqual(score["fn"], 0)
        self.assertEqual(score["f1"], 1.0)

    def test_threshold_too_loose_creates_false_positive(self):
        results = [{"question": "q1", "distance": 0.55, "relevant": False}]
        score = _score_at(results, threshold=0.6)
        self.assertEqual(score["fp"], 1)
        self.assertEqual(score["precision"], 0.0)

    def test_threshold_too_strict_creates_false_negative(self):
        results = [{"question": "q1", "distance": 0.45, "relevant": True}]
        score = _score_at(results, threshold=0.3)
        self.assertEqual(score["fn"], 1)
        self.assertEqual(score["recall"], 0.0)

    def test_missing_hit_is_never_answered(self):
        results = [{"question": "q1", "distance": None, "relevant": False}]
        score = _score_at(results, threshold=1.0)
        self.assertEqual(score["tn"], 1)


if __name__ == "__main__":
    unittest.main()
