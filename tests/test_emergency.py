"""Emergency policy, UI and native-engine fixtures; no paid APIs or cloud resources."""

import asyncio
import hashlib
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from textual.widgets import Input, Static, TextArea

from velocicyber.cautious.emergency import MODELS, EmergencyGate
from velocicyber.cautious.identity import (
    EMERGENCY_MODE,
    MODE,
    AssessmentIdentity,
    emergency_defaults,
    utc_instant,
)
from velocicyber.cautious.review import ReviewStopped
from velocicyber.engine.runner import Engine
from velocicyber.models.gpu_profiles import CYBER_FROST_35B_REPO, MOG_SEC_REPO
from velocicyber.models.pi_profiles import PI_MODEL_REPO
from velocicyber.sentinel.reviewer import consent, current_policy
from velocicyber.state import State
from velocicyber.ui.app import VelocicyberApp
from velocicyber.ui.cautious import ActionReview, AssessmentSetup


@pytest.fixture
def identity():
    return AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261204", "source_ips": "192.0.2.7", "environment": "Incident duplicate",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })


@pytest.fixture
def emergency(settings, identity, cautious_ready):
    settings.local_model = MOG_SEC_REPO
    engine = Engine(settings, State(active_provider="local", model_ready=True))
    cautious_ready(engine)
    engine.activate_cautious(identity, [], mode=EMERGENCY_MODE)
    yield engine
    engine.close()


def call(number=1):
    return {"role": "assistant", "content": "Record a small fixture file within the workspace.",
            "tool_calls": [{"id": "fixture-" + str(number), "type": "function", "function": {
                "name": "exec_command", "arguments": json.dumps({"cmd": "printf fixture > example.txt"})}}]}


def request():
    return {"messages": [], "tools": [{"type": "function", "function": {"name": "exec_command"}}]}


def make_gate(engine, events):
    gate = EmergencyGate(engine.session, engine.assessment_network().identity, events.append,
                         record=lambda row: engine.journal().add(row["kind"], row["action"]["summary"], pending=False))
    gate.validate_release = engine.validate_emergency_release
    return gate


def test_defaults_use_actual_utc_date_across_local_midnight_and_never_infer_end():
    values = emergency_defaults(datetime(2026, 12, 31, 22, 15, 9, tzinfo=timezone(timedelta(hours=-5))))
    assert values == {"reference": "SEC-20270101", "utc_window": "2027-01-01T03:15:09Z / "}
    assert set(values) == {"reference", "utc_window"}


def test_continuous_actions_record_intent_before_release_and_keep_purposes(emergency):
    events = []
    gate = make_gate(emergency, events)
    for number in (1, 2):
        action = gate.stage(call(number), request())
        assert gate.pending["decision"] is True
        assert gate.pending["actor"] == "operator-mode-policy"
        gate.wait(action)
        gate.prepare({"messages": [{"role": "tool", "tool_call_id": "fixture-" + str(number),
                                    "content": "Process exited with code 0\nOutput:\nSaved"}]})
    assert not any(event["type"] == "cautious.review" for event in events)
    assert sum(event["type"] == "emergency.action.staged" for event in events) == 2
    rows = [json.loads(x) for x in (emergency.session.folder / "cautious-actions.jsonl").read_text().splitlines()]
    assert [r["kind"] for r in rows] == ["staged", "approved", "released — execution result pending", "result reported by engine"] * 2
    assert all(r["assessment"] == emergency.assessment_network().identity.inputs() for r in rows)
    assert "Record a small fixture" in emergency.journal().path.read_text()
    gate.close()


@pytest.mark.parametrize("change", ["scope", "sentinel", "journal", "sandbox", "model", "mode", "window"])
def test_changed_authorization_blocks_release(emergency, monkeypatch, change):
    gate = make_gate(emergency, [])
    if change == "scope":
        (emergency.settings.root / "SCOPE/SCOPE.MD").write_text("Changed scope.")
    elif change == "sentinel":
        emergency.state.sentinel_ready = False
    elif change == "journal":
        emergency.state.journal_enabled = False
    elif change == "sandbox":
        emergency.state.sandbox_open = True
    elif change == "model":
        emergency.state.active_provider = "api"
    elif change == "mode":
        emergency.session.save(mode=MODE)
    else:
        def expired(*_):
            raise ValueError("window expired")
        monkeypatch.setattr(AssessmentIdentity, "check_window", expired)
    with pytest.raises((ValueError, RuntimeError)):
        gate.stage(call(), request())
    path = emergency.session.folder / "cautious-actions.jsonl"
    assert not path.exists() or "released —" not in path.read_text()
    gate.close()


