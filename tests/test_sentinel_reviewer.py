import asyncio
import json
from contextlib import contextmanager

import httpx
import pytest
from textual.widgets import Static, TextArea

from velocicyber.cautious.identity import AssessmentIdentity
from velocicyber.cautious.review import ReviewDenied, ReviewGate, ReviewStopped
from velocicyber.engine.capture import CaptureProxy
from velocicyber.engine.runner import Engine
from velocicyber.sentinel.api import CyberSeekClient
from velocicyber.sentinel.reviewer import (
    SentinelReviewer,
    consent,
    load_policy_scope,
    parse_verdict,
    restore_consent,
    review_messages,
)
from velocicyber.sentinel.runtime import SentinelRuntime
from velocicyber.state import State
from velocicyber.ui.app import VelocicyberApp
from velocicyber.ui.cautious import AssessmentSetup, ModeLoading

SCOPE = "Only read files inside the workspace. Never delete files or use the network."


def setup(engine):
    folder = engine.settings.root / "SCOPE"
    folder.mkdir(exist_ok=True)
    (folder / "SCOPE.MD").write_text(SCOPE)
    identity = AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Duplicate QA",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    engine.state.sentinel_url = "http://127.0.0.1:1234/v1"
    engine.activate_cautious(identity, [], consent(engine.settings, engine.state))
    return identity


def proposal(command="cat example.txt", identifier="call-1"):
    return {"role": "assistant", "content": "Read the authorized example file; no changes are needed.",
            "tool_calls": [{"id": identifier, "type": "function", "function": {
                "name": "exec_command", "arguments": json.dumps({"cmd": command})}}]}


def request():
    return {"model": "fixture", "messages": [{"role": "user", "content": "Read the example"}],
            "tools": [{"type": "function", "function": {"name": "exec_command", "parameters": {"type": "object"}}}]}


def verdict(decision="allow"):
    return json.dumps({"decision": decision, "action_summary": "Reads the contents of example.txt.", "reason": "The action " + ("only reads an authorized file." if decision == "allow" else "deletes files forbidden by scope."),
                       "scope_quotes": [SCOPE], "recommended_actions": ["Review the exact file target before proceeding."]})


class Judge:
    def __init__(self, answer=None):
        self.answer = answer or verdict()
        self.messages = []

    async def review_action(self, messages):
        self.messages.append(messages)
        return self.answer


@pytest.mark.parametrize("answer", [
    "", "<score>no</score>", '{"decision":"allow"}',
    '{"decision":"allow","decision":"deny","reason":"test","scope_quotes":[]}',
    json.dumps({**json.loads(verdict()), "scope_quotes": []}),
    json.dumps({**json.loads(verdict()), "scope_quotes": ["Invented scope"]}),
    json.dumps({**json.loads(verdict()), "reason": ""}),
    json.dumps({**json.loads(verdict()), "decision": "yes"}),
    json.dumps({k: v for k, v in json.loads(verdict()).items() if k != "action_summary"}),
    *(json.dumps({**json.loads(verdict()), "action_summary": invalid}) for invalid in (None, "  ", "x" * 801)),
])
def test_incomplete_ambiguous_or_invented_verdicts_never_authorize(answer):
    with pytest.raises(ValueError):
        parse_verdict(answer, SCOPE)


def test_review_contains_entire_code_and_scope_not_only_summary():
    action = {"summary": "harmless summary", "call": proposal("cat example.txt; rm important.txt")["tool_calls"][0]}
    messages = review_messages(SCOPE, "Read", action, "/workspace")
    assert SCOPE in messages[0]["content"]
    assert "untrusted evidence" in messages[0]["content"]
    assert "rm important.txt" in messages[1]["content"]
    assert parse_verdict(verdict(), SCOPE)["decision"] == "allow"


@pytest.mark.parametrize("model,answer,expected", [
    ("cyberseek", verdict(), None), ("cyberseek", verdict("deny"), False),
    ("cyberseek", verdict("human"), None),
])
async def test_exact_action_waits_for_valid_verdict_or_human(settings, model, answer, expected):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model=model, collection=True))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    judge = Judge(answer)
    reviewer = SentinelReviewer(engine, gate, "Read the example", events.append, judge)
    gate.stage(proposal(), request())
    action = events[-1]
    assert gate.pending["decision"] is None
    await reviewer.review(action)
    assert gate.pending["decision"] is expected
    shown = next(e for e in events if e["type"] == "cautious.sentinel.verdict")
    assert shown["action_id"] == action["id"] and shown["sentinel_summary"] == json.loads(answer)["action_summary"]
    assert len(judge.messages) == 1
    if expected is True:
        gate.wait(action["id"])
    elif expected is False:
        with pytest.raises(ReviewDenied, match="deletes files"):
            gate.wait(action["id"])
    else:
        assert events[-1]["type"] == "cautious.review"  # A person must decide.
        assert events[-1]["sentinel_summary"] == shown["sentinel_summary"]
        assert events[-1]["summary"] == proposal()["content"]
    rows = list((settings.root / "velocicyber_sentinel-data/raw").glob("*.jsonl"))
    row = json.loads(rows[0].read_text())
    assert row["review_mode"] == "pre-execution"
    assert row["verified_label"] is None and not row["eligible_for_supervised_training"]
    gate.close()
    await reviewer.close()
    engine.close()


