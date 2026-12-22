"""Offline identity and approval fixtures: no providers, GPUs or target traffic."""

import copy
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import unquote

import httpx
import pytest
from textual.widgets import Input, Static, TextArea

from velocicyber.cautious.identity import EMERGENCY_MODE, FIELDS, HEADER, MODE, AssessmentIdentity
from velocicyber.cautious.review import ReviewGate, ReviewStopped, recovery_notice
from velocicyber.engine.capture import CaptureProxy
from velocicyber.engine.runner import Engine
from velocicyber.sentinel.reviewer import consent
from velocicyber.state import State
from velocicyber.ui.app import VelocicyberApp
from velocicyber.ui.cautious import ActionReview, AssessmentSetup


@pytest.fixture
def identity_values():
    return {"company": "Example Security & Research", "contact_email": "assessment@example.invalid",
            "reference": "SEC-20261201", "source_ips": "192.0.2.7, 2001:db8::7",
            "environment": "Duplicate QA environment", "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z"}


@pytest.fixture
def identity(identity_values):
    return AssessmentIdentity.create(identity_values)


@pytest.fixture
def gate(settings, identity):
    engine = Engine(settings, State())
    result = ReviewGate(engine.ensure_session(), identity, lambda _: None)
    yield result
    result.close()
    engine.close()


def proposal():
    return {"role": "assistant", "content": "Write a small example file inside the workspace.",
            "tool_calls": [{"id": "call-1", "type": "function", "function": {
                "name": "exec_command", "arguments": json.dumps({"cmd": "printf example > example.txt"})}}]}


def request(*names):
    return {"stream": True, "messages": [], "parallel_tool_calls": True,
            "tools": [{"type": "function", "function": {"name": name, "parameters": {
                "type": "object", "properties": {"cmd": {"type": "string"}}}}}
                      for name in names or ("exec_command",)]}


def records(gate):
    path = gate.session.folder / "cautious-actions.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.mark.parametrize("field", [key for key, _ in FIELDS])
@pytest.mark.parametrize("bad", [None, "", "  ", "value\r\nInjected: header", "hidden\u202evalue"])
def test_every_identity_field_required_and_header_injection_rejected(identity_values, field, bad):
    identity_values[field] = bad
    with pytest.raises(ValueError):
        AssessmentIdentity.create(identity_values)


def test_identity_preserves_exact_fields_across_save_and_restore(identity_values, identity):
    assert identity.inputs() == identity_values
    assert json.loads(unquote(identity.header_value)) == identity_values
    assert all(f"{key}=" in identity.user_agent for key in identity_values)
    assert identity.headers() == {"User-Agent": identity.user_agent, HEADER: identity.header_value}
    restored = AssessmentIdentity.restore(json.loads(json.dumps(identity.to_dict())))
    assert restored.headers() == identity.headers()
    modified = identity.to_dict()
    modified["company"] = "Nickname"
    with pytest.raises(ValueError, match="changed"):
        AssessmentIdentity.restore(modified)


@pytest.mark.parametrize("field,value", [
    ("source_ips", "example.invalid"), ("source_ips", "192.0.2.7,"),
    ("source_ips", "192.0.2.0/24"), ("contact_email", "not-email"),
    ("reference", "SEC-20260230"), ("reference", "nickname"),
    ("utc_window", "2026-01-01Z / 2099-01-01Z"),
    ("utc_window", "2026-01-01T00:00+01:00 / 2099-01-01T00:00Z"),
    ("utc_window", "2026-01-01T00:00Z / 2026-01-01T00:00Z"),
])
def test_identity_rejects_invalid_values(identity_values, field, value):
    identity_values[field] = value
    with pytest.raises(ValueError):
        AssessmentIdentity.create(identity_values)


def test_window_does_not_treat_stored_identity_as_authorized_now(identity):
    identity.check_window(datetime(2026, 12, 1, tzinfo=timezone.utc))
    for year in (2025, 2099):
        with pytest.raises(ValueError, match="window"):
            identity.check_window(datetime(year, 1, 1, tzinfo=timezone.utc))


