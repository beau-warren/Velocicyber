"""Fail-closed, per-call approval before any tool-call bytes reach the engine."""

import copy
import hashlib
import json
import re
import threading
import uuid
from datetime import datetime, timezone

from velocicyber.cautious.identity import EMERGENCY_MODE, MODE
from velocicyber.journal import append_private

# Do not expose multiplexers, subagents, arbitrary MCP tools or engine configuration tools.
# One approval covers one visible tool invocation; scripts can still contain several commands.
TOOLS = frozenset({"exec_command", "write_stdin", "read", "write", "edit", "glob", "grep", "apply_patch"})
# Exact, operator-reviewed checks only. Never interpret shell syntax or accept options.
ASSISTED_CHECKS = {
    "pwd": "Show the default workspace path",
    "date -u": "Show the current UTC time",
    "ls": "List visible top-level workspace names",
    "ls -1": "List the same names, one per line",
}


def fixed_check(call):
    if set(call) != {"id", "type", "function"} or call["type"] != "function":
        return False
    function = call["function"]
    if set(function) != {"name", "arguments"} or function["name"] != "exec_command":
        return False
    # Keep duplicate keys visible. No workdir, environment, interactive or shell overrides.
    pairs = json.loads(function["arguments"], object_pairs_hook=list)
    return any(pairs == [("cmd", cmd)] for cmd in ASSISTED_CHECKS)


INSTRUCTIONS = (
    "\nCAUTIOUS & PROFESSIONAL: Before EVERY tool call, include a short, plain-language "
    "purpose in the SAME assistant response's content. State intended effects and risks. "
    "Submit exactly ONE native tool call in tool_calls alongside that purpose. Submitting "
    "the call starts review before execution. Do not ask for approval in chat "
    "or wait for a chat confirmation. Ask questions only for missing information. The harness "
    "must approve each invocation. No parallel calls, subagents, detached commands, background "
    "jobs, or unattended loops. Prefer small, reviewable steps. An approval is only for the "
    "exact displayed invocation, never for follow-up actions. Do not claim execution before "
    "receiving its result. If stopped, do not automatically repeat a possibly completed action.\n"
    "When the operator asks to import authorized GitHub source, propose "
    "velocicyber-net github-import --repo OWNER/REPO [--folder PATH] --summary 'Explain the copy'. "
    "Ask for the repository if unclear. The host handles its credential and copies the approved "
    "snapshot into the workspace. Never request a token in chat or inspect .env. Use the returned "
    "destination for subsequent local edits.\n"
    "Networking is isolated. Direct curl, sockets, DNS and SSH cannot connect. Use the read-only "
    "velocicyber-net helper: velocicyber-net http --url URL --connect-ip IP --method GET "
    "--summary 'Explain this exact request'. Optional --headers JSON and --body-file PATH. "
    "The operator must verify a target via /Modes first. Never claim to verify it yourself. "
    "If verification blocks a request, report the status and stop live work. Do not retry, "
    "try an alternate destination or diagnose a failed save from the block. PARTIALLY VERIFIED "
    "means supporting evidence is saved and network access remains blocked. "
    "DNS/TCP/SSH require named exceptions and an additional per-use review: "
    "velocicyber-net dns|tunnel --exception NAME_OR_JSON --summary 'Explain this exact use'. "
    "New exception JSON: name, protocol (dns/tcp/ssh), ip, port (integer), purpose; DNS also "
    "requires query and query_type (A/AAAA). For SSH use the tunnel helper as ProxyCommand; "
    "do not try to open the sandbox or bypass the broker. Each HTTP request and exception "
    "use waits for its own explicit approval. Saved names never grant ongoing permission.\n"
)


class ReviewStopped(RuntimeError):
    """No tool call was released to the engine."""


class ReviewDenied(ReviewStopped):
    """A sentinel withheld the proposal; the coding model may propose a revision."""


