from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import config as config_module
from src.security import domains


class DomainPolicyTests(unittest.TestCase):
    def _with_policy_file(self, tmp: str, content: str | None):
        path = Path(tmp) / "security-domains.json"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        fake = replace(config_module.config, security_domain_policy_file=str(path))
        return patch.object(domains, "config", fake)

    def test_missing_policy_file_defaults_to_public_wildcard(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_policy_file(tmp, None):
            policy = domains.load_domain_policy()
        self.assertEqual(domains.known_domains(policy), (domains.DEFAULT_DOMAIN,))

    def test_malformed_policy_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_policy_file(tmp, "{not json"):
            with self.assertRaises(ValueError):
                domains.load_domain_policy()

    def test_policy_without_domains_object_raises(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_policy_file(tmp, "{}"):
            with self.assertRaises(ValueError):
                domains.load_domain_policy()

    def test_admin_gets_all_known_domains(self):
        content = (
            '{"domains": {"public": {"users": ["*"], "channels": ["*"]}, '
            '"finance": {"users": ["U1"], "channels": ["C1"]}}}'
        )
        with tempfile.TemporaryDirectory() as tmp, self._with_policy_file(tmp, content):
            allowed = domains.allowed_domains("ANYONE", "ANY", admin=True)
        self.assertEqual(allowed, {"public", "finance"})

    def test_regular_user_only_gets_matching_domains(self):
        content = (
            '{"domains": {"public": {"users": ["*"], "channels": ["*"]}, '
            '"finance": {"users": ["U1"], "channels": ["C1"]}}}'
        )
        with tempfile.TemporaryDirectory() as tmp, self._with_policy_file(tmp, content):
            allowed_matching = domains.allowed_domains("U1", "C1", admin=False)
            allowed_public_only = domains.allowed_domains("U2", "C2", admin=False)
        self.assertEqual(allowed_matching, {"public", "finance"})
        self.assertEqual(allowed_public_only, {"public"})


if __name__ == "__main__":
    unittest.main()