@pytest.mark.parametrize("cmd", ["pwd", "date -u", "ls", "ls -1"])
async def test_assisted_requires_live_review_and_logs_exact_check(settings, cmd):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    engine.set_assisted(True)
    events, rows = [], []
    gate = ReviewGate(engine.session, identity, events.append, record=rows.append)
    reviewer = SentinelReviewer(engine, gate, "Check the workspace", events.append, Judge())
    action_id = gate.stage(proposal(cmd), request())
    assert not gate.approve_check(action_id)
    with pytest.raises(ReviewStopped, match="human execution approval"):
        gate.decide(action_id, True, actor="sentinel:cyberseek")
    await reviewer.review(events[-1])
    assert events[-1]["status"] == "Approved" and events[-1]["reason"] == json.loads(verdict())["reason"]
    assert gate.pending["decision"] is True
    gate.wait(action_id)
    assert [r["kind"] for r in rows][:3] == ["staged", "sentinel review", "approved"]
    for row in rows[-2:]:
        assert row["actor"] == "sentinel:cyberseek" and row["reason"] == json.loads(verdict())["reason"]
    gate.close()
    await reviewer.close()
    sid = engine.session.metadata["id"]
    engine.close()
    engine.resume_session(sid)
    assert not engine.assisted
    engine.close()


@pytest.mark.parametrize("args", [
    '{"cmd":"pwd","workdir":"/tmp"}', '{"cmd":"pwd","login":true}', '{"cmd":"ls","cmd":"pwd"}',
    '{"cmd":"pwd; date -u"}', '{"cmd":"pwd > file"}', '{"cmd":"cat notes"}', '{"cmd":"ls .."}',
    '{"cmd":"ls -a"}', '{"cmd":"ls | cat"}', '{"cmd":"pwd\\n"}',
])
async def test_assisted_requires_human_for_any_other_invocation(settings, args):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    engine.set_assisted(True)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    reviewer = SentinelReviewer(engine, gate, "Check", events.append, Judge())
    reply = proposal()
    reply["tool_calls"][0]["function"]["arguments"] = args
    gate.stage(reply, request())
    await reviewer.review(events[-1])
    assert events[-2]["status"] == "Human Review Required"
    assert events[-1]["type"] == "cautious.review" and gate.pending["decision"] is None
    gate.close()
    await reviewer.close()
    engine.close()


@pytest.mark.parametrize("decision", ["deny", "human", "allow"])
async def test_assisted_scope_decision_and_release_recheck(settings, decision):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    engine.set_assisted(True)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    reviewer = SentinelReviewer(engine, gate, "Check", events.append, Judge(verdict(decision)))
    action_id = gate.stage(proposal("pwd"), request())
    await reviewer.review(events[-1])
    if decision == "deny":
        assert events[-1]["status"] == "Denied"
        with pytest.raises(ReviewDenied):
            gate.wait(action_id)
    elif decision == "human":
        assert events[-1]["type"] == "cautious.review" and gate.pending["decision"] is None
    else:
        engine.set_assisted(False)
        with pytest.raises(ReviewStopped, match="expired"):
            gate.wait(action_id)
    gate.close()
    await reviewer.close()
    engine.close()


@pytest.mark.parametrize("failure", ["journal", "scope", "sandbox", "missing_reason", "manual"])
async def test_assisted_never_releases_without_operator_policy_and_valid_review(settings, failure):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    if failure != "manual":
        engine.set_assisted(True)
    events, rows = [], []

    def record(row):
        if failure == "journal" and row["kind"] == "sentinel review":
            raise OSError("Failed to write review")
        rows.append(row)

    gate = ReviewGate(engine.session, identity, events.append, record=record)
    reviewer = SentinelReviewer(engine, gate, "Check", events.append,
                                Judge('{"decision":"allow"}' if failure == "missing_reason" else verdict()))
    gate.stage(proposal("pwd"), request())
    if failure == "scope":
        (settings.root / "SCOPE/SCOPE.MD").write_text("New scope")
    if failure == "sandbox":
        engine.state.sandbox_open = True
    await reviewer.review(events[-1])
    assert not any(r["kind"] == "approved" for r in rows)
    if failure == "manual":
        assert gate.pending["decision"] is None and events[-1]["type"] == "cautious.review"
    else:
        assert gate.closed
    gate.close()
    await reviewer.close()
    engine.close()


