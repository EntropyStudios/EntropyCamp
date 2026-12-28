"""Read CCDT's dated session events, independently of browser and reminder polls."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

from claude_sessions import LOCAL_COMMAND, SESSION, timestamp
from task_sync import write_json_atomic

PREFIX = "ccdt-"


def is_ccdt(identifier):
    return isinstance(identifier, str) and identifier.startswith(PREFIX)


def _close_unconfirmed(turn):
    if turn and turn["status"] == "inProgress":
        last = turn["items"][-1]
        turn["status"] = "unconfirmed"
        if last["phase"] == "commentary":
            last["phase"] = "unconfirmed"


def _parse(session, events):
    """One terminal run may contain many user turns, each with many text/tool events."""
    turns = []
    prompts = {}
    current = current_run = None
    model, effort = session.get("model"), session.get("effort")
    last_text_id = None
    for event in events:
        p = event["payload"]
        kind, run = p["type"], event["runId"]
        when = timestamp(event["createdAt"])
        if when is None:
            raise ValueError("CCDT event missing time")
        mid = p.get("messageId")
        if kind == "native.session":
            model, effort = p.get("model") or model, p.get("effort") or effort
            continue
        if kind == "message.delivery" and p.get("status") in ("withdrawn", "not_sent"):
            if mid in prompts:
                prompts[mid].update(status="interrupted", completedAt=None)
            continue
        if kind == "message.user":
            text = p.get("text", "").strip()
            if not mid or mid in prompts or not text or LOCAL_COMMAND.match(text):
                continue
            if text.startswith("[Request interrupted by user"):
                if current and current["status"] == "inProgress":
                    current["status"] = "interrupted"
                continue
            _close_unconfirmed(current)
            current = {"id": mid, "startedAt": when, "completedAt": None, "status": "inProgress",
                       "items": [{"role": "user", "phase": "user", "text": text, "timestamp": when}]}
            turns.append(current)
            prompts[mid] = current
            current_run = run
            last_text_id = None
            continue
        if not current or current_run != run:
            continue
        items = current["items"]
        # A transient idle can be followed by more output from the same
        # prompt. Keep its ID and retain the earlier text as progress.
        if current["status"] == "completed" and kind in ("tool.requested", "text.delta"):
            current.update(status="inProgress", completedAt=None)
            items[-1]["phase"] = "commentary"
        if current["status"] != "inProgress":
            continue
        if kind == "text.delta" and p.get("text"):
            if mid and mid == last_text_id and items[-1]["phase"] == "commentary":
                items[-1]["text"] += p["text"]
                items[-1]["timestamp"] = when
            else:
                items.append({"role": "assistant", "phase": "commentary", "text": p["text"], "timestamp": when})
            last_text_id = mid
        elif kind == "tool.requested":
            items.append({"role": "assistant", "phase": "tool", "timestamp": when,
                          "text": "调用工具：" + (p.get("name") or "Tool")})
        elif kind == "run.error" or (kind == "run.status" and p.get("status") in ("failed", "cancelled")):
            current["status"] = "interrupted" if p.get("status") == "cancelled" else "failed"
        elif kind == "run.status" and (p.get("status") == "completed" or
                                       (p.get("surface") == "terminal" and p.get("activity") == "idle")):
            # Merely attaching/closing a terminal, an approval, or a tool result
            # isn't a reply. Only the last public answer can finish a turn.
            if items[-1]["phase"] == "commentary" and items[-1]["text"].strip():
                items[-1]["phase"] = "final_answer"
                current.update(status="completed", completedAt=max(when, items[-1]["timestamp"]))

    run = session.get("activeRun") or {}
    waiting = run.get("activity") == "waiting" or run.get("status") == "awaiting_approval"
    active = waiting or (run.get("activity") == "working" if run.get("surface") == "terminal"
                         else run.get("status") == "running")
    pending = current if current and current["status"] == "inProgress" else None
    if pending and not active:
        _close_unconfirmed(pending)
    completed = sorted(((t["id"], t["completedAt"]) for t in turns if t["completedAt"] is not None),
                       key=lambda pair: pair[1])
    turn_id, completed_at = completed[-1] if completed else (None, None)
    return {
        "id": PREFIX + session["id"], "name": session.get("title") or "CCDT 对话",
        "hostId": "local", "provider": "claude", "sourceLabel": "Claude Code · CCDT",
        "exists": True, "cwd": session.get("projectPath") or "", "preview": "",
        "model": model or "", "reasoningEffort": effort or "",
        "status": "active" if active else "idle", "phase": "reasoning" if active else "idle",
        "phaseLabel": "等待确认" if waiting else "处理中" if active else "保持关注",
        "activityStartedAt": pending["startedAt"] if active and pending else None, "toolKind": "",
        "updatedAt": timestamp(session.get("updatedAt")), "latestCompletedTurnId": turn_id,
        "latestCompletedAt": completed_at, "completedTurns": completed, "turns": turns,
    }


class CCDTSessions:
    def __init__(self, command="ccdt"):
        self.command = command
        self.started_at = time.time()
        self._rows = {}
        self._pages = {}
        self._online = set()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._worker = self._process = self._directory = None

    def ingest(self, batch):
        """Publish a complete snapshot atomically. Only the reader thread writes."""
        sid = batch["session"]["id"]
        if not SESSION.fullmatch(sid):
            raise ValueError("Invalid CCDT session")
        old = self._pages.get(sid)
        after = batch["after"]
        if after and (not old or after != old["lastSequence"]):
            raise ValueError("CCDT history cursor mismatch")
        if (old and batch["lastSequence"] == old["lastSequence"] and batch["session"] == old["session"]
                and not batch["events"] and after == old["lastSequence"]):
            with self._lock:
                self._online.add(sid)
            return
        events = (old["events"] if after else []) + batch["events"]
        row = _parse(batch["session"], events)
        page = {**batch, "after": 0, "events": events}
        if self._directory:
            write_json_atomic(self._directory / (sid + ".json"), page)
        with self._lock:
            self._pages[sid] = page
            self._rows[row["id"]] = row
            self._online.add(sid)

    def _status(self, row, *, background=False):
        value = {k: v for k, v in row.items() if k not in ("turns", "completedTurns")}
        if row["id"][len(PREFIX):] not in self._online:
            value.update(status="unknown", phase="idle", phaseLabel="状态待确认", activityStartedAt=None)
        if background:
            value.update(completedTurns=row["completedTurns"], notifySince=self.started_at)
        return value

    def list_threads(self, limit=200):
        with self._lock:
            rows = sorted(self._rows.values(), key=lambda r: r["updatedAt"] or 0, reverse=True)
            return [self._status(row) for row in rows[:limit]]

    def thread_statuses(self, identifiers, *, background=True):
        with self._lock:
            return [self._status(self._rows[i], background=background) for i in identifiers if i in self._rows]

    def work_logs(self, identifiers, since=None, until=None, include_process=True):
        with self._lock:
            rows = {i: self._rows.get(i) for i in identifiers}
        logs = []
        for identifier, row in rows.items():
            log = {"id": identifier, "hostId": "local", "provider": "claude",
                   "name": row["name"] if row else "CCDT 对话", "turns": []}
            logs.append(log)
            if not row:
                log["error"] = "CCDT 历史尚未读取成功"
                continue
            for turn in row["turns"]:
                end = turn["completedAt"] or turn["items"][-1]["timestamp"]
                if since is not None and end < since or until is not None and turn["startedAt"] > until:
                    continue
                value = copy.deepcopy(turn)
                value["items"] = [item for item in value["items"]
                                  if (include_process or item["phase"] in ("user", "final_answer", "unconfirmed"))
                                  and (until is None or item["timestamp"] <= until)]
                if until is not None and end > until:
                    value.update(status="inProgress", completedAt=None)
                    for item in value["items"]:
                        if item["phase"] == "final_answer":
                            item["phase"] = "commentary"
                log["turns"].append(value)
        return logs

    def start(self, directory):
        self._directory = Path(directory) / "ccdt"
        for path in self._directory.glob("*.json"):
            if path.is_symlink() or not SESSION.fullmatch(path.stem):
                continue
            try:
                page = json.loads(path.read_text(encoding="utf-8"))
                if (page["session"]["id"] != path.stem or not isinstance(page["lastSequence"], int)
                        or (page["lastSequence"] and not timestamp(page.get("lastCreatedAt")))):
                    continue
                row = _parse(page["session"], page["events"])
                self._pages[path.stem] = page
                self._rows[row["id"]] = row
            except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError):
                continue  # Refetch corrupt cache entries from sequence zero.
        executable = shutil.which(self.command) or Path.home() / ".local/bin" / self.command
        bundle = Path(executable).resolve().parent.parent
        if not (bundle / "ccdt.mjs").is_file() or not (bundle / "node").is_file():
            return
        command = [bundle / "node", "--import", Path(__file__).resolve().with_name("ccdt_events.mjs"),
                   bundle / "ccdt.mjs", "sessions", "--all", "--json"]
        self._worker = threading.Thread(target=self._watch, args=(command,), daemon=True, name="ccdt-events")
        self._worker.start()

    def _watch(self, command):
        backoff = 2
        while not self._stop.is_set():
            cursors = {sid: {"sequence": p["lastSequence"], "at": p.get("lastCreatedAt")}
                       for sid, p in self._pages.items()}
            try:
                with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL) as process:
                    self._process = process
                    try:
                        process.stdin.write(json.dumps(cursors).encode())
                        process.stdin.close()
                        for line in process.stdout:
                            if self._stop.is_set():
                                break
                            self.ingest(json.loads(line))
                            backoff = 2
                    finally:
                        process.terminate()
            except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
                pass
            finally:
                with self._lock:
                    self._online.clear()
                self._process = None
            if not self._stop.is_set():
                print(f"CCDT 会话流已断开，{backoff} 秒后重连；保留已读取的记录", flush=True)
                self._stop.wait(backoff)
                backoff = min(120, backoff * 2)

    def close(self):
        self._stop.set()
        process = self._process
        if process:
            process.terminate()
        if self._worker:
            self._worker.join(timeout=3)
