from __future__ import annotations

import unittest

from scripts.ingest import _partition_by_domain


class PartitionByDomainTests(unittest.TestCase):
    def test_groups_chunks_by_domain_metadata(self):
        chunks = [
            {"id": "1", "metadata": {"domain": "public"}},
            {"id": "2", "metadata": {"domain": "finance"}},
            {"id": "3", "metadata": {"domain": "public"}},
        ]
        by_domain = _partition_by_domain(chunks)
        self.assertEqual({c["id"] for c in by_domain["public"]}, {"1", "3"})
        self.assertEqual({c["id"] for c in by_domain["finance"]}, {"2"})

    def test_missing_domain_metadata_falls_back_to_public(self):
        chunks = [{"id": "1", "metadata": {}}]
        by_domain = _partition_by_domain(chunks)
        self.assertEqual(list(by_domain.keys()), ["public"])


if __name__ == "__main__":
    unittest.main()