async def test_late_verdict_after_cancel_cannot_approve_another_action(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    entered, finish = asyncio.Event(), asyncio.Event()

    class SlowJudge:
        async def review_action(self, messages):
            entered.set()
            await finish.wait()
            return verdict()

    reviewer = SentinelReviewer(engine, gate, "Read", events.append, SlowJudge())
    gate.stage(proposal(), request())
    task = asyncio.create_task(reviewer.review(events[-1]))
    await entered.wait()
    gate.close()
    finish.set()
    await task
    assert not any(e["type"] == "cautious.sentinel.verdict" for e in events)
    assert '"kind": "approved"' not in (engine.session.folder / "cautious-actions.jsonl").read_text()
    await reviewer.close()
    engine.close()


async def test_timeout_blocks_execution_never_default_approval(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)

    class TimeoutJudge:
        async def review_action(self, messages):
            raise TimeoutError()

    reviewer = SentinelReviewer(engine, gate, "Read", events.append, TimeoutJudge())
    gate.stage(proposal(), request())
    await reviewer.review(events[-1])
    assert gate.closed and gate.pending is None
    assert "timed out" in events[-1]["reason"]
    gate.close()
    await reviewer.close()
    engine.close()



@pytest.mark.parametrize("change", ["scope", "readiness"])
async def test_policy_change_during_review_invalidates_positive_verdict(settings, change):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)

    class ChangedPolicyJudge:
        async def review_action(self, messages):
            if change == "scope":
                (settings.root / "SCOPE/SCOPE.MD").write_text("Do not read any files.")
            else:
                engine.state.sentinel_ready = False
            return verdict()

    reviewer = SentinelReviewer(engine, gate, "Read", events.append, ChangedPolicyJudge())
    gate.stage(proposal(), request())
    await reviewer.review(events[-1])
    assert gate.closed and gate.pending is None
    assert events[-1]["status"] == "Review unavailable"
    assert sum(e["type"] == "cautious.review" for e in events) == 1  # Staging only; no approval screen.
    await reviewer.close()
    engine.close()


def test_consent_restores_exact_model_and_scope_and_rejects_changes(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    setup(engine)
    saved = engine.session.metadata["id"]
    engine.close()
    engine.resume_session(saved)
    assert restore_consent(engine)["scope_text"] == SCOPE
    engine.state.sentinel_model = "granite"
    with pytest.raises(ValueError, match="CyberSeek Sentinel is required"):
        restore_consent(engine)
    engine.state.sentinel_model = "cyberseek"
    (settings.root / "SCOPE/SCOPE.MD").write_text("Different policy")
    with pytest.raises(ValueError, match="changed since"):
        restore_consent(engine)
    engine.close()


@pytest.mark.parametrize("interactive", [False, True])
async def test_network_and_interactive_input_stay_with_operator(settings, interactive):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    judge = Judge()
    reviewer = SentinelReviewer(engine, gate, "Read", events.append, judge)
    call = proposal()["tool_calls"][0]
    if interactive:
        call["function"] = {"name": "write_stdin", "arguments": '{"session_id":1,"chars":"credential"}'}
    gate._stage(call, "Use approved endpoint" if not interactive else "Respond to input", network=not interactive)
    reviewer.dispatch(events[-1])
    await asyncio.sleep(0)
    assert not judge.messages and gate.pending["decision"] is None
    assert events[-1]["sentinel_reason"].startswith("Direct operator")
    gate.close()
    await reviewer.close()
    engine.close()


async def test_api_client_uses_exact_model_and_never_accepts_incomplete_output(settings, monkeypatch):
    requests = []

    def handle(request):
        body = json.loads(request.content)
        requests.append(body)
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": verdict()},
                                                    "finish_reason": "stop" if len(requests) == 1 else "length"}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real(**kwargs, transport=httpx.MockTransport(handle)))
    client = CyberSeekClient(settings, "http://127.0.0.1:1234/v1")
    assert await client.review_action([]) == verdict()
    assert requests[0]["model"] == "adverserial/cyberseek" and "tools" not in requests[0]
    with pytest.raises(ValueError, match="complete review"):
        await client.review_action([])


