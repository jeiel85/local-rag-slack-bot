from __future__ import annotations

import json
import tempfile
from dataclasses import replace
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import config as config_module
from src.ingest.acl import resolve_acl
from src.rag.chunker import chunk_markdown
from src.rag import index_manager
from src.security import access
from src.security.pii import mask_pii


class PiiTests(unittest.TestCase):
    def test_masks_common_identifiers(self):
        text = "메일 test@example.com, 휴대폰 010-1234-5678, 계좌번호 123-456-789012"
        masked = mask_pii(text)
        self.assertNotIn("test@example.com", masked)
        self.assertNotIn("010-1234-5678", masked)
        self.assertNotIn("123-456-789012", masked)


class ChunkerTests(unittest.TestCase):
    def test_preserves_acl_and_deterministic_id(self):
        text = "# 제목\n\n첫 문장입니다. 둘째 문장입니다.\n\n" + ("긴내용 " * 300)
        meta = {"acl_users": "U1", "acl_channels": "C1", "source_path": "a/doc.md"}
        first = chunk_markdown(text, "a/doc.md", max_chars=120, overlap_chars=20, base_metadata=meta)
        second = chunk_markdown(text, "a/doc.md", max_chars=120, overlap_chars=20, base_metadata=meta)
        self.assertGreater(len(first), 1)
        self.assertEqual([x["id"] for x in first], [x["id"] for x in second])
        self.assertTrue(all(x["metadata"]["acl_users"] == "U1" for x in first))
        self.assertTrue(all(len(x["text"]) <= 120 for x in first))


class AclTests(unittest.TestCase):
    def test_later_rule_overrides_defaults(self):
        policy = {
            "defaults": {"users": ["*"], "channels": ["*"], "sensitivity": "internal"},
            "rules": [
                {"pattern": "finance/**", "users": ["U1"], "channels": ["C1"]},
                {"pattern": "finance/payroll.md", "users": ["U2"]},
            ],
        }
        result = resolve_acl(policy, "finance/payroll.md")
        self.assertEqual(result["acl_users"], "U2")
        self.assertEqual(result["acl_channels"], "C1")

    def test_domain_defaults_to_public_and_rule_can_override(self):
        policy = {
            "defaults": {"users": ["*"], "channels": ["*"]},
            "rules": [{"pattern": "finance/**", "domain": "finance"}],
        }
        self.assertEqual(resolve_acl(policy, "general/readme.md")["domain"], "public")
        self.assertEqual(resolve_acl(policy, "finance/payroll.md")["domain"], "finance")

    def test_document_acl_requires_both_dimensions(self):
        meta = {"acl_users": "U1,U2", "acl_channels": "C1"}
        self.assertTrue(access.document_access_allowed(meta, "U1", "C1"))
        self.assertFalse(access.document_access_allowed(meta, "U1", "C2"))
        self.assertTrue(access.document_access_allowed(meta, "U9", "C9", admin=True))

    def test_slack_allowlist(self):
        fake = SimpleNamespace(
            admin_user_ids=("ADMIN",),
            access_control_mode="allowlist",
            allowed_user_ids=("U1",),
            allowed_channel_ids=("C1",),
            log_id_mode="hash",
            log_hash_salt="salt",
        )
        with patch.object(access, "config", fake):
            self.assertTrue(access.slack_access_allowed("U1", "C1", is_dm=False))
            self.assertFalse(access.slack_access_allowed("U1", "C2", is_dm=False))
            self.assertTrue(access.slack_access_allowed("U1", "D1", is_dm=True))
            self.assertTrue(access.slack_access_allowed("ADMIN", "C9", is_dm=False))


class ConfigValidationTests(unittest.TestCase):
    def test_default_placeholder_log_salt_is_rejected(self):
        fake = replace(
            config_module.config,
            access_control_mode="allow_all",
            log_id_mode="hash",
            log_hash_salt="change-me",
        )
        with patch.object(config_module, "config", fake):
            errors = config_module.validate_config(require_slack=False)
        self.assertTrue(any("LOG_HASH_SALT" in error for error in errors))

    def test_unique_log_salt_passes_validation(self):
        fake = replace(
            config_module.config,
            access_control_mode="allow_all",
            log_id_mode="hash",
            log_hash_salt="a-unique-random-salt-2026",
        )
        with patch.object(config_module, "config", fake):
            errors = config_module.validate_config(require_slack=False)
        self.assertFalse(any("LOG_HASH_SALT" in error for error in errors))


class IndexPointerTests(unittest.TestCase):
    def test_atomic_manifest_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = SimpleNamespace(chroma_path=tmp, collection_name="docs", index_keep_versions=3)
            with patch.object(index_manager, "config", fake):
                manifest = index_manager.activate_index(
                    "docs__v20260101T000000Z_deadbeef",
                    chunk_count=12,
                    embedding_model="bge-m3",
                    source_fingerprint="abc",
                    validation={"probe_status": "passed"},
                )
                loaded = index_manager.read_active_manifest()
                self.assertEqual(loaded["collection"], manifest["collection"])
                self.assertEqual(loaded["chunk_count"], 12)
                raw = json.loads((Path(tmp) / "active_index.json").read_text(encoding="utf-8"))
                self.assertEqual(raw["source_fingerprint"], "abc")

    def test_domain_scoped_manifest_is_independent_of_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = SimpleNamespace(chroma_path=tmp, collection_name="docs", index_keep_versions=3)
            with patch.object(index_manager, "config", fake):
                index_manager.activate_index(
                    "docs__dom_finance__v20260101T000000Z_deadbeef",
                    chunk_count=5,
                    embedding_model="bge-m3",
                    source_fingerprint="fin",
                    domain="finance",
                )
                finance_manifest = index_manager.read_active_manifest("finance")
                default_manifest = index_manager.read_active_manifest()
                self.assertEqual(
                    finance_manifest["collection"], "docs__dom_finance__v20260101T000000Z_deadbeef"
                )
                self.assertTrue(default_manifest.get("legacy"))
                self.assertNotEqual(finance_manifest["collection"], default_manifest["collection"])


if __name__ == "__main__":
    unittest.main()
