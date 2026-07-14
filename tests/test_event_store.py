from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import config as config_module
from src.slack import event_store


class EventStoreTests(unittest.TestCase):
    def _with_store(self, tmp: str):
        fake = replace(config_module.config, event_store_path=str(Path(tmp) / "events.db"))
        return patch.object(event_store, "config", fake)

    def test_first_seen_is_not_duplicate_second_is(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_store(tmp):
            self.assertFalse(event_store.is_duplicate("evt-1"))
            self.assertTrue(event_store.is_duplicate("evt-1"))
            self.assertFalse(event_store.is_duplicate("evt-2"))

    def test_empty_key_is_never_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_store(tmp):
            self.assertFalse(event_store.is_duplicate(None))
            self.assertFalse(event_store.is_duplicate(""))

    def test_survives_reconnect_process_restart_simulation(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_store(tmp):
            event_store.is_duplicate("evt-restart")
            # 새 연결(프로세스 재시작 시뮬레이션)에서도 동일 이벤트는 중복으로 판정돼야 한다.
            self.assertTrue(event_store.is_duplicate("evt-restart"))

    def test_cleanup_removes_only_old_rows(self):
        with tempfile.TemporaryDirectory() as tmp, self._with_store(tmp):
            event_store.is_duplicate("fresh")
            conn = event_store._connect()
            conn.execute(
                "UPDATE seen_events SET received_at = '2000-01-01T00:00:00Z' WHERE event_id = 'fresh'"
            )
            conn.execute(
                "INSERT INTO seen_events (event_id, received_at) VALUES ('recent', ?)",
                (event_store._now(),),
            )
            conn.close()
            removed = event_store.cleanup_older_than(7)
            self.assertEqual(removed, 1)
            self.assertTrue(event_store.is_duplicate("recent"))  # 정리 대상이 아니므로 여전히 존재
            self.assertFalse(event_store.is_duplicate("fresh"))  # 정리되어 사라졌으므로 새 이벤트 취급


if __name__ == "__main__":
    unittest.main()