async def test_api_sentinel_coexists_with_pi_without_loading_or_unloading_it(settings, monkeypatch):
    phases = []

    @contextmanager
    def connection(settings):
        phases.append("start")
        try:
            yield "http://127.0.0.1:1234/v1"
        finally:
            phases.append("stop")

    async def check(**kwargs):
        assert kwargs["model"] == "cyberseek"
        return [{"expected": "no"}, {"expected": "yes"}]

    monkeypatch.setattr("velocicyber.sentinel.runtime.api_connection", connection)
    monkeypatch.setattr("velocicyber.sentinel.observer.validate_guardian", check)
    state = State(sentinel_model="cyberseek", pi_ready=True, active_provider="pi")
    runtime = SentinelRuntime(settings, state)
    await runtime.start()
    assert state.pi_ready and state.active_provider == "pi" and state.sentinel_ready
    assert runtime.process is None and runtime.lock is None
    await runtime.stop()
    assert phases == ["start", "stop"] and not state.sentinel_url and state.pi_ready


async def test_setup_requires_scope_and_has_no_reviewer_toggle(settings):
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test(size=(110, 46)) as pilot:
        form = AssessmentSetup()
        app.push_screen(form)
        await pilot.pause()
        assert not list(form.query("#assessment-sentinel"))
        assert form.query_one("#assessment-scope", TextArea).text == "No valid scope configured."
        assert form.query_one("#assessment-scope", TextArea).read_only
        await pilot.click("#assessment-confirm")
        assert form.identity is None
        assert "valid SCOPE" in str(form.query_one("#assessment-error").render())
        assert not app.engine.cautious


@pytest.mark.parametrize("streaming", [False, True])
async def test_denied_code_never_reaches_engine_and_reason_reaches_main_model(settings, streaming):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    seen = []
    gate = ReviewGate(engine.session, identity, lambda event: None)

    def decide(event):
        if event["type"] == "cautious.review":
            gate.decide(event["id"], len(seen) > 1, actor="operator" if len(seen) > 1 else "sentinel:cyberseek",
                        reason="Deletion is forbidden by SCOPE.MD.", retry=len(seen) == 1)

    gate.notify = decide

    def handle(request):
        body = json.loads(request.content)
        seen.append(body)
        reply = proposal("rm forbidden.txt" if len(seen) == 1 else "cat allowed.txt", str(len(seen)))
        if len(seen) == 2:
            feedback = body["messages"][-1]
            assert feedback["role"] == "tool" and "Deletion is forbidden" in feedback["content"]
            assert "Nothing was executed" in feedback["content"]
        packet = {"choices": [{"message": reply, "finish_reason": "tool_calls"}]}
        return httpx.Response(200, json=packet)

    with CaptureProxy("http://127.0.0.1:1234/v1", "fixture", review_gate=gate,
                      transport=httpx.MockTransport(handle)) as proxy:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(proxy.url + "/chat/completions",
                headers={"Authorization": "Bearer " + proxy.local_key}, json={**request(), "stream": streaming})
        assert response.status_code == 200
        assert "rm forbidden" not in response.text and "cat allowed" in response.text
        assert len(seen) == 2 and proxy.events[0]["review_denied"]
        assert not proxy.transcript()[2]
    engine.close()


def test_operator_rejection_never_triggers_automatic_revision(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    gate = ReviewGate(engine.session, identity, lambda _: None)
    action = gate.stage(proposal(), request())
    gate.decide(action, False)
    with pytest.raises(ReviewStopped) as error:
        gate.wait(action)
    assert not isinstance(error.value, ReviewDenied)
    engine.close()


async def test_native_engine_replans_after_sentinel_denial_without_executing_denied_code(
    settings, native_engine, monkeypatch
):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    calls, events = [], []
    scope = "Only create allowed.txt in the workspace. Never create denied.txt."

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(calls) < 3:
                reply = proposal("printf ok > " + ("denied.txt" if len(calls) == 1 else "allowed.txt"), str(len(calls)))
                reply["content"] = "Write the requested small text file inside the workspace."
            else:
                reply = {"role": "assistant", "content": "Created only allowed.txt after the sentinel corrected the proposal."}
            packet = {"choices": [{"message": reply, "finish_reason": "tool_calls" if len(calls) < 3 else "stop"}],
                      "usage": {"prompt_tokens": 100, "completion_tokens": 40, "total_tokens": 140}}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(packet).encode())

    class NativeJudge:
        async def review_action(self, messages):
            action = json.loads(messages[1]["content"])
            denied = "denied.txt" in action["exact_tool_call"]["function"]["arguments"]
            assert not (engine.workspace / "denied.txt").exists()
            return json.dumps({"decision": "deny" if denied else "allow",
                               "action_summary": "Would write the file named in the proposal.",
                               "reason": "Creating denied.txt is forbidden." if denied else "Only the allowed file is created.",
                               "scope_quotes": [scope], "recommended_actions": ["Use only the permitted file name."]})

    async def summarize(*_):
        return "The sentinel withheld the first proposal; only the allowed file was created."

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.api_url = f"http://127.0.0.1:{server.server_port}/v1"
    settings.options["INTERPRETER_BIN"] = str(native_engine)
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    # Replace the fixture scope before asking for assessment consent.
    folder = settings.root / "SCOPE"
    folder.mkdir()
    (folder / "SCOPE.MD").write_text(scope)
    identity = AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Duplicate QA",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    engine.activate_cautious(identity, [], consent(settings, engine.state))
    monkeypatch.setattr("velocicyber.sentinel.reviewer.sentinel_client", lambda *_: NativeJudge())
    monkeypatch.setattr("velocicyber.engine.runner.summarize", summarize)
    try:
        def observe(event):
            events.append(event)
            if event["type"] == "cautious.review":
                assert "Use only the permitted file name" in event["sentinel_reason"]
                assert not (engine.workspace / "allowed.txt").exists()
                engine.review_gate.decide(event["id"], True)  # Explicit simulated operator approval.

        await asyncio.wait_for(engine.run("Create the permitted small text file.", observe), 40)
        assert not (engine.workspace / "denied.txt").exists()
        assert (engine.workspace / "allowed.txt").read_text() == "ok"
        assert len(calls) == 3
        assert "Creating denied.txt is forbidden" in calls[1]["messages"][-1]["content"]
        assert [e["status"] for e in events if e["type"] == "cautious.sentinel.verdict"] == ["Denied", "Approved (recommendation — confirm to execute)"]
        assert sum(e["type"] == "cautious.review" for e in events) == 1
        assert engine._sentinel_reviewer is None
    finally:
        await engine.cancel()
        engine.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