def test_only_one_named_native_tool_can_be_reviewed(gate):
    original = request("exec_command", "spawn_agent", "multi_tool_use.parallel", "mcp_remote")
    prepared = gate.prepare(original)
    assert len(original["tools"]) == 4 and original["parallel_tool_calls"] is True
    assert prepared["parallel_tool_calls"] is False
    assert [tool["function"]["name"] for tool in prepared["tools"]] == ["exec_command"]
    reply = proposal()
    reply["tool_calls"] *= 2
    with pytest.raises(ReviewStopped, match="exactly one"):
        gate.stage(reply, prepared)
    reply = proposal()
    reply["tool_calls"][0]["function"]["name"] = "spawn_agent"
    with pytest.raises(ReviewStopped, match="not supported"):
        gate.stage(reply, prepared)
    assert not records(gate)


@pytest.mark.parametrize("change", ["empty_purpose", "malformed", "array", "background", "escalation", "no_id"])
def test_unreviewable_calls_never_reach_approval(gate, change):
    reply = proposal()
    call = reply["tool_calls"][0]
    if change == "empty_purpose":
        reply["content"] = None
    elif change == "no_id":
        call.pop("id")
    else:
        call["function"]["arguments"] = {
            "malformed": '{"cmd":', "array": '[]',
            "background": '{"cmd":"sleep 1", "run_in_background":true}',
            "escalation": '{"cmd":"true", "sandbox_permissions":"require_escalated"}',
        }[change]
    with pytest.raises(ReviewStopped):
        gate.stage(reply, request())
    assert not records(gate)


@pytest.mark.parametrize(("content", "reason"), [
    (None, "no plain-text purpose"),
    ("  ", "no plain-text purpose"),
    ("x" * 8001, "exceeded 8,000 characters"),
])
def test_purpose_pause_identifies_unreleased_call(gate, content, reason):
    reply = proposal()
    reply["content"] = content
    with pytest.raises(ReviewStopped, match=reason) as error:
        gate.stage(reply, request())
    assert "This call was blocked before execution." in str(error.value)
    assert gate.pending is None and not records(gate)


def test_approval_is_durable_exact_and_never_reusable(gate):
    reply = proposal()
    action_id = gate.stage(reply, request())
    original = copy.deepcopy(gate.pending)
    reply["tool_calls"][0]["function"]["arguments"] = '{"cmd":"changed"}'
    assert gate.pending == original
    assert records(gate)[0]["kind"] == "staged"
    assert not gate.decide("old-id", True)
    assert gate.decide(action_id, True)
    assert not gate.decide(action_id, True)
    gate.wait(action_id)
    rows = records(gate)
    assert [row["kind"] for row in rows] == ["staged", "approved", "released — execution result pending"]
    assert all(row["assessment"] == gate.identity.inputs() for row in rows)
    assert all(row["action"]["call"] == original["call"] for row in rows)
    assert (gate.session.folder / "cautious-actions.jsonl").stat().st_mode & 0o777 == 0o600
    gate.prepare({"messages": [{"role": "tool", "tool_call_id": "call-1", "content":
                                "Process exited with code 0\nOutput:\nDone"}]})
    with pytest.raises(ReviewStopped, match="duplicated"):
        gate.stage(proposal(), request())
    assert "may have completed" in recovery_notice(gate.session)


@pytest.mark.parametrize("decision", ["reject", "cancel", "broken_journal"])
def test_failure_or_cancellation_does_not_release_call(gate, decision):
    action = gate.stage(proposal(), request())
    if decision == "reject":
        gate.decide(action, False)
    elif decision == "cancel":
        gate.close()
    else:
        def fail(_):
            raise OSError("journal unavailable")
        gate.record = fail
        with pytest.raises(OSError):
            gate.decide(action, True)
        assert gate.pending["decision"] is None
        gate.record = None
        gate.close()
    with pytest.raises(ReviewStopped):
        gate.wait(action)
    assert not any(row["kind"].startswith("released") for row in records(gate))


