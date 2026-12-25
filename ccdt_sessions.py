"""Read CC Desk Tunnel (ccdt) Claude sessions through its local CLI.

ccdt keeps transcripts on its server. The installed CLI is the supported local
read-only boundary, so credentials never enter EntropyCamp.
"""
from __future__ import annotations

import json
import subprocess
import time
from typing import Any

PREFIX = "ccdt-"
ACTIVE = {"running", "background", "awaiting_approval", "awaiting_answer", "awaiting_terminal"}


def is_ccdt(identifier: Any) -> bool:
    return isinstance(identifier, str) and identifier.startswith(PREFIX)


class CCDTSessions:
    def __init__(self, command: str = "ccdt"):
        self.command = command
        self._sessions: list[dict[str, Any]] = []
        self._scanned_at = 0.0
        self._logs: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def _run_json(self, args: list[str], timeout: float = 20) -> Any:
        result = subprocess.run([self.command, *args], capture_output=True, text=True,
                                timeout=timeout, check=False)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or "ccdt 请求失败").strip()[-500:])
        return json.loads(result.stdout or "null")

    def _scan(self) -> list[dict[str, Any]]:
        if time.monotonic() - self._scanned_at < 10:
            return self._sessions
        try:
            rows = self._run_json(["sessions", "--all", "--json"], timeout=20)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            return self._sessions
        self._sessions = [row for row in rows if isinstance(row, dict) and row.get("session_id")]
        self._scanned_at = time.monotonic()
        return self._sessions

    @staticmethod
    def _id(row: dict[str, Any]) -> str:
        return PREFIX + str(row["session_id"])

    @staticmethod
    def _timestamp(value: Any) -> float | None:
        if not isinstance(value, str):
            return None
        try:
            from datetime import datetime
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None

    def list_threads(self, limit=200) -> list[dict[str, Any]]:
        rows = []
        for row in self._scan():
            updated = self._timestamp(row.get("updated_at"))
            rows.append({"id": self._id(row), "name": row.get("title") or "CCDT Claude 对话",
                         "preview": "", "provider": "claude", "hostId": "local",
                         "sourceLabel": "Claude Code · CCDT", "exists": True,
                         "status": "idle", "model": "", "reasoningEffort": "", "cwd": row.get("project") or "",
                         "phase": "idle", "phaseLabel": "保持关注", "activityStartedAt": None,
                         "toolKind": "", "updatedAt": updated, "latestCompletedTurnId": None,
                         "latestCompletedAt": updated, "ccdtState": row.get("state") or ""})
        return rows[:limit]

    def _status(self, row: dict[str, Any]) -> dict[str, Any]:
        identifier = self._id(row)
        try:
            detail = self._run_json(["status", row["session_id"], "--json"], timeout=20)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            detail = row
        state = str(detail.get("state") or row.get("state") or "idle")
        last = detail.get("last") if isinstance(detail.get("last"), dict) else {}
        # `sessions --json` uses `terminal` for an attached terminal whether a
        # turn is running or idle. A latest tool event means Claude is still in
        # that turn; a latest text/reply means the turn has returned.
        active = state in ACTIVE or (state == "terminal" and bool(last.get("tool")))
        updated = self._timestamp(row.get("updated_at"))
        return {"id": identifier, "name": row.get("title") or "CCDT Claude 对话", "provider": "claude",
                "sourceLabel": "Claude Code · CCDT", "hostId": "local", "exists": True,
                "status": "active" if active else "idle", "phase": "reasoning" if active else "idle",
                "phaseLabel": "处理中" if active else "保持关注", "activityStartedAt": updated if active else None,
                "toolKind": "", "updatedAt": updated, "latestCompletedTurnId": None,
                "latestCompletedAt": None if active else updated, "cwd": row.get("project") or "", "ccdtState": state}

    def thread_statuses(self, identifiers):
        wanted = set(identifiers)
        return [self._status(row) for row in self._scan() if self._id(row) in wanted]

    def work_logs(self, identifiers, since=None, until=None, include_process=True):
        result = []
        by_id = {self._id(row): row for row in self._scan()}
        for identifier in identifiers:
            row = by_id.get(identifier)
            if not row:
                continue
            updated = self._timestamp(row.get("updated_at")) or time.time()
            if since is not None and updated < since:
                continue
            if until is not None and updated > until:
                continue
            sid = row["session_id"]
            try:
                events = self._run_json(["logs", sid, "--last", "100", "--json"], timeout=30)
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
                events = []
            items = []
            for event in events if isinstance(events, list) else []:
                kind = event.get("type") if isinstance(event, dict) else ""
                if kind == "assistant" and event.get("text"):
                    items.append({"role": "assistant", "phase": "final_answer", "text": str(event["text"]), "timestamp": updated})
                elif kind == "user" and event.get("text"):
                    items.append({"role": "user", "phase": "user", "text": str(event["text"]), "timestamp": updated})
                elif include_process and kind == "tool":
                    items.append({"role": "assistant", "phase": "tool", "text": "调用工具：" + str(event.get("name") or "Tool"), "timestamp": updated})
            if items:
                result.append({"id": identifier, "name": row.get("title") or "CCDT Claude 对话", "hostId": "local",
                              "provider": "claude", "turns": [{"id": identifier + ":latest", "startedAt": updated,
                              "completedAt": updated, "status": "completed", "items": items}]})
        return result