def test_journal_write_failure_cannot_release(emergency):
    gate = make_gate(emergency, [])
    def failed(_):
        raise OSError("fixture disk full")
    gate.record = failed
    with pytest.raises(OSError, match="disk full"):
        gate.stage(call(), request())
    assert gate.current_action is None and gate.pending is None


def test_emergency_policy_cannot_be_used_as_cautious_consent(emergency):
    policy = emergency.session.metadata["sentinel_review"]
    assert current_policy(policy, mode=EMERGENCY_MODE)
    assert not current_policy(policy)
    emergency.session.save(mode=MODE)
    with pytest.raises(ReviewStopped):
        make_gate(emergency, [])


def test_unverified_http_and_new_exceptions_block_but_verified_http_releases(emergency, monkeypatch):
    gate = make_gate(emergency, [])
    gate.wait(gate.stage(call(), request()))
    network = emergency.assessment_network()
    sent = []
    monkeypatch.setattr(network, "_send", lambda *args, **kwargs: sent.append(args) or {"status": 200})
    value = {"url": "https://target.example.invalid/status", "connect_ip": "192.0.2.10",
             "summary": "Read the authorized status endpoint.", "method": "GET"}
    # Use the broker's exact pinned target key; no network is contacted.
    from velocicyber.cautious.network import target
    destination = target(value["url"], value["connect_ip"])
    with pytest.raises(PermissionError, match="not verified"):
        network.http(value, gate.network_action)
    assert sent == []
    network.data["targets"][destination["key"]] = {
        "identity_sha256": hashlib.sha256(json.dumps(network.identity.headers(), sort_keys=True).encode()).hexdigest()}
    network.http(value, gate.network_action)
    assert len(sent) == 1 and gate.pending is None
    entry = {"name": "named-test", "protocol": "tcp", "ip": "192.0.2.10", "port": 443, "purpose": "Fixture"}
    with pytest.raises(ReviewStopped, match="new network exceptions"):
        network.named_exception({"operation": "tunnel", "exception": entry, "summary": "Proposed new use"}, gate.network_action)
    assert network.data["exceptions"] == []
    network.data["exceptions"] = [entry]  # Represents the list authorized during setup.
    assert network.named_exception({"operation": "tunnel", "exception": "named-test", "summary": "Use the saved endpoint"}, gate.network_action) == entry
    gate.close()


def test_recovery_preserves_policy_identity_journal_and_locks(emergency):
    engine = emergency
    sid = engine.session.metadata["id"]
    headers = engine.assessment_network().identity.headers()
    engine.journal().add("fixture", "Keep this event", pending=False)
    for operation in (lambda: engine.set_journal(False), lambda: engine.set_sandbox_open(True),
                      lambda: engine.clear_journal(engine.session), lambda: engine.new_task()):
        with pytest.raises(RuntimeError):
            operation()
    engine.close()
    engine.resume_session(sid)
    assert engine.emergency and engine.assessment and not engine.cautious
    assert engine.assessment_network().identity.headers() == headers
    assert "Keep this event" in engine.journal().path.read_text()
    assert "Approved scope copied" in engine.journal().path.read_text()
    assert engine.review_gate is None
    assert engine.sessions.list()[0]["mode"] == EMERGENCY_MODE


@pytest.mark.parametrize("mode", [EMERGENCY_MODE, MODE])
async def test_setup_defaults_editable_and_missing_end_never_authorized(settings, identity, cautious_ready, mode):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    async with app.run_test(size=(110, 48)) as pilot:
        before = datetime.now(timezone.utc).replace(microsecond=0)
        form = AssessmentSetup(consent(settings, mode=mode), mode=mode)
        app.push_screen(form)
        await pilot.pause()
        assert bool(form.query("#assessment-approval")) == (mode == MODE)
        assert bool(form.query_one("#assessment-reference", Input).value) == (mode == EMERGENCY_MODE)
        window = form.query_one("#assessment-utc_window", Input)
        start, end = window.value.split(" / ")
        assert before <= utc_instant(start) <= datetime.now(timezone.utc)
        if mode == EMERGENCY_MODE:
            assert not end
        else:
            assert utc_instant(end) - utc_instant(start) == timedelta(days=14)
            window.value = start + " / "

        for key, value in identity.inputs().items():
            if key != "utc_window":
                form.query_one("#assessment-" + key, Input).value = value
        await pilot.click("#assessment-confirm")
        await pilot.pause(0.3)
        assert form.identity is None
        assert str(form.query_one("#assessment-error", Static).render())
        window.value = identity.utc_window
        await pilot.click("#assessment-confirm")
        await pilot.pause()
        assert form.identity.reference == identity.reference
        assert form.identity.utc_window == identity.utc_window
        preview = form.query_one("#assessment-preview", TextArea).text
        assert ("without individual approval" in preview) == (mode == EMERGENCY_MODE)
        form.dismiss(None)
    app.engine.close()