@pytest.mark.parametrize("approved,streaming", [(True, True), (False, True), (True, False), (False, False)])
def test_bridge_withholds_tool_bytes_until_explicit_decision(gate, approved, streaming):
    staged = threading.Event()
    gate.notify = lambda _: staged.set()
    reply = proposal()
    body = json.dumps({"choices": [{"index": 0, "message": reply, "finish_reason": "tool_calls"}]}).encode()
    with CaptureProxy("https://provider.example.invalid/v1", "fixture", review_gate=gate,
                      transport=httpx.MockTransport(lambda _: httpx.Response(
                          200, content=body, headers={"Content-Type": "application/json"}))) as proxy:
        payload = request()
        payload["stream"] = streaming
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(httpx.post, proxy.url + "/chat/completions", json=payload,
                                 headers={"Authorization": "Bearer " + proxy.local_key}, timeout=15,
                                 trust_env=False)
            try:
                assert staged.wait(5)
                assert not future.done()
                gate.decide(gate.pending["id"], approved)
                response = future.result(timeout=5)
            finally:
                gate.close()
        if approved:
            assert "printf example" in response.text
            assert proxy.events[-1]["review_released"] is True
            assert not proxy.events[-1].get("review_error")
            assert "unfinished model tool call" in proxy.response_error()
        else:
            assert "printf example" not in response.text
            assert "Operator rejected" in proxy.response_error()
            assert not proxy.events[-1].get("review_released")


async def test_setup_requires_all_inputs_and_separate_confirmation(settings, identity_values, cautious_ready):
    app = VelocicyberApp(settings, demo=True)
    results = []
    async with app.run_test(size=(100, 46)) as pilot:
        cautious_ready(app.engine)
        form = AssessmentSetup(consent(settings))
        app.push_screen(form, results.append)
        await pilot.pause()
        await pilot.click("#assessment-confirm")
        assert not results
        await pilot.pause(0.4)
        for key, value in identity_values.items():
            form.query_one("#assessment-" + key, Input).value = value
        await pilot.click("#assessment-confirm")
        assert not results and form.identity is not None
        assert "clears this session" in form.query_one("#assessment-preview", TextArea).text
        await pilot.pause(0.4)
        await pilot.click("#assessment-confirm")
        assert len(results) == 1 and results[0][0].inputs() == identity_values


@pytest.mark.parametrize(("focus", "key", "approved"), [
    (None, "enter", True),
    ("#action-summary", "enter", True),
    ("#action-code", "enter", True),
    ("#action-reject", "enter", False),
    (None, "escape", False),
])
async def test_action_review_keyboard_decision_and_exact_code(settings, gate, focus, key, approved):
    reply = proposal()
    reply["content"] += "\x1b[31m\u202e"
    reply["tool_calls"][0]["function"]["arguments"] = json.dumps({"cmd": "printf café\u202e"}, ensure_ascii=False)
    gate.stage(reply, request())
    app = VelocicyberApp(settings, demo=True)
    results = []
    async with app.run_test(size=(85, 30)) as pilot:
        screen = ActionReview(gate.pending, gate.identity.reference)
        app.push_screen(screen, results.append)
        await pilot.pause()
        assert app.focused.id == "action-approve"
        assert not results
        assert json.loads(screen.query_one(TextArea).text) == gate.pending["call"]
        assert "\u202e" not in screen.query_one(TextArea).text
        summary = screen.query_one("#action-summary Static", Static).render().plain
        assert "\x1b" not in summary and "\u202e" not in summary
        assert "\\u001b" in summary and "\\u202e" in summary
        if focus:
            screen.query_one(focus).focus()
            await pilot.pause()
            assert app.focused.id == focus[1:]
        await pilot.press(key)
        await pilot.pause()
        assert results == [approved]


def test_assessment_identity_and_journal_reset_are_private_and_durable(settings, identity):
    from velocicyber.cautious.storage import activate, load_identity
    engine = Engine(settings, State())
    engine.set_journal(True)
    old = engine.journal()
    old.add("example", "Before activation")
    session = engine.session
    session.append({"type": "user.prompt", "text": "Original conversation remains"})
    history = (session.folder / "transcript.jsonl").read_bytes()
    journal = activate(session, engine.scrubber, identity)
    assert "Before activation" not in journal.path.read_text()
    assert (session.folder / "transcript.jsonl").read_bytes() == history
    assert load_identity(session) == identity
    assert session.metadata["journal_enabled"] is True
    assert session.metadata["identity_verification"] == "unverified"
    for name in ("assessment-identity.json", "JOURNAL.MD", "journal-events.jsonl", "session.json"):
        assert (session.folder / name).stat().st_mode & 0o777 == 0o600
    rows = list(journal.records())
    assert rows[-1]["evidence"]["assessment"] == identity.inputs()
    assert rows[-1]["evidence"]["stored_headers"] == identity.headers()
    assert journal.summary_batch() == []  # Contact identity is not sent to a summary model.
    engine.close()