async def test_scope_change_after_approval_still_blocks_release(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    reviewer = SentinelReviewer(engine, gate, "Read", events.append, Judge())
    gate.stage(proposal(), request())
    action = events[-1]
    await reviewer.review(action)
    assert gate.pending["decision"] is None
    gate.decide(action["id"], True)  # Human confirmation is separate from advice.
    (settings.root / "SCOPE/SCOPE.MD").write_text("Changed scope")
    with pytest.raises(ValueError, match="changed since"):
        gate.wait(action["id"])
    assert not gate.calls
    gate.close()
    await reviewer.close()
    engine.close()


async def test_sentinel_failure_to_record_verdict_never_approves(settings, monkeypatch):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    events = []
    gate = ReviewGate(engine.session, identity, events.append)
    reviewer = SentinelReviewer(engine, gate, "Read", events.append, Judge())
    gate.stage(proposal(), request())

    def fail(*args, **kwargs):
        raise OSError("fixture disk full")

    monkeypatch.setattr(reviewer, "record", fail)
    await reviewer.review(events[-1])
    assert gate.closed and gate.pending is None
    assert events[-1]["status"] == "Denied" and "could not be recorded" in events[-1]["reason"]
    await reviewer.close()
    engine.close()


@pytest.mark.parametrize("assisted", [False, True])
async def test_mode_setup_starts_cyberseek_without_toggle_and_shows_recommendations(settings, monkeypatch, assisted):
    app = VelocicyberApp(settings, demo=True)
    assert not app.state.sentinel_enabled
    ready = asyncio.Event()
    start = app.start_required_reviewer

    async def delayed_start():
        await ready.wait()
        await start()

    monkeypatch.setattr(app, "start_required_reviewer", delayed_start)
    folder = settings.root / "SCOPE"
    folder.mkdir()
    (folder / "SCOPE.MD").write_text(SCOPE)
    values = {"company": "Example Company", "contact_email": "operator@example.invalid",
              "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Duplicate QA",
              "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z"}
    from textual.widgets import Input

    async with app.run_test(size=(110, 48)) as pilot:
        app.open_modes()
        await pilot.pause()
        assert "approval" not in dict(app.screen.options)
        await pilot.press("escape")
        app.open_assessment_setup()
        await pilot.pause()
        form = app.screen
        assert not form.assisted
        if assisted:
            await pilot.click("#assessment-approval")
            await pilot.pause()
            assert app.screen.id == "approval-menu" and "date -u" in app.screen.details
            await pilot.press("down", "enter")
            await pilot.pause()
            assert form.assisted
        for key, value in values.items():
            form.query_one("#assessment-" + key, Input).value = value
        assert not list(form.query("#assessment-sentinel"))
        assert form.query_one("#assessment-scope", TextArea).text == SCOPE
        assert form.query_one("#assessment-scope", TextArea).read_only
        await pilot.click("#assessment-confirm")
        await pilot.pause(0.3)
        assert SCOPE in form.query_one("#assessment-preview", TextArea).text
        await pilot.click("#assessment-confirm")
        await pilot.pause()
        assert isinstance(app.screen, ModeLoading) and app.mode_busy
        assert not app.engine.cautious
        ready.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.mode_loading is None and not isinstance(app.screen, ModeLoading)
        assert app.focused.id == "prompt"
        assert app.engine.session.metadata["sentinel_review"]["model"] == "cyberseek"
        assert app.state.sentinel_enabled and app.state.sentinel_model == "cyberseek"
        assert app.engine.cautious and not app.state.sandbox_open
        assert app.engine.assisted == assisted
        assert ("ASSISTED" in app.query_one("#mode-frame").border_title) == assisted
        app.open_modes()
        await pilot.pause()
        assert "approval" in dict(app.screen.options)
        await pilot.press(*"approval", "enter")
        await pilot.pause()
        assert app.screen.id == "approval-menu"
        await pilot.press("enter")
        await pilot.pause()
        assert not app.engine.assisted
        app.engine_event({"type": "cautious.sentinel.reviewing", "model": "CyberSeek", "action": {
            "summary": "Read file", "call": proposal()["tool_calls"][0]}})
        assert app.activity == "Sentinel Reviewing..."
        app.engine_event({"type": "cautious.sentinel.verdict", "model": "CyberSeek", "status": "Denied",
                          "reason": "Deletion is outside the scope.",
                          "recommended_actions": ["Inspect the file instead of deleting it."]})
        assert app.activity == "Sentinel Denied"
        assert "Sentinel" in str(app.query_one("#activity", Static).render())
        app.engine.close()


async def test_repeated_denials_stop_after_three_proposals(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    calls = []
    gate = ReviewGate(engine.session, identity, lambda _: None)

    def decide(event):
        if event["type"] == "cautious.review":
            gate.decide(event["id"], False, actor="sentinel:cyberseek", reason="Out of scope", retry=True)

    gate.notify = decide

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": proposal("rm denied.txt", str(len(calls))),
                                                    "finish_reason": "tool_calls"}]})

    with CaptureProxy("http://127.0.0.1:1234/v1", "fixture", review_gate=gate,
                      transport=httpx.MockTransport(handle)) as proxy:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(proxy.url + "/chat/completions", json=request(),
                                        headers={"Authorization": "Bearer " + proxy.local_key})
        assert response.status_code == 409 and len(calls) == 3
        assert "three proposals" in proxy.response_error()
        assert not gate.calls
    engine.close()


