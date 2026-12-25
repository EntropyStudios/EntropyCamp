import json
import unittest
from unittest.mock import patch

from ccdt_sessions import CCDTSessions, PREFIX


class CCDTSessionsTests(unittest.TestCase):
    def setUp(self):
        self.client = CCDTSessions()
        self.row = {"session_id": "123", "title": "远程 Claude", "project": "/project",
                    "device": "desktop", "state": "idle", "updated_at": "2026-12-25T04:00:00Z"}
        self.client._sessions = [self.row]
        self.client._scanned_at = 10**9

    def test_discovery_prefixes_and_does_not_expose_credentials(self):
        result = self.client.list_threads()
        self.assertEqual(result[0]["id"], PREFIX + "123")
        self.assertEqual(result[0]["provider"], "claude")
        self.assertNotIn("token", json.dumps(result))

    def test_status_maps_running_state(self):
        with patch.object(self.client, "_run_json", return_value={"state": "running"}):
            status = self.client.thread_statuses([PREFIX + "123"])[0]
        self.assertEqual(status["status"], "active")

    def test_attached_terminal_with_latest_tool_is_active(self):
        with patch.object(self.client, "_run_json", return_value={"state": "terminal", "last": {"tool": "Bash"}}):
            status = self.client.thread_statuses([PREFIX + "123"])[0]
        self.assertEqual(status["status"], "active")

    def test_logs_are_available_for_report_window(self):
        events = [{"type": "user", "text": "昨天的任务"}, {"type": "tool", "name": "Bash"},
                  {"type": "assistant", "text": "已完成"}]
        with patch.object(self.client, "_run_json", return_value=events):
            logs = self.client.work_logs([PREFIX + "123"], since=1798000000, until=1799000000)
        self.assertEqual(logs[0]["turns"][0]["status"], "completed")
        self.assertIn("已完成", json.dumps(logs, ensure_ascii=False))

    def test_old_session_is_excluded_from_window(self):
        with patch.object(self.client, "_run_json", return_value=[]):
            self.assertEqual(self.client.work_logs([PREFIX + "123"], since=1799000000, until=None), [])