def test_unreviewed_sse_choices_cannot_reach_engine_and_usage_survives(gate):
    packet = {"choices": [
        {"index": 0, "delta": {"role": "assistant", "content": "Hello."}, "finish_reason": "stop"},
        {"index": 1, "delta": {"tool_calls": [{"index": 0, **proposal()["tool_calls"][0]}]},
         "finish_reason": "tool_calls"},
    ], "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}}
    body = b"data: " + json.dumps(packet).encode() + b"\n\ndata: [DONE]\n\n"
    with CaptureProxy("https://provider.example.invalid/v1", "fixture", review_gate=gate,
                      transport=httpx.MockTransport(lambda _: httpx.Response(
                          200, content=body, headers={"Content-Type": "text/event-stream"}))) as proxy:
        response = httpx.post(proxy.url + "/chat/completions", json=request(),
                              headers={"Authorization": "Bearer " + proxy.local_key}, trust_env=False)
        assert "printf example" not in response.text
        packets = [json.loads(line[5:]) for line in response.text.splitlines()
                   if line.startswith("data:") and line[5:].strip() != "[DONE]"]
        assert packets[0]["usage"] == packet["usage"]
        assert packets[0]["choices"][0]["delta"]["content"] == "Hello."
        assert len(packets[0]["choices"]) == 1
        assert not records(gate)
        assert proxy.events[-1]["response_chunks"] == [body.hex()]


def test_repeated_chat_proposal_pauses_without_approval_or_execution(gate):
    gate.session.metadata["mode"] = MODE
    seen = []
    notices = []
    gate.notify = notices.append
    text = "**Proposed call:** Write a file.\n\nAwaiting your approval to execute this single write."

    def handle(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [
            {"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ]})

    with CaptureProxy("https://provider.example.invalid/v1", "fixture", review_gate=gate,
                      transport=httpx.MockTransport(handle)) as proxy:
        payload = {**request(), "stream": False, "messages": [{"role": "user", "content": "Create a file."}]}
        response = httpx.post(proxy.url + "/chat/completions", json=payload,
                              headers={"Authorization": "Bearer " + proxy.local_key}, trust_env=False)
        assert response.status_code == 409 and len(seen) == 2
        assert "No new action is waiting for approval" in proxy.response_error()
        assert seen[1]["messages"][0]["role"] == "system"
        assert seen[1]["messages"][1:] == seen[0]["messages"]
        assert [n["code"] for n in notices] == ["requesting_tool_proposal"]
        assert gate.pending is None and not gate.calls and not records(gate)
        assert not proxy.transcript()[2]


@pytest.mark.parametrize("mode,text", [
    (MODE, "Which path should I use for this proposed action?"),
    (MODE, "Shall I proceed?"),
    (MODE, "The proposed action completed successfully."),
    (EMERGENCY_MODE, "Proposed call: write a file. Shall I proceed?"),
])
def test_chat_correction_leaves_questions_and_other_modes_alone(gate, mode, text):
    gate.session.metadata["mode"] = mode
    assert gate.correct_chat_proposal({"role": "assistant", "content": text}, request()) is None


def test_legacy_function_call_is_rejected(gate):
    reply = {"role": "assistant", "content": "Run a check", "function_call": {
        "name": "exec_command", "arguments": '{"cmd":"true"}'}}
    with pytest.raises(ReviewStopped, match="Legacy"):
        gate.stage(reply, request())
    assert not records(gate)


@pytest.mark.parametrize("next_call", [False, True])
def test_late_engine_events_after_exit_result_still_require_completion(gate, next_call, monkeypatch):
    first = gate.stage(proposal(), request())
    gate.decide(first, True)
    gate.wait(first)
    gate.prepare({"messages": [{"role": "tool", "tool_call_id": "call-1",
                                "content": "Process exited with code 0\nOutput:\nDone"}]})
    # The engine's stdout is drained separately from the next HTTP request.
    item = {"type": "command_execution", "id": "item-1"}
    gate.observe({"type": "item.started", "item": item})
    reply = {"role": "assistant", "content": "Done."}
    if next_call:
        reply = proposal()
        reply["tool_calls"][0]["id"] = "call-2"
    waiting = threading.Event()
    original = gate.condition.wait

    def wait(timeout):
        waiting.set()
        return original(timeout)

    monkeypatch.setattr(gate.condition, "wait", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(gate.stage, reply, request())
        assert waiting.wait(timeout=1) and not future.done()
        gate.observe({"type": "item.completed", "item": item})
        assert bool(future.result(timeout=1)) == next_call
        if next_call:
            assert gate.pending["decision"] is None


def test_unconfirmed_command_is_not_cleared_by_stdout_alone(gate):
    action = gate.stage(proposal(), request())
    gate.decide(action, True)
    gate.wait(action)
    item = {"type": "command_execution", "id": "item-1"}
    gate.observe({"type": "item.started", "item": item})
    gate.observe({"type": "item.completed", "item": item})
    with pytest.raises(ReviewStopped, match="unconfirmed"):
        gate.stage({"role": "assistant", "content": "Done."}, request())


def test_running_executable_requires_polling_exact_session_before_next_action(gate):
    first = gate.stage(proposal(), request())
    gate.decide(first, True)
    gate.wait(first)
    gate.prepare({"messages": [{"role": "tool", "tool_call_id": "call-1", "content":
                                "Chunk ID: fixture\nProcess running with session ID 42\nOutput:\nWorking"}]})
    next_call = proposal()
    next_call["tool_calls"][0]["id"] = "call-2"
    with pytest.raises(ReviewStopped, match="still running"):
        gate.stage(next_call, request())
    poll = {"role": "assistant", "content": "Wait for the existing check to finish.", "tool_calls": [{
        "id": "poll", "type": "function", "function": {"name": "write_stdin", "arguments": '{"session_id":43,"chars":""}'}}]}
    with pytest.raises(ReviewStopped, match="current approved"):
        gate.stage(poll, request("write_stdin"))
    poll["tool_calls"][0]["function"]["arguments"] = '{"session_id":42,"chars":""}'
    staged = gate.stage(poll, request("write_stdin"))
    gate.decide(staged, True)
    gate.wait(staged)
    gate.prepare({"messages": [{"role": "tool", "tool_call_id": "poll", "content":
                                "Chunk ID: fixture\nProcess exited with code 0\nOutput:\nDone"}]})
    assert gate.stage(next_call, request())


async def test_mode_menu_border_and_locked_sandbox(settings, identity, cautious_ready):
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test(size=(90, 38)) as pilot:
        cautious_ready(app.engine)
        app.mode_confirmed((identity, [], consent(settings)))
        await pilot.pause()
        assert app.engine.cautious
        frame = app.query_one("#mode-frame")
        assert frame.border_title == "CAUTIOUS & PROFESSIONAL"
        assert frame.border_subtitle == identity.reference
        assert frame.styles.border_top[0] == "outer"
        assert app.query_one("#mode-middle").styles.border_top[0] == "inner"
        # All three color bands fit in two cells on each edge, reclaiming chat space.
        content = app.query_one("#mode-content")
        assert content.region.x == content.region.y == 2
        assert content.size == (app.size.width - 4, app.size.height - 4)
        original = app.screen
        app.command("sandbox")
        assert app.screen is original and not app.state.sandbox_open
        app.command("Modes")
        await pilot.pause()
        assert app.screen.id == "modes-menu"
        app.screen.dismiss(None)
        await pilot.pause()
        app.command("new")
        await pilot.pause()
        assert app.screen.id == "new-mode"
        app.screen.dismiss(None)
        await pilot.pause()
        assert app.engine.cautious
        app.leave_mode_confirmed(True)
        assert not app.engine.cautious
        assert not app.screen.has_class("cautious")



def test_compaction_summary_is_not_mistaken_for_completion_of_running_action(gate):
    staged = gate.stage(proposal(), request())
    gate.decide(staged, True)
    gate.wait(staged)
    summary = {"role": "assistant", "content": "The approved execution is still running; poll it next."}
    assert gate.stage(summary, request(), summary_only=True) is None
    with pytest.raises(ReviewStopped, match="still running"):
        gate.stage(summary, request())

def test_suggested_cautious_window_crosses_year_in_utc():
    from datetime import datetime, timedelta, timezone

    from velocicyber.cautious.identity import cautious_window

    now = datetime(2026, 12, 24, 21, 15, tzinfo=timezone(timedelta(hours=-5)))
    assert cautious_window(now) == "2026-12-25T02:15:00Z / 2027-01-08T02:15:00Z"