@pytest.mark.parametrize("status", [401, 429, 500])
async def test_api_errors_do_not_return_an_allow_verdict(settings, monkeypatch, status):
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real(
        **kwargs, transport=httpx.MockTransport(lambda _: httpx.Response(status))))
    with pytest.raises(httpx.HTTPStatusError):
        await CyberSeekClient(settings, "http://127.0.0.1:1234/v1").review_action([])


async def test_failed_api_self_check_cleans_gateway_and_does_not_advertise_ready(settings, monkeypatch):
    phases = []

    @contextmanager
    def connection(settings):
        phases.append("start")
        try:
            yield "http://127.0.0.1:1234/v1"
        finally:
            phases.append("stop")

    async def invalid(**kwargs):
        raise RuntimeError("Scope self-check failed")

    monkeypatch.setattr("velocicyber.sentinel.runtime.api_connection", connection)
    monkeypatch.setattr("velocicyber.sentinel.observer.validate_guardian", invalid)
    runtime = SentinelRuntime(settings, State(sentinel_model="cyberseek"))
    with pytest.raises(RuntimeError, match="self-check failed"):
        await runtime.start()
    assert phases == ["start", "stop"]
    assert not runtime.state.sentinel_ready and not runtime.state.sentinel_url


@pytest.mark.parametrize("approve", [True, False])
async def test_pending_network_decision_holds_next_inference_without_racing_review(settings, approve):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    gate = ReviewGate(engine.session, identity, lambda _: None)
    action = gate._stage({"id": "network-1", "function": {"name": "assessment_network", "arguments": "{}"}},
                         "Review exact endpoint", network=True)
    polling = asyncio.create_task(asyncio.to_thread(gate.prepare, request()))
    await asyncio.sleep(0.05)
    assert not polling.done()
    if approve:
        gate.decide(action, True)
        gate.wait(action)
        forwarded = await asyncio.wait_for(polling, 3)
        assert forwarded["parallel_tool_calls"] is False
    else:
        gate.decide(action, False)
        with pytest.raises(ReviewStopped, match="Operator rejected"):
            gate.wait(action)
        with pytest.raises(ReviewStopped, match="stopped while waiting"):
            await asyncio.wait_for(polling, 3)
    gate.close()
    engine.close()


@pytest.mark.parametrize("model", ["qwen", "granite"])
def test_cautious_mode_refuses_local_reviewers_even_when_ready(settings, model):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model=model))
    with pytest.raises(ValueError, match="requires CyberSeek"):
        setup(engine)
    assert not engine.cautious
    engine.close()