class ReviewGate:
    def __init__(self, session, identity, notify, *, record=None):
        self.session, self.identity, self.notify = session, identity, notify
        self.record = record
        self.condition = threading.Condition()
        self.pending = None
        self.reviewed = None
        self.closed = False
        self.seen = set()
        self.requested_proposal = False
        self.active_commands = set()
        self.current_action = None
        self.calls = {}
        self.reported_results = set()
        self.execution_unresolved = False
        self.running_session = None
        self.validate_release = lambda: None

    def prepare(self, request):
        with self.condition:
            if self.closed:
                raise ReviewStopped("Assessment review is stopped; no provider request is allowed.")
        self.observe_results(request)
        # A running executable may be waiting for a human-only network decision.
        # Hold the engine's next inference/poll request instead of racing a second
        # review against that pending decision (and spending tokens while waiting).
        with self.condition:
            while self.pending and self.pending.get("network") and not self.closed:
                self.identity.check_window()
                self.condition.wait(timeout=2)
            if self.closed:
                raise ReviewStopped("Assessment review stopped while waiting for network approval.")
        forwarded = copy.deepcopy(request)
        forwarded["parallel_tool_calls"] = False
        if "tools" in forwarded:
            forwarded["tools"] = [
                tool for tool in forwarded["tools"]
                if tool.get("type") == "function" and tool.get("function", {}).get("name") in TOOLS
            ]
        return forwarded

    def correct_chat_proposal(self, reply, request):
        """Request a structured proposal once. Never interpret prose as a tool or approval."""
        text = reply.get("content")
        if (self.session.metadata.get("mode") != MODE or not request.get("tools")
                or not isinstance(text, str) or reply.get("tool_calls")):
            return None
        text = text.replace("*", "").strip()
        if not re.search(r"\bproposed (?:tool )?(?:call|action|command)\b", text, re.I):
            return None
        if not re.search(
            r"(?:shall I proceed\?|awaiting (?:your |operator )?approval(?: to [^?\n]+)?[.!]?)$",
            text, re.I,
        ):
            return None
        with self.condition:
            if self.seen or self.requested_proposal or self.closed:
                raise ReviewStopped(
                    "The model asked for approval in chat without submitting the proposed call. "
                    "No new action is waiting for approval. Ask the model to submit a tool call with its purpose."
                )
            self.identity.check_window()
            self.validate_release()
            self.requested_proposal = True

        revised = copy.deepcopy(request)
        messages = revised["messages"]
        guidance = (
            "Your previous answer asked for approval in chat. No action was staged or approved. "
            "If the requested work is clear and in scope, submit one native tool call in tool_calls "
            "with a brief plain-language purpose in content in the same response. The harness will "
            "review it before execution. If information is missing, ask a specific question."
        )
        if messages and messages[0].get("role") == "system" and isinstance(messages[0].get("content"), str):
            messages[0]["content"] += "\n\n" + guidance
        else:
            messages.insert(0, {"role": "system", "content": guidance})
        self.notify({"type": "engine.notice", "code": "requesting_tool_proposal",
                     "message": "The model described a proposed action in chat. Requesting the exact call for review."})
        return revised

    def append(self, kind, action, **extra):
        row = {"at": datetime.now(timezone.utc).isoformat(), "kind": kind,
               "session_id": self.session.metadata["id"],
               "assessment_reference": self.identity.reference, "assessment": self.identity.inputs(),
               "action": action, **extra}
        append_private(self.session.folder / "cautious-actions.jsonl", json.dumps(row) + "\n")
        # This callback must durably journal the decision before approving/releasing a call.
        if self.record:
            self.record(row)

    def _execution_pending(self):
        with self.condition:
            # HTTP tool results and engine stdout are independent. A late start
            # can arrive after a confirmed exit, just before the matching end.
            if (self.active_commands and not self.execution_unresolved and self.current_action
                    and self.current_action["call"]["id"] in self.reported_results):
                self.condition.wait_for(lambda: self.closed or not self.active_commands, timeout=2)
            if self.closed:
                raise ReviewStopped("Assessment review stopped while checking execution status.")
            return self.execution_unresolved or bool(self.active_commands)

    def stage(self, reply, request, *, summary_only=False):
        if reply.get("function_call"):
            raise ReviewStopped("Legacy function calls cannot bypass action review.")
        calls = reply.get("tool_calls") or []
        if not calls:
            if not summary_only and self._execution_pending():
                raise ReviewStopped("The model ended with an execution still running or unconfirmed. Inspect its result before continuing.")
            return None
        if len(calls) != 1:
            raise ReviewStopped("Assessment modes require exactly one tool call. Nothing was executed.")
        call = calls[0]
        if call.get("type", "function") != "function":
            raise ReviewStopped("Unsupported tool-call type; nothing was executed.")
        function = call.get("function") or {}
        allowed = {t.get("function", {}).get("name") for t in request.get("tools") or []}
        if function.get("name") not in TOOLS & allowed:
            raise ReviewStopped("This tool is not supported in assessment modes. Nothing was executed.")
        summary = reply.get("content")
        if not isinstance(summary, str) or not summary.strip():
            raise ReviewStopped(
                "The tool call had no plain-text purpose in the model's message. "
                "This call was blocked before execution. Check the journal for earlier actions."
            )
        if len(summary) > 8000:
            raise ReviewStopped(
                "The purpose exceeded 8,000 characters. "
                "This call was blocked before execution. Check the journal for earlier actions."
            )
        try:
            arguments = json.loads(function["arguments"])
        except (ValueError, KeyError, TypeError):
            raise ReviewStopped("Incomplete tool arguments; nothing was executed.") from None
        if not isinstance(arguments, dict):
            raise ReviewStopped("Tool arguments must be a complete object; nothing was executed.")
        if arguments.get("run_in_background") or arguments.get("sandbox_permissions") == "require_escalated":
            raise ReviewStopped("Background execution and sandbox escalation are not available in assessment modes.")
        if not isinstance(call.get("id"), str) or not call["id"]:
            raise ReviewStopped("Missing tool-call identity; nothing was executed.")
        with self.condition:
            if function["name"] != "write_stdin" and self._execution_pending():
                raise ReviewStopped("The previous executable is still running or its result is unconfirmed. Poll it before proposing another action.")
            if function["name"] == "write_stdin" and (
                self.running_session is None or str(arguments.get("session_id")) != self.running_session
            ):
                raise ReviewStopped("Only the current approved execution session can receive input.")
        return self._stage(call, summary.strip())

    def _stage(self, call, summary, *, network=False):
        exact = json.dumps(call, sort_keys=True, ensure_ascii=False)
        action = {"id": uuid.uuid4().hex, "call": copy.deepcopy(call), "summary": summary.strip(),
                  "sha256": hashlib.sha256(exact.encode()).hexdigest(), "network": network}
        with self.condition:
            self.identity.check_window()
            if self.closed or self.pending is not None or call["id"] in self.seen:
                raise ReviewStopped("Review closed, concurrent, or duplicated; no action was released.")
            self.seen.add(call["id"])
            self.append("staged", action)
            self.reviewed = None
            self.pending = {**copy.deepcopy(action), "decision": None}
        self.notify({"type": "cautious.review", **action})
        return action["id"]

    def decide(self, action_id, approved, *, actor="operator", reason="", retry=False):
        with self.condition:
            pending = self.pending
            if self.closed or not pending or pending["id"] != action_id or pending["decision"] is not None:
                return False
            if approved and self.session.metadata.get("sentinel_review", {}).get("requires_human_approval") and actor != "operator":
                raise ReviewStopped("Cautious & Professional requires human execution approval; a model recommendation cannot release code.")
            if approved:
                self.identity.check_window()
                self.validate_release()
            return self._decide_locked(pending, approved, actor, reason, retry)

    def _decide_locked(self, pending, approved, actor, reason, retry=False):
        action = {key: value for key, value in pending.items() if key != "decision"}
        self.append("approved" if approved else "rejected", action, actor=actor, reason=reason)
        pending.update(actor=actor, reason=reason, retry=bool(retry))
        pending["decision"] = approved is True
        self.condition.notify_all()
        return True

    def record_review(self, action, *, reviewer, verdict, scope_sha256, **details):
        """Bind the live review to the exact staged action after both audit writes."""
        with self.condition:
            pending = self.pending
            if (self.closed or not pending or pending["decision"] is not None
                    or any(action.get(k) != v for k, v in pending.items() if k != "decision")):
                raise ReviewStopped("The proposal changed during review.")
            self.append("sentinel review", action, reviewer=reviewer, verdict=verdict,
                        scope_sha256=scope_sha256, **details)
            if (reviewer == "cyberseek" and verdict and verdict["decision"] == "allow"
                    and scope_sha256 == getattr(self.session, "preapproved_scope", None)):
                self.reviewed = (action["id"], action["sha256"], verdict["reason"])

    def _preapproved(self, pending, policy):
        return (self.session.metadata.get("mode") == MODE
                and bool(getattr(self.session, "preapproved_scope", None))
                and policy and policy.get("model") == "cyberseek"
                and policy.get("requires_human_approval") is True
                and policy.get("scope_sha256") == self.session.preapproved_scope
                and not pending["network"] and fixed_check(pending["call"]))

    def approve_check(self, action_id):
        with self.condition:
            pending = self.pending
            if (self.closed or not pending or pending["decision"] is not None or not self.reviewed
                    or pending["id"] != action_id or self.reviewed[:2] != (action_id, pending["sha256"])):
                return False
            self.identity.check_window()
            if not self._preapproved(pending, self.validate_release()):
                return False
            return self._decide_locked(pending, True, "sentinel:cyberseek", self.reviewed[2])

    def wait(self, action_id, heartbeat=lambda: None):
        while True:
            with self.condition:
                if self.closed or not self.pending or self.pending["id"] != action_id:
                    raise ReviewStopped("Review interrupted. No pending action was automatically executed.")
                if self.pending["decision"] is not None:
                    pending, self.pending = self.pending, None
                    if pending["decision"] is not True:
                        self.notify({"type": "cautious.review.closed", "id": action_id})
                        if pending.get("retry") and pending.get("actor", "").startswith("sentinel:"):
                            raise ReviewDenied("Sentinel denied this action before execution: " + pending["reason"])
                        self.closed = True
                        self.condition.notify_all()
                        raise ReviewStopped("Operator rejected the proposed action; it was not executed.")
                    self.identity.check_window()
                    policy = self.validate_release()
                    if pending["actor"] == "sentinel:cyberseek" and not self._preapproved(pending, policy):
                        raise ReviewStopped("Assisted approval expired before release.")
                    action = {key: value for key, value in pending.items() if key != "decision"}
                    self.append("released — execution result pending", action,
                                actor=pending["actor"], reason=pending["reason"])
                    if not action["network"]:
                        self.current_action = action
                        self.calls[action["call"]["id"]] = action
                        if action["call"]["function"]["name"] in {"exec_command", "write_stdin"}:
                            self.execution_unresolved = True
                    self.notify({"type": "cautious.review.closed", "id": action_id})
                    return
                self.identity.check_window()
                self.condition.wait(timeout=2)
            heartbeat()

    def observe_results(self, request):
        # Some native exec versions omit command events from JSON stdout. The
        # next provider request still contains the actual tool result and handle.
        with self.condition:
            for message in request.get("messages") or []:
                call_id = message.get("tool_call_id")
                if message.get("role") != "tool" or call_id not in self.calls or call_id in self.reported_results:
                    continue
                action = self.calls[call_id]
                output = message.get("content", "")
                if not isinstance(output, str):
                    output = json.dumps(output)
                self.append("result reported by engine", action, result=output)
                self.reported_results.add(call_id)
                if action["call"]["function"]["name"] in {"exec_command", "write_stdin"}:
                    prefix = output.split("Output:", 1)[0]
                    running = re.search(r"Process running with session ID (\d+)", prefix)
                    if running:
                        self.running_session = running.group(1)
                        self.execution_unresolved = True
                    elif re.search(r"Process exited with code -?\d+", prefix):
                        self.running_session = None
                        self.execution_unresolved = False
                        self.active_commands.clear()
                self.notify({"type": "cautious.action.result", "id": action["id"],
                             "tool": action["call"]["function"]["name"], "output": output})

    def observe(self, event):
        item = event.get("item") or {}
        if item.get("type") == "command_execution":
            with self.condition:
                if event.get("type") == "item.started":
                    self.active_commands.add(item.get("id"))
                elif event.get("type") == "item.completed":
                    self.active_commands.discard(item.get("id"))
                    self.condition.notify_all()

    def network_action(self, summary, details):
        with self.condition:
            parent = copy.deepcopy(self.current_action)
            if not parent or self.closed:
                raise ReviewStopped("No approved executable is active for this network request.")
        call = {"id": "network-" + uuid.uuid4().hex, "type": "function", "function": {
            "name": "assessment_network", "arguments": json.dumps({
                "request": details, "associated_executable": parent["call"],
                "associated_executable_summary": parent["summary"],
            }, ensure_ascii=False)}}
        action_id = self._stage(call, summary, network=True)
        self.wait(action_id)

    def close(self):
        with self.condition:
            self.closed = True
            if self.pending:
                try:
                    self.append("interrupted — not released", {k: v for k, v in self.pending.items() if k != "decision"})
                finally:
                    self.notify({"type": "cautious.review.closed", "id": self.pending["id"]})
                    self.pending = None
                    self.condition.notify_all()


def recovery_notice(session):
    """Never re-use approvals from an earlier process, including uncertain releases."""
    if session.metadata.get("mode") == EMERGENCY_MODE:
        return ("Emergency Response restored. No interrupted action is replayed. Inspect the journal and actual "
                "effects before continuing; execution may have completed before the crash. "
                "New tasks execute continuously within the saved scope and UTC window.")
    path = session.folder / "cautious-actions.jsonl"
    if path.exists():
        return (
            "Previous approvals have expired. Manual approval is active. Inspect the saved action log and actual results "
            "before repeating an interrupted command; execution may have completed before the crash."
        )
    return "Assessment restored. Every new action requires fresh approval."
