"""Fail-closed, per-call approval before any tool-call bytes reach the engine."""

import copy
import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone

from velocicyber.journal import append_private

# Do not expose multiplexers, subagents, arbitrary MCP tools or engine configuration tools.
# One approval covers one visible tool invocation; scripts can still contain several commands.
TOOLS = frozenset({"exec_command", "write_stdin", "bash", "read", "write", "edit", "glob", "grep", "apply_patch"})
INSTRUCTIONS = (
    "\nCAUTIOUS & PROFESSIONAL: Before EVERY tool call, include a short, plain-language "
    "purpose in the SAME assistant response's content. State intended effects and risks. "
    "Propose exactly ONE tool invocation at a time, then wait for the result. The operator "
    "must approve each invocation. No parallel calls, subagents, detached commands, background "
    "jobs, or unattended loops. Prefer small, reviewable steps. An approval is only for the "
    "exact displayed invocation, never for follow-up actions. Do not claim execution before "
    "receiving its result. If stopped, do not automatically repeat a possibly completed action.\n"
)


class ReviewStopped(RuntimeError):
    """No tool call was released to the engine."""


class ReviewGate:
    def __init__(self, session, identity, notify, *, record=None):
        self.session, self.identity, self.notify = session, identity, notify
        self.record = record
        self.condition = threading.Condition()
        self.pending = None
        self.closed = False
        self.seen = set()

    def prepare(self, request):
        forwarded = copy.deepcopy(request)
        forwarded["parallel_tool_calls"] = False
        if "tools" in forwarded:
            forwarded["tools"] = [
                tool for tool in forwarded["tools"]
                if tool.get("type") == "function" and tool.get("function", {}).get("name") in TOOLS
            ]
        return forwarded

    def append(self, kind, action, **extra):
        row = {"at": datetime.now(timezone.utc).isoformat(), "kind": kind,
               "session_id": self.session.metadata["id"],
               "assessment_reference": self.identity.reference, "assessment": self.identity.inputs(),
               "action": action, **extra}
        append_private(self.session.folder / "cautious-actions.jsonl", json.dumps(row) + "\n")
        # This callback must durably journal the decision before approving/releasing a call.
        if self.record:
            self.record(row)

    def stage(self, reply, request):
        if reply.get("function_call"):
            raise ReviewStopped("Legacy function calls cannot bypass action review.")
        calls = reply.get("tool_calls") or []
        if not calls:
            return None
        if len(calls) != 1:
            raise ReviewStopped("Cautious mode requires exactly one tool call. Nothing was executed.")
        call = calls[0]
        if call.get("type", "function") != "function":
            raise ReviewStopped("Unsupported tool-call type; nothing was executed.")
        function = call.get("function") or {}
        allowed = {t.get("function", {}).get("name") for t in request.get("tools") or []}
        if function.get("name") not in TOOLS & allowed:
            raise ReviewStopped("This tool is not supported in Cautious mode. Nothing was executed.")
        summary = reply.get("content")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 8000:
            raise ReviewStopped("The model must provide a short purpose beside its single tool call. Nothing was executed.")
        try:
            arguments = json.loads(function["arguments"])
        except (ValueError, KeyError, TypeError):
            raise ReviewStopped("Incomplete tool arguments; nothing was executed.") from None
        if not isinstance(arguments, dict):
            raise ReviewStopped("Tool arguments must be a complete object; nothing was executed.")
        if arguments.get("run_in_background") or arguments.get("sandbox_permissions") == "require_escalated":
            raise ReviewStopped("Background execution and sandbox escalation are not available in Cautious mode.")
        if not isinstance(call.get("id"), str) or not call["id"]:
            raise ReviewStopped("Missing tool-call identity; nothing was executed.")
        exact = json.dumps(call, sort_keys=True, ensure_ascii=False)
        action = {"id": uuid.uuid4().hex, "call": copy.deepcopy(call), "summary": summary.strip(),
                  "sha256": hashlib.sha256(exact.encode()).hexdigest()}
        with self.condition:
            self.identity.check_window()
            if self.closed or self.pending is not None or call["id"] in self.seen:
                raise ReviewStopped("Review closed, concurrent, or duplicated; no action was released.")
            self.seen.add(call["id"])
            self.append("staged", action)
            self.pending = {**action, "decision": None}
        self.notify({"type": "cautious.review", **action})
        return action["id"]

    def decide(self, action_id, approved):
        with self.condition:
            pending = self.pending
            if self.closed or not pending or pending["id"] != action_id or pending["decision"] is not None:
                return False
            if approved:
                self.identity.check_window()
            action = {key: value for key, value in pending.items() if key != "decision"}
            self.append("approved" if approved else "rejected", action)
            pending["decision"] = approved is True
            self.condition.notify_all()
            return True

    def wait(self, action_id, heartbeat=lambda: None):
        while True:
            with self.condition:
                if self.closed or not self.pending or self.pending["id"] != action_id:
                    raise ReviewStopped("Review interrupted. No pending action was automatically executed.")
                if self.pending["decision"] is not None:
                    pending, self.pending = self.pending, None
                    if pending["decision"] is not True:
                        raise ReviewStopped("Operator rejected the proposed action; it was not executed.")
                    self.identity.check_window()
                    action = {key: value for key, value in pending.items() if key != "decision"}
                    self.append("released — execution result pending", action)
                    return
                self.condition.wait(timeout=2)
            heartbeat()

    def close(self):
        with self.condition:
            self.closed = True
            if self.pending:
                try:
                    self.append("interrupted — not released", {k: v for k, v in self.pending.items() if k != "decision"})
                finally:
                    self.pending = None
                    self.condition.notify_all()


def recovery_notice(session):
    """Never re-use approvals from an earlier process, including uncertain releases."""
    path = session.folder / "cautious-actions.jsonl"
    if path.exists():
        return (
            "Previous approvals have expired. Inspect the saved action log and actual results "
            "before repeating an interrupted command; execution may have completed before the crash."
        )
    return "Assessment restored. Every new action requires fresh approval."