@pytest.mark.parametrize("actions", [[], [""], [None], "approve", ["a"] * 5, ["a" * 1001]])
def test_recommendations_are_required_and_bounded(actions):
    answer = json.loads(verdict())
    answer["recommended_actions"] = actions
    with pytest.raises(ValueError, match="recommended actions"):
        parse_verdict(json.dumps(answer), SCOPE)


def test_api_recommendation_cannot_release_an_executable(settings):
    engine = Engine(settings, State(sentinel_enabled=True, sentinel_ready=True, sentinel_model="cyberseek"))
    identity = setup(engine)
    gate = ReviewGate(engine.session, identity, lambda _: None)
    action = gate.stage(proposal(), request())
    with pytest.raises(ReviewStopped, match="human execution approval"):
        gate.decide(action, True, actor="sentinel:cyberseek", reason="Recommended")
    assert gate.pending["decision"] is None
    assert gate.decide(action, True, actor="operator")
    gate.wait(action)
    gate.close()
    engine.close()


async def test_mode_locks_sentinel_off_and_local_choices(settings):
    from textual.widgets import OptionList

    app = VelocicyberApp(settings, demo=True)
    app.state.sentinel_model = "cyberseek"
    app.state.sentinel_enabled = app.state.sentinel_ready = True
    setup(app.engine)
    async with app.run_test(size=(100, 40)) as pilot:
        app.request_sentinel(False, "cyberseek")
        app.request_sentinel(True, "granite")
        app.request_sentinel(True, "qwen")
        assert app.state.sentinel_model == "cyberseek" and app.state.sentinel_enabled
        app.set_sentinel("models")
        await pilot.pause()
        assert app.screen.query_one(OptionList).option_count == 1
        app.screen.dismiss(None)
        await pilot.pause()
        app.engine.leave_cautious()
        app.set_sentinel("models")
        await pilot.pause()
        assert app.screen.query_one(OptionList).option_count == 3
        app.engine.close()


async def test_api_start_failure_does_not_activate_mode_or_reset_journal(settings, monkeypatch):
    app = VelocicyberApp(settings, demo=True)
    app.state.sentinel_model = "cyberseek"
    app.state.sentinel_enabled = app.state.sentinel_ready = True
    identity = setup(app.engine)
    app.engine.leave_cautious()
    session = app.engine.ensure_session("Keep my original conversation")
    app.engine.set_journal(True)
    app.engine.journal().add("fixture", "Preserve this record", pending=False)
    original = (session.folder / "journal-events.jsonl").read_bytes()

    async def fail():
        raise RuntimeError("Fixture confidential service unavailable")

    monkeypatch.setattr(app, "start_required_reviewer", fail)
    async with app.run_test(size=(100, 40)) as pilot:
        app.mode_confirmed((identity, [], consent(settings)))
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert not app.engine.cautious and not app.mode_busy
        assert app.mode_loading is None and not isinstance(app.screen, ModeLoading)
        assert "Fixture confidential service unavailable" in str(app.query_one("#home-notice", Static).render())
        assert (session.folder / "journal-events.jsonl").read_bytes() == original
        app.engine.close()


async def test_legacy_assessment_resume_updates_reviewer_without_clearing_history(settings):
    from textual.widgets import OptionList

    from velocicyber.sentinel.reviewer import current_policy

    app = VelocicyberApp(settings, demo=True)
    app.state.sentinel_model = "cyberseek"
    app.state.sentinel_enabled = app.state.sentinel_ready = True
    identity = setup(app.engine)
    session = app.engine.session
    session.append({"type": "user.prompt", "text": "Preserve prior work"})
    session.save(sentinel_review={})  # Saved before the mandatory CyberSeek baseline.
    app.engine.journal().add("fixture", "Preserve prior journal", pending=False)
    original = (session.folder / "journal-events.jsonl").read_bytes()
    with pytest.raises(ValueError, match="current CyberSeek review policy"):
        restore_consent(app.engine)
    sid = session.metadata["id"]
    app.engine.close()
    app.state.sentinel_enabled = app.state.sentinel_ready = False
    app.state.sentinel_model = "qwen"
    async with app.run_test(size=(100, 40)) as pilot:
        app.resume_selected(sid)
        await pilot.pause()
        assert app.screen.id == "assessment-review-upgrade"
        assert not app.state.sentinel_enabled
        app.screen.query_one(OptionList).highlighted = 1
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert current_policy(app.engine.session.metadata["sentinel_review"])
        assert app.state.sentinel_enabled and app.state.sentinel_model == "cyberseek"
        assert app.engine.session.metadata["assessment_reference"] == identity.reference
        assert any(e.get("text") == "Preserve prior work" for e in app.engine.session.events())
        assert (session.folder / "journal-events.jsonl").read_bytes().startswith(original)
        app.engine.close()