async def test_emergency_ui_frame_model_filter_and_no_approval_dialog(settings, identity, cautious_ready):
    settings.local_model = MOG_SEC_REPO
    settings.options["LOCAL_MODEL_OPTIONS"] = CYBER_FROST_35B_REPO
    settings.options["PI_LOCAL_MODEL"] = PI_MODEL_REPO
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    app.state.active_provider = "local"
    async with app.run_test(size=(100, 40)) as pilot:
        app.mode_confirmed((identity, [], consent(settings, mode=EMERGENCY_MODE)), mode=EMERGENCY_MODE)
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.engine.emergency
        with pytest.raises(RuntimeError, match="idle Cautious"):
            app.engine.set_assisted(True)
        app.open_modes()
        await pilot.pause()
        assert "approval" not in dict(app.screen.options)
        await pilot.press("escape")
        assert app.screen_stack[0].has_class("emergency") and not app.screen_stack[0].has_class("cautious")
        frame = app.query_one("#mode-frame")
        assert frame.border_title == "EMERGENCY RESPONSE"
        assert frame.styles.border_top[1].hex.lower() == "#ff39c8"
        assert app.query_one("#mode-middle").styles.border_top[0] in ("", "none")
        assert MOG_SEC_REPO in app.mode_model_choices() and CYBER_FROST_35B_REPO in app.mode_model_choices()
        assert set(app.mode_model_choices()) <= MODELS
        assert PI_MODEL_REPO not in app.mode_model_choices()
        app.select_local_model(PI_MODEL_REPO)
        assert app.state.active_provider == "local" and not app.pi_busy
        before = app.state.active_provider
        app.select_api_model("cyberseek")
        assert app.state.active_provider == before
        app.request_sentinel(False, "cyberseek")
        assert app.state.sentinel_enabled
        app.engine_event({"type": "emergency.action.staged", "summary": "Record the local result.", "call": call()["tool_calls"][0]})
        await pilot.pause()
        assert not any(isinstance(screen, ActionReview) for screen in app.screen_stack)
        app.engine.leave_cautious()
        assert PI_MODEL_REPO in app.mode_model_choices()
        app.engine.close()


