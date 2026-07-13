from __future__ import annotations

import sys
import types
import unittest
from unittest.mock import patch

if "chromadb" not in sys.modules:
    chromadb = types.ModuleType("chromadb")
    chromadb.PersistentClient = object
    sys.modules["chromadb"] = chromadb

import src.rag.vectorstore as vectorstore_module  # noqa: E402
from src.rag.vectorstore import VectorStore  # noqa: E402


class FakeCollection:
    name = "test"

    def count(self):
        return 3

    def query(self, query_embeddings, n_results):
        return {
            "documents": [["restricted", "allowed", "public"]],
            "metadatas": [[
                {"acl_users": "U9", "acl_channels": "C9", "source": "secret.md"},
                {"acl_users": "U1", "acl_channels": "C1", "source": "allowed.md"},
                {"acl_users": "*", "acl_channels": "*", "source": "public.md"},
            ]],
            "distances": [[0.1, 0.2, 0.3]],
        }


class VectorStoreAclTests(unittest.TestCase):
    def test_restricted_hits_are_removed_before_top_k(self):
        store = VectorStore.__new__(VectorStore)
        store._fixed_name = "test"
        store._pointer_mtime_ns = None
        store._manifest = {}
        store.collection = FakeCollection()
        hits = store.query([0.1], 2, user_id="U1", channel_id="C1")
        self.assertEqual([h["text"] for h in hits], ["allowed", "public"])

    def test_admin_can_read_restricted_hit(self):
        store = VectorStore.__new__(VectorStore)
        store._fixed_name = "test"
        store._pointer_mtime_ns = None
        store._manifest = {}
        store.collection = FakeCollection()
        hits = store.query([0.1], 1, user_id="ADMIN", channel_id="OTHER", admin=True)
        self.assertEqual(hits[0]["text"], "restricted")


class FakeClient:
    def __init__(self):
        self.get_calls = []
        self.create_calls = []

    def get_collection(self, name):
        self.get_calls.append(name)
        return types.SimpleNamespace(name=name)

    def get_or_create_collection(self, name, metadata):
        self.create_calls.append((name, metadata))
        return types.SimpleNamespace(name=name)


class VectorStorePointerTests(unittest.TestCase):
    def test_version_pointer_never_silently_creates_missing_collection(self):
        store = VectorStore.__new__(VectorStore)
        store.client = FakeClient()
        store._fixed_name = None
        store._pointer_mtime_ns = None
        store._manifest = {}
        with patch.object(
            vectorstore_module,
            "read_active_manifest",
            return_value={"collection": "docs__v20260713", "legacy": False},
        ):
            opened = store._open(None, create=True)
        self.assertEqual(opened.name, "docs__v20260713")
        self.assertEqual(store.client.get_calls, ["docs__v20260713"])
        self.assertEqual(store.client.create_calls, [])

    def test_legacy_collection_can_be_created_for_migration(self):
        store = VectorStore.__new__(VectorStore)
        store.client = FakeClient()
        store._fixed_name = None
        store._pointer_mtime_ns = None
        store._manifest = {}
        with patch.object(
            vectorstore_module,
            "read_active_manifest",
            return_value={"collection": "docs_qa", "legacy": True},
        ):
            opened = store._open(None, create=True)
        self.assertEqual(opened.name, "docs_qa")
        self.assertEqual(store.client.get_calls, [])
        self.assertEqual(store.client.create_calls[0][0], "docs_qa")


if __name__ == "__main__":
    unittest.main()