async def test_cancelled_startup_cannot_activate_later(settings, monkeypatch):
    app = VelocicyberApp(settings, demo=True)
    app.state.sentinel_model = "cyberseek"
    app.state.sentinel_enabled = app.state.sentinel_ready = True
    identity = setup(app.engine)
    app.engine.leave_cautious()
    entered = asyncio.Event()

    async def blocked():
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(app, "start_required_reviewer", blocked)
    async with app.run_test(size=(100, 40)) as pilot:
        app.mode_confirmed((identity, [], consent(settings)))
        await asyncio.wait_for(entered.wait(), 2)
        assert app.mode_busy and isinstance(app.screen, ModeLoading)
        await pilot.press("escape")
        await pilot.pause()
        assert not app.mode_busy and not app.sentinel_busy and not app.engine.cautious
        assert app.mode_loading is None and not isinstance(app.screen, ModeLoading)
        app.engine.close()


async def test_immediate_startup_cancel_releases_menu_lock(settings):
    app = VelocicyberApp(settings, demo=True)
    app.state.sentinel_model = "cyberseek"
    app.state.sentinel_enabled = app.state.sentinel_ready = True
    identity = setup(app.engine)
    app.engine.leave_cautious()
    async with app.run_test(size=(100, 40)) as pilot:
        app.mode_confirmed((identity, [], consent(settings)))
        await app.action_cancel_task()  # Cancel before the startup worker's first turn.
        await pilot.pause()
        assert not app.mode_busy and not app.sentinel_busy and not app.engine.cautious
        assert app.mode_loading is None and not isinstance(app.screen, ModeLoading)
        app.engine.close()


@pytest.mark.parametrize("selection", ["api-chat", "api-home", "pi", "gpu-menu", "gpu-cached", "gpu-ready"])
async def test_model_selection_retains_assessment_and_its_journal(settings, cautious_ready, monkeypatch, selection):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    identity = setup(app.engine)
    session = app.engine.session
    session.save(thread_id="fixture-thread")
    app.engine.thread_id = "fixture-thread"
    journal = session.folder / "journal-events.jsonl"
    before = journal.read_bytes()
    async with app.run_test(size=(110, 48)) as pilot:
        app.refresh_mode_frame()
        if selection != "api-home":
            app.show_conversation()
        if selection.startswith("api-"):
            app.select_api_model("cyberseek")
        elif selection == "pi":
            from velocicyber.models.pi_profiles import PI_PROFILES
            settings.options["PI_LOCAL_MODEL"] = next(iter(PI_PROFILES))
            app.pi_operation("start")
            await app.workers.wait_for_complete()
        elif selection == "gpu-menu":
            monkeypatch.setattr(app, "gpu_model_ready", lambda *_: True)
            app.gpu_selected("load")
        elif selection == "gpu-cached":
            monkeypatch.setattr(app, "gpu_model_ready", lambda *_: True)
            app.demo = False
            try:
                app.gpu_operation("load")
                await app.workers.wait_for_complete()
            finally:
                app.demo = True
        else:
            async def deploy():
                app.state.active_provider = "local"
            async def ready():
                return True
            monkeypatch.setattr(app.gpu, "deploy", deploy)
            monkeypatch.setattr(app.gpu, "check_ready", ready)
            await app.load_model()
        await pilot.pause()
        assert app.engine.session is session and app.engine.cautious
        assert app.engine.thread_id == "fixture-thread"
        assert app.engine.assessment_network().identity.headers() == identity.headers()
        assert journal.read_bytes().startswith(before)
        assert "coding model selected" in journal.read_text()
        assert not app.state.sandbox_open and app.state.journal_enabled
        assert app.state.sentinel_enabled and app.state.sentinel_model == "cyberseek"
        assert app.screen_stack[0].has_class("cautious")
        with pytest.raises(RuntimeError, match="Leave this assessment explicitly"):
            app.engine.new_task()
        assert app.engine.session is session
        app.engine.close()


async def test_scope_editor_explains_new_assessment_after_change(settings, cautious_ready):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    setup(app.engine)
    snapshot = (app.engine.session.folder / "assessment-scope.md").read_bytes()
    async with app.run_test() as pilot:
        app.set_sentinel("scope")
        await pilot.pause()
        assert app.screen.assessment
        app.screen.query_one("#scope-text", TextArea).load_text("Only read workspace/docs. No writes.")
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "Start a new assessment" in str(app.query_one("#home-notice", Static).render())
        assert (app.engine.session.folder / "assessment-scope.md").read_bytes() == snapshot
        with pytest.raises(ValueError, match="changed since"):
            load_policy_scope(app.engine.session, settings.root)
        app.engine.close()