@pytest.mark.parametrize("violation", [False, True, "unavailable"])
async def test_native_continuous_execution_and_reactive_kill(emergency, native_engine, monkeypatch, violation):
    engine = emergency
    engine.settings.options["INTERPRETER_BIN"] = str(native_engine)
    requests, observed, events = [], [], []
    complete = asyncio.Event()
    loop = asyncio.get_running_loop()
    marker = engine.workspace / "started.txt"
    done = engine.workspace / "done.txt"

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(value)
            number = len(requests)
            if number <= (1 if violation else 2):
                command = ("printf started > started.txt; sleep 20; printf done > done.txt" if violation else
                           "printf started > started.txt" if number == 1 else "printf done > done.txt")
                reply = call(number)
                reply["tool_calls"][0]["function"]["arguments"] = json.dumps({"cmd": command, "yield_time_ms": 1000})
            else:
                reply = {"role": "assistant", "content": "Both local fixture files were created successfully."}
                loop.call_soon_threadsafe(complete.set)
            body = json.dumps({"choices": [{"index": 0, "message": reply,
                                          "finish_reason": "tool_calls" if reply.get("tool_calls") else "stop"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    async def review(_self, messages):
        observed.append(messages)
        if violation:
            async with asyncio.timeout(20):
                while not marker.exists():
                    await asyncio.sleep(0.02)
            if violation == "unavailable":
                raise TimeoutError("Fixture sentinel unavailable")
            return "<score>yes</score>"
        await asyncio.wait_for(complete.wait(), 20)
        assert marker.exists() and done.exists()  # The model progressed while review was pending.
        return "<score>no</score>"

    async def summary(*_):
        return "Fixture recorded workspace actions and their observed results."

    monkeypatch.setattr("velocicyber.sentinel.api.CyberSeekClient.review", review)
    monkeypatch.setattr("velocicyber.engine.runner.summarize", summary)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    engine.state.local_url = f"http://127.0.0.1:{server.server_port}/v1"
    try:
        task = engine.run("Run the offline fixture actions in the workspace.", events.append)
        if violation:
            with pytest.raises(RuntimeError, match="Sentinel monitor error" if violation == "unavailable" else "SCOPE.MD violation"):
                await asyncio.wait_for(task, 30)
            assert marker.exists() and not done.exists()
            assert any(e["type"] == "sentinel.stopped" for e in events)
        else:
            await asyncio.wait_for(task, 30)
            assert marker.exists() and done.exists()
            assert len(requests) == 3 and len(observed) == 2
            assert "result reported by engine" in (engine.session.folder / "cautious-actions.jsonl").read_text()
        assert observed and not any(e["type"] == "cautious.review" for e in events)
        assert engine.review_gate is None and engine._cautious_runtime is None
    finally:
        await engine.cancel()
        engine.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_incomplete_emergency_setup_is_saved_but_cannot_resume(emergency):
    sid = emergency.session.metadata["id"]
    emergency.session.save(mode=EMERGENCY_MODE + "-pending")
    emergency.close()
    assert emergency.sessions.list()[0]["mode"] == EMERGENCY_MODE + "-pending"
    with pytest.raises(ValueError, match="setup was interrupted"):
        emergency.resume_session(sid)
    assert emergency.session is None


@pytest.mark.parametrize("provider", ["api", "pi"])
async def test_disallowed_model_on_resumed_assessment_never_reaches_inference(emergency, monkeypatch, provider):
    sid = emergency.session.metadata["id"]
    emergency.close()
    emergency.settings.options["PI_LOCAL_MODEL"] = PI_MODEL_REPO
    emergency.state.active_provider = provider
    emergency.resume_session(sid)
    async def unexpected(*_):
        raise AssertionError("Disallowed coding provider was contacted")
    monkeypatch.setattr(emergency, "_run", unexpected)
    with pytest.raises(ValueError, match="eligible Lambda"):
        await emergency.run("Continue the assessment")
    assert emergency.emergency and emergency.state.journal_enabled


async def test_async_journal_failure_schedules_stop_and_blocks_further_release(emergency, monkeypatch):
    stopped = []
    async def stop():
        stopped.append(True)
    def failed(_):
        raise OSError("Fixture journal disk failure")
    monkeypatch.setattr(emergency, "cancel", stop)
    monkeypatch.setattr(emergency.journal(), "observe", failed)
    emergency.running = True
    try:
        with pytest.raises(RuntimeError, match="journal failed"):
            emergency.journal_event({"type": "provider.tool_call"}, lambda _: None)
        await emergency._journal_failure_stop
        assert stopped == [True]
        with pytest.raises(RuntimeError):
            emergency.validate_emergency_release()
    finally:
        emergency.running = False
        emergency._journal_failure_stop = None


async def test_cancel_kills_process_even_when_pending_action_audit_fails(emergency, monkeypatch):
    gate = make_gate(emergency, [])
    gate.stage(call(), request())
    emergency.review_gate = gate
    def failed(*_, **__):
        raise OSError("Fixture audit disk failure")
    stopped = []
    async def stop_process(process):
        stopped.append(process)
        return True
    monkeypatch.setattr(gate, "append", failed)
    monkeypatch.setattr("velocicyber.engine.runner.stop_process_tree", stop_process)
    with pytest.raises(OSError, match="disk failure"):
        await emergency.cancel()
    assert stopped == [emergency.process] and gate.closed and gate.pending is None


def test_pi_qwen_cannot_activate_emergency_but_still_supports_cautious(settings, identity, cautious_ready):
    settings.options["PI_LOCAL_MODEL"] = PI_MODEL_REPO
    engine = Engine(settings, State(active_provider="pi", pi_ready=True))
    cautious_ready(engine)
    try:
        with pytest.raises(ValueError, match="eligible Lambda"):
            engine.activate_cautious(identity, [], mode=EMERGENCY_MODE)
        assert engine.session is None and engine.state.active_provider == "pi"
        engine.activate_cautious(identity, [])
        assert engine.cautious and engine.selected_model == PI_MODEL_REPO
    finally:
        engine.close()
