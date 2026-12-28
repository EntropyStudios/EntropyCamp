import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from ccdt_sessions import CCDTSessions, PREFIX
from ai_discovery import AIDiscovery
from background_events import BackgroundEventMonitor
from state_store import BusinessStateStore, CARDS, SESSION


class CCDTCompletionTests(unittest.TestCase):
    sid = "12345678-1234-1234-1234-123456789abc"
    thread = PREFIX + sid
    now = 1800000000

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.reader = CCDTSessions()
        self.store = BusinessStateStore(self.path)
        self.store.initialize({SESSION: {"active": True, "startedAt": self.now * 1000,
                              "countsByCardId": {}, "countedTurnIdsByCardId": {}}})
        self.notify = Mock()
        self.reader.started_at = self.now
        self.monitor = BackgroundEventMonitor(
            store=self.store, notifier=self.notify, clock=lambda: self.now + 60,
            status_provider=lambda refs: self.reader.thread_statuses([ref["id"] for ref in refs]))
        self.monitor.discovery = AIDiscovery(self.reader.list_threads, interval=0)
        self.seq = 0

    def feed(self, *rows, activity="idle"):
        events = []
        for second, kind, fields in rows:
            self.seq += 1
            stamp = datetime.fromtimestamp(self.now + second, timezone.utc).isoformat()
            events.append({"sequence": self.seq, "createdAt": stamp, "runId": "one-terminal",
                           "payload": {"type": kind, **fields}})
        self.reader.ingest({"session": {"id": self.sid, "title": "CCDT", "updatedAt": stamp,
                            "activeRun": {"surface": "terminal", "activity": activity, "status": "running"}},
                            "events": events, "after": self.seq - len(events),
                            "lastSequence": self.seq, "lastCreatedAt": stamp})

    def turn(self, start, mid):
        self.feed((start, "message.user", {"messageId": mid, "text": "same prompt"}),
                  (start + 1, "text.delta", {"messageId": "reply-" + mid, "text": "Done"}),
                  (start + 2, "run.status", {"surface": "terminal", "status": "running", "activity": "idle"}))

    def poll(self):
        self.monitor.run_once()
        data = self.store.snapshot()["data"]
        card, = data[CARDS]
        return card, data[SESSION]["countsByCardId"].get(card["id"], 0)

    def test_turn_finishing_before_first_discovery_is_not_a_baseline(self):
        self.store.mutate(CARDS, lambda _: [{"id": "c", "codexThreadId": self.thread, "codexArmed": False}])
        status = {"id": self.thread, "status": "idle", "latestCompletedTurnId": "first",
                  "latestCompletedAt": self.now + 4, "completedTurns": [("first", self.now + 4)]}
        self.monitor.status_provider = lambda _: [status]
        self.monitor.discovery = None
        card, count = self.poll()
        self.assertEqual((card.get("codexDue"), count), (True, 1))

    def test_first_terminal_completion_is_unread_once_until_acknowledged(self):
        self.feed((1, "message.user", {"messageId": "u1", "text": "Go"}),
                  (2, "text.delta", {"messageId": "p", "text": "Looking"}),
                  (3, "tool.requested", {"name": "Bash"}), activity="working")
        card, count = self.poll()
        self.assertEqual((card["codexStatus"], card["codexDue"], count), ("active", False, 0))
        self.feed((4, "text.delta", {"messageId": "a", "text": "Done"}), activity="working")
        self.assertFalse(self.poll()[0]["codexDue"])
        self.feed((5, "run.status", {"surface": "terminal", "status": "running", "activity": "idle"}))
        self.poll()
        card, count = self.poll()
        self.assertEqual((card["codexDue"], count, self.notify.enqueue.call_count), (True, 1, 1))
        self.assertEqual(card["codexLatestCompletedAt"], self.now + 5)
        self.store.mutate(CARDS, lambda cards: [dict(cards[0], codexDue=False,
                          codexLastSeenTurnId=card["codexLatestTurnId"])])
        self.assertFalse(self.poll()[0]["codexDue"])
        self.turn(7, "u2")
        self.turn(10, "u3")
        card, count = self.poll()
        self.assertEqual((card["codexDue"], count), (True, 3))

    def test_shift_recovery_counts_only_confirmed_replies_and_skips_old_notifications(self):
        self.turn(-100, "yesterday")
        self.turn(2, "today")
        self.reader.started_at = self.now + 10
        self.feed((11, "message.user", {"messageId": "cancelled", "text": "Never mind"}),
                  (12, "text.delta", {"messageId": "partial", "text": "Partial"}),
                  (13, "run.status", {"status": "cancelled"}))
        card, count = self.poll()
        self.assertEqual((card["codexLatestCompletedAt"], count), (self.now + 4, 1))
        self.notify.enqueue.assert_not_called()
        self.store.mutate(SESSION, lambda s: dict(s, active=False))
        self.turn(15, "off-duty")
        card, count = self.poll()
        self.assertEqual((card["codexDue"], count), (False, 1))
        self.notify.enqueue.assert_not_called()

    def test_history_uses_actual_turns_and_does_not_leak_later_messages(self):
        self.turn(-100, "yesterday")
        self.feed((1, "message.user", {"messageId": "u", "text": "Go"}),
                  (2, "text.delta", {"messageId": "p", "text": "Progress"}),
                  (3, "tool.requested", {"name": "Bash"}),
                  (4, "text.delta", {"messageId": "a", "text": "Result "}),
                  (5, "text.delta", {"messageId": "a", "text": "here"}),
                  (6, "run.status", {"status": "completed"}))
        log = self.reader.work_logs([self.thread], self.now, self.now + 8, False)[0]
        turn, = log["turns"]
        self.assertEqual([item["text"] for item in turn["items"]], ["Go", "Result here"])
        self.assertEqual(turn["id"], self.reader.thread_statuses([self.thread])[0]["latestCompletedTurnId"])
        old = self.reader.work_logs([self.thread], self.now - 101, self.now - 50)[0]
        self.assertEqual(old["turns"][0]["completedAt"], self.now - 98)
        self.assertEqual(self.reader.work_logs([self.thread], self.now + 9)[0]["turns"], [])
        early = self.reader.work_logs([self.thread], self.now, self.now + 3)[0]
        self.assertNotIn("Result", json.dumps(early))
        self.assertIsNone(early["turns"][0]["completedAt"])


    def test_tool_idle_does_not_lose_late_answer_or_invent_a_completion(self):
        self.feed((1, "message.user", {"messageId": "prompt", "text": "test"}),
                  (2, "tool.requested", {"name": "Bash"}),
                  (3, "run.status", {"surface": "terminal", "status": "running", "activity": "idle"}))
        self.assertEqual(self.poll()[1], 0)
        self.feed((4, "text.delta", {"messageId": "p", "text": "Checking"}),
                  (5, "tool.requested", {"name": "Bash"}), activity="waiting")
        self.assertEqual(self.poll()[0]["codexPhaseLabel"], "等待确认")
        self.feed((6, "text.delta", {"messageId": "f", "text": "Done"}),
                  (7, "run.status", {"surface": "terminal", "status": "running", "activity": "idle"}),
                  (20, "run.status", {"surface": "terminal", "status": "completed"}))
        card, count = self.poll()
        self.assertEqual((card["codexLatestCompletedAt"], count), (self.now + 7, 1))
        self.assertEqual(self.reader.work_logs([self.thread])[0]["turns"][0]["items"][-1]["text"], "Done")

    def test_missing_stop_preserves_public_text_but_interruption_does_not_count(self):
        self.feed((1, "message.user", {"messageId": "u1", "text": "old"}),
                  (2, "text.delta", {"messageId": "a1", "text": "recoverable"}),
                  (3, "message.user", {"messageId": "u2", "text": "two"}),
                  (4, "text.delta", {"messageId": "a2", "text": "partial"}),
                  (5, "message.user", {"messageId": "stop", "text": "[Request interrupted by user]"}),
                  (6, "run.status", {"surface": "terminal", "status": "running", "activity": "idle"}))
        a, b = self.reader.work_logs([self.thread], include_process=False)[0]["turns"]
        self.assertEqual((a["status"], a["items"][-1]["text"]), ("unconfirmed", "recoverable"))
        self.assertEqual(b["status"], "interrupted")
        self.assertEqual(self.poll()[1], 0)

    def test_private_cache_and_resume_do_not_duplicate_or_reopen_read_card(self):
        self.reader._directory = self.path / "ccdt"
        self.turn(1, "first")
        card, _ = self.poll()
        self.store.mutate(CARDS, lambda _: [dict(card, codexDue=False, codexLastSeenTurnId="first")])
        cached = self.reader._pages[self.sid]
        self.reader = CCDTSessions(str(self.path / "missing" / "bin" / "ccdt"))
        self.reader.start(self.path)
        self.assertEqual((self.path / "ccdt" / (self.sid + ".json")).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.reader.list_threads()[0]["status"], "unknown")
        self.reader.ingest(cached)
        self.assertEqual(self.poll()[1], 1)
        self.assertFalse(self.poll()[0]["codexDue"])
        self.assertEqual(self.notify.enqueue.call_count, 1)
        self.turn(10, "second")
        self.assertEqual(self.poll()[1], 2)

    def test_task_sync_and_status_api_route_ccdt_as_claude_without_exporting_internal_data(self):
        import run
        self.turn(-100, "yesterday")
        self.turn(1, "today")
        threads = self.reader.list_threads()
        with patch.object(run, "CCDT_SESSIONS", self.reader), patch.object(run, "discover_local_ai_threads", return_value=threads):
            status, = run.codex_statuses([self.thread])
            self.assertNotIn("completedTurns", status)
            self.assertNotIn("turns", status)
            start, end = (self.now - 105) * 1000, (self.now - 95) * 1000
            result = run.task_sync_candidates(start, end)
            self.assertEqual(result["managerThreads"], [])
            log, = run._read_task_sync_window(result["threads"], start, end)
            self.assertEqual(log["provider"], "claude")
            self.assertEqual([t["id"] for t in log["turns"]], ["yesterday"])

    def test_report_does_not_drop_new_ccdt_references_after_the_status_batch_limit(self):
        import run
        from urllib.parse import urlencode, urlparse
        self.turn(1, "answer")
        ids = ["thread-" + str(index) for index in range(50)] + [self.thread]
        parsed = urlparse("/api/codex/work-log?" + urlencode({"id": ids}, doseq=True))
        handler = object.__new__(run.ReminderHandler)
        handler._json_response = Mock()
        with patch.object(run, "CCDT_SESSIONS", self.reader), patch.object(run.CODEX_WORK_LOGS, "work_logs", return_value=[]):
            handler._codex_work_log(parsed)
        self.assertEqual([r["id"] for r in handler._json_response.call_args.args[0]["threads"]], [self.thread])

    def test_cli_bridge_paginates_redacts_and_resumes_without_replaying_the_prompt(self):
        # Use the same isolated Node process as production, without real login
        # data or a network connection. Simulate the CLI's split history pages.
        cli = self.path / "ccdt.mjs"
        cli.write_text(r'''
import {EventEmitter} from "node:events";
const command = "sessions", values = {json:true};
const id = "12345678-1234-1234-1234-123456789abc";
const service = new EventEmitter();
const session = {id, title:"test", updatedAt:"2026-12-25T04:00:00Z", token:"private"};
service.sessions = new Map([[id,session]]);
service.close = () => {};
service.send = ({type, requestId, beforeSequence, afterSequence}) => {
  if (type === "session.history.next") return;
  const earlier = type === "session.history" && beforeSequence === 4;
  const all = [{type:"message.user", messageId:"user", text:"task"},
    {type:"thinking.delta", text:"private"}, {type:"tool.requested", name:"Bash", input:"private"},
    {type:"tool.result", output:"private"}, {type:"text.delta", messageId:"a", text:"answer"},
    {type:"run.status", status:"completed"}];
  const start = earlier ? 0 : afterSequence || 3;
  const end = earlier ? 3 : 6;
  const events = all.map((payload,i)=>({sequence:i+1, sessionId:id, runId:"r",
    createdAt:"2026-12-25T04:00:0"+i+"Z", payload})).slice(start,end);
  const response = {type:"session.snapshot", requestId, session, mode:earlier?"prepend":afterSequence?"append":"replace",
    events, lastSequence:end, hasEarlier:!earlier&&!afterSequence};
  if (earlier) {
    const body=JSON.stringify([response]);
    for (const [data,last] of [[body.slice(0,100),false],[body.slice(100),true]]) {
      service.emit("message",{type:"session.history.part",requestId,data,last});
    }
  } else service.emit("message",response);
  service.ended=true;
};
async function list() {
  if (command === "sessions" && values.json) { throw Error("missing reader"); }
}
await list();
''')
        bridge = Path(__file__).with_name("ccdt_events.mjs").resolve()
        def fetch(cursors):
            result = subprocess.run(["node", "--import", bridge, cli, "sessions", "--all", "--json"],
                                    input=json.dumps(cursors), capture_output=True, text=True, timeout=8)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private", result.stdout)
            return json.loads(result.stdout)
        batch = fetch({})
        self.assertEqual([e["sequence"] for e in batch["events"]], [1, 3, 4, 5, 6])
        self.reader.ingest(batch)
        self.assertEqual(self.reader.list_threads()[0]["latestCompletedTurnId"], "user")
        delta = fetch({self.sid: {"sequence": 5, "at": "2026-12-25T04:00:04Z"}})
        self.assertEqual([e["sequence"] for e in delta["events"]], [6])
