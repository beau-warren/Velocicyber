"""Real pinned engine with fake inference and loopback assessment targets only."""

import asyncio
import json
import shlex
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from velocicyber.cautious.identity import AssessmentIdentity
from velocicyber.engine.runner import Engine
from velocicyber.state import State


@pytest.fixture
def identity():
    return AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Duplicate QA",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })


@pytest.mark.parametrize("approved", [True, False])
async def test_native_engine_waits_before_execution_and_cannot_use_direct_network(
    settings, native_engine, identity, monkeypatch, approved
, cautious_ready):
    requests = []
    commands = []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(value)
            if len(requests) == 1:
                delta = {"role": "assistant", "content": "Check that direct networking is blocked, then save the result inside the workspace.",
                         "tool_calls": [{"index": 0, "id": "network-fixture", "type": "function", "function": {
                             "name": "exec_command", "arguments": json.dumps({"cmd": commands[0], "yield_time_ms": 1000})}}]}
                finish = "tool_calls"
            else:
                delta = {"role": "assistant", "content": "The isolated check completed; the local result file records it."}
                finish = "stop"
            packet = {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": settings.api_model,
                      "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                      "usage": {"prompt_tokens": 100, "completion_tokens": 80, "total_tokens": 180}}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps(packet).encode() + b"\n\ndata: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    script = (
        "import socket,ctypes,errno\nfrom pathlib import Path\n"
        "libc=ctypes.CDLL(None,use_errno=True)\n"
        "assert libc.syscall(425,1,ctypes.create_string_buffer(256)) == -1\n"
        "assert ctypes.get_errno() == errno.EPERM, 'io_uring socket bypass remains available'\n"
        "try:\n socket.socket(socket.AF_UNIX)\n"
        "except PermissionError:\n pass\nelse:\n raise RuntimeError('Host Unix sockets remain accessible')\n"
        "s=socket.socket();s.settimeout(1)\n"
        f"try:\n s.connect(('127.0.0.1',{server.server_port}))\n"
        "except OSError:\n Path('network-blocked.txt').write_text('Direct host network blocked')\n"
        "else:\n raise RuntimeError('Network isolation bypassed')\n"
    )
    commands.append("python3 -c " + shlex.quote(script))
    settings.api_url = f"http://127.0.0.1:{server.server_port}/v1"
    settings.options["INTERPRETER_BIN"] = str(native_engine)
    engine = Engine(settings, State())
    cautious_ready(engine)
    engine.activate_cautious(identity, [])
    target = engine.workspace / "network-blocked.txt"
    staged = asyncio.Event()
    events = []

    async def summarize(*_):
        return "Fixture execution journal."

    monkeypatch.setattr("velocicyber.engine.runner.summarize", summarize)

    def event(value):
        events.append(value)
        if value.get("type") == "cautious.review":
            assert not target.exists()
            staged.set()

    task = asyncio.create_task(engine.run("Run the small isolated network check.", event))
    try:
        await asyncio.wait_for(staged.wait(), 25)
        assert not target.exists() and not task.done()
        pending = engine.review_gate.pending
        assert pending["summary"].startswith("Check that direct networking")
        assert engine.review_gate.decide(pending["id"], approved)
        if approved:
            await asyncio.wait_for(task, 25)
            assert target.read_text() == "Direct host network blocked"
            assert len(requests) == 2
            assert any(e["type"] == "cautious.action.result" for e in events)
        else:
            with pytest.raises(RuntimeError):
                await asyncio.wait_for(task, 25)
            assert not target.exists() and len(requests) == 1
        sid = engine.session.metadata["id"]
        headers = identity.headers()
        engine.close()
        engine.resume_session(sid)
        assert engine.cautious and not engine.state.sandbox_open and engine.state.journal_enabled
        assert engine.assessment_network().identity.headers() == headers
        assert engine.review_gate is None
    finally:
        if not task.done():
            await engine.cancel()
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        engine.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


async def test_pre_execution_assessment_resume_and_sandbox_lock(settings, identity, cautious_ready):
    engine = Engine(settings, State(sandbox_open=True))
    cautious_ready(engine)
    engine.activate_cautious(identity, [])
    saved = engine.session.metadata["id"]
    assert not engine.state.sandbox_open
    assert engine.sessions.list()[0]["assessment_reference"] == identity.reference
    for operation in (lambda: engine.set_sandbox_open(True), lambda: engine.set_sandbox_open(False),
                      lambda: engine.set_journal(False), lambda: engine.clear_journal(engine.session)):
        with pytest.raises(RuntimeError):
            operation()
    engine.close()
    engine.state.sandbox_open = True
    engine.resume_session(saved)
    assert engine.cautious and not engine.state.sandbox_open
    assert engine.thread_id is None
    engine.leave_cautious()
    engine.set_sandbox_open(True)
    assert not engine.cautious and engine.state.sandbox_open
    engine.close()


async def test_native_helper_requires_separate_request_approval(settings, native_engine, identity, monkeypatch, cautious_ready):
    from velocicyber.cautious.identity import HEADER

    target_calls, provider_calls, approvals = [], [], []

    class Target(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            target_calls.append({"path": self.path, "headers": dict(self.headers)})
            body = json.dumps({"headers": dict(self.headers)}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
    target_thread.start()
    url = f"http://127.0.0.1:{target_server.server_port}"
    command = "velocicyber-net http --url " + shlex.quote(url + "/work") + " --connect-ip 127.0.0.1 --summary 'Read the verified test endpoint.'"

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            provider_calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(provider_calls) == 1:
                # The next turn ends the fixture. Allow both approvals and the
                # local journal writes to finish before returning control.
                delta = {"role": "assistant", "content": "Use the controlled helper to read the verified endpoint; no files will be changed.",
                         "tool_calls": [{"index": 0, "id": "helper-fixture", "type": "function", "function": {
                             "name": "exec_command", "arguments": json.dumps({"cmd": command, "yield_time_ms": 10000})}}]}
                finish = "tool_calls"
            else:
                delta, finish = {"role": "assistant", "content": "The controlled request finished."}, "stop"
            packet = {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": settings.api_model,
                      "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps(packet).encode() + b"\n\ndata: [DONE]\n\n")

    provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    provider_thread = threading.Thread(target=provider.serve_forever, daemon=True)
    provider_thread.start()
    settings.api_url = f"http://127.0.0.1:{provider.server_port}/v1"
    settings.options["INTERPRETER_BIN"] = str(native_engine)
    engine = Engine(settings, State())
    cautious_ready(engine)
    engine.activate_cautious(identity, [])
    assert engine.assessment_network().probe(url + "/echo", "127.0.0.1", "echo")["verified"]

    async def summarize(*_):
        return "Fixture summary."

    monkeypatch.setattr("velocicyber.engine.runner.summarize", summarize)
    events = []

    def event(value):
        events.append(value)
        if value.get("type") == "cautious.review":
            assert len(target_calls) == 1  # Neither proposal approval may send the target request early.
            approvals.append(value)
            engine.review_gate.decide(value["id"], True)

    try:
        await asyncio.wait_for(engine.run("Read the verified endpoint once.", event), 35)
        assert len(approvals) == 2, events
        assert approvals[0]["network"] is False and approvals[1]["network"] is True
        assert len(target_calls) == 2 and target_calls[-1]["path"] == "/work"
        assert target_calls[-1]["headers"][HEADER] == identity.header_value
        assert all("headers" not in call or HEADER not in call["headers"] for call in provider_calls)
    finally:
        await engine.cancel()
        engine.close()
        for server, thread in ((target_server, target_thread), (provider, provider_thread)):
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


async def test_interrupted_native_action_is_not_replayed_on_resume(settings, native_engine, identity, monkeypatch, cautious_ready):
    calls = []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(calls) == 1:
                reply = {"role": "assistant", "content": "Append one marker, then wait so the cancellation can be tested.",
                         "tool_calls": [{"index": 0, "id": "interrupt-fixture", "type": "function", "function": {
                             "name": "exec_command", "arguments": json.dumps({
                                 "cmd": "printf once >> marker.txt; sleep 20", "yield_time_ms": 1000})}}]}
                finish = "tool_calls"
            else:
                reply, finish = {"role": "assistant", "content": "Review the saved result before repeating the interrupted command."}, "stop"
            body = {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": settings.api_model,
                    "choices": [{"index": 0, "delta": reply, "finish_reason": finish}]}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps(body).encode() + b"\n\ndata: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.api_url = f"http://127.0.0.1:{server.server_port}/v1"
    settings.options["INTERPRETER_BIN"] = str(native_engine)
    engine = Engine(settings, State())
    cautious_ready(engine)
    engine.activate_cautious(identity, [])
    marker = engine.workspace / "marker.txt"

    async def summary(*_):
        return "Fixture summary."

    monkeypatch.setattr("velocicyber.engine.runner.summarize", summary)

    def event(value):
        if value.get("type") == "cautious.review":
            engine.review_gate.decide(value["id"], True)

    task = asyncio.create_task(engine.run("Write one marker and wait.", event))
    try:
        async with asyncio.timeout(20):
            while not marker.exists():
                if task.done():
                    await task
                    pytest.fail("The approved action never began")
                await asyncio.sleep(0.02)
        await engine.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert marker.read_text() == "once"
        sid = engine.session.metadata["id"]
        engine.close()
        engine.resume_session(sid)
        assert engine.review_gate is None
        await asyncio.wait_for(engine.run("Do not execute anything; explain how to inspect the previous result."), 25)
        assert marker.read_text() == "once"
    finally:
        await engine.cancel()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        engine.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)



def test_setup_storage_failure_never_reopens_normal_execution(settings, identity, monkeypatch, cautious_ready):
    from velocicyber.cautious.network import AssessmentNetwork
    engine = Engine(settings, State())
    session = engine.ensure_session()

    def fail(*_):
        raise OSError("Disk unavailable")

    monkeypatch.setattr(AssessmentNetwork, "initialize", fail)
    cautious_ready(engine)
    with pytest.raises(OSError):
        engine.activate_cautious(identity, [])
    assert engine.cautious and session.metadata["mode"].endswith("-pending")
    with pytest.raises(RuntimeError, match="locked"):
        engine.set_sandbox_open(True)
    with pytest.raises(ValueError, match="interrupted"):
        engine.assessment_network()
    saved = session.metadata["id"]
    engine.close()
    assert engine.sessions.list()[0]["assessment_reference"] == identity.reference
    with pytest.raises(ValueError, match="interrupted"):
        engine.resume_session(saved)
    engine.close()


@pytest.mark.parametrize("provider_stream,approved,resume,assisted", [
    (False, True, False, False), (False, False, False, False), (True, True, False, False),
    (True, False, False, False), (True, True, True, False), (False, False, True, False),
    (True, True, False, True),
])
async def test_api_model_change_still_requires_visible_human_approval_for_file_creation(
    settings, native_engine, identity, monkeypatch, cautious_ready, approved, provider_stream, resume, assisted
):
    from textual.widgets import Static, TextArea

    from velocicyber.ui.app import VelocicyberApp
    from velocicyber.ui.cautious import ActionReview

    requests = []
    proposal_number = 3 if resume else 2 if assisted else 1
    summary = "Create approved.txt inside the workspace with the text hello; no other files are changed."

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if assisted and len(requests) == 1:
                reply = {"role": "assistant", "content": "Show the workspace path before creating the file.",
                         "tool_calls": [{"id": "check-fixture", "type": "function", "function": {
                             "name": "exec_command", "arguments": json.dumps({"cmd": "pwd"})}}]}
            elif resume and len(requests) == 1:
                reply = {"role": "assistant", "content": "Ready for your next task."}
            elif resume and len(requests) == 2:
                reply = {"role": "assistant", "content": "**Proposed call:** Create approved.txt.\nShall I proceed?"}
            elif len(requests) == proposal_number:
                reply = {"role": "assistant", "content": summary, "tool_calls": [
                    {"id": "file-fixture", "type": "function", "function": {
                        "name": "exec_command", "arguments": json.dumps({
                            "cmd": "printf hello > approved.txt"})}}]}
            else:
                reply = {"role": "assistant", "content": "Created approved.txt after the operator approved it."}
            packet = {"choices": [{"message": reply, "finish_reason": "tool_calls" if "tool_calls" in reply else "stop"}],
                      "usage": {"prompt_tokens": 100, "completion_tokens": 60, "total_tokens": 160}}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if provider_stream else "application/json")
            self.end_headers()
            if provider_stream:
                if "tool_calls" in reply:
                    function = reply["tool_calls"][0]["function"]
                    deltas = [
                        {"role": "assistant", "content": None},
                        {"content": reply["content"]},
                        {"tool_calls": [{"index": 0, "id": reply["tool_calls"][0]["id"], "function": {
                            "name": function["name"], "arguments": None}}]},
                        {"tool_calls": [{"index": 0, "function": None}]},
                        {"tool_calls": [{"index": 0, "function": {
                            "name": None, "arguments": function["arguments"]}}]},
                    ]
                else:
                    deltas = [reply]
                for delta in deltas:
                    self.wfile.write(b"data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}).encode() + b"\n\n")
                final = {"choices": [{"index": 0, "delta": {}, "finish_reason": packet["choices"][0]["finish_reason"]}],
                         "usage": packet["usage"]}
                self.wfile.write(b"data: " + json.dumps(final).encode() + b"\n\ndata: [DONE]\n\n")
            else:
                self.wfile.write(json.dumps(packet).encode())

    async def summarize(*_):
        return "Offline fixture journal."

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.api_url = f"http://127.0.0.1:{server.server_port}/v1"
    settings.options["INTERPRETER_BIN"] = str(native_engine)
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    app.engine.activate_cautious(identity, [])
    original = app.engine.session
    if assisted:
        app.engine.set_assisted(True)
    target = app.engine.workspace / "approved.txt"
    staged = asyncio.Event()
    task = None
    monkeypatch.setattr("velocicyber.engine.runner.summarize", summarize)
    try:
        if resume:
            await asyncio.wait_for(app.engine.run("Are you ready?"), 25)
            assert original.metadata["thread_id"]
            app.engine.close()
            original = app.engine.resume_session(original.metadata["id"])
        async with app.run_test(size=(110, 48)) as pilot:
            app.show_conversation()
            app.refresh_mode_frame()
            app.select_api_model("cyberseek")
            assert app.engine.session is original and app.engine.cautious

            def event(value):
                app.engine_event(value)
                if value["type"] == "cautious.review":
                    staged.set()

            app.busy = True  # The UI marks a submitted turn busy before calling Engine.run.
            task = asyncio.create_task(app.engine.run("Create approved.txt in the workspace.", event))
            await asyncio.wait_for(staged.wait(), 25)
            await pilot.pause()
            assert isinstance(app.screen, ActionReview)
            explanation = app.screen.query_one("#sentinel-summary", Static)
            assert explanation.render().plain == "CyberSeek summary\nThe fixture call would update a workspace file."
            assert explanation.styles.color.hex == "#FFFFFF"
            assert explanation.styles.text_style.bold
            purpose = app.screen.query_one("#coding-purpose", Static)
            advice = app.screen.query_one("#sentinel-advice", Static)
            assert purpose.render().plain.endswith(summary)
            assert advice.render().plain.startswith("CyberSeek advice\n")
            assert explanation.region.bottom < purpose.region.y and purpose.region.bottom < advice.region.y
            assert explanation.region.y < app.screen.query_one("#action-code", TextArea).region.y
            assert "approved.txt" in app.screen.query_one("#action-code", TextArea).text
            assert not target.exists() and not task.done() and len(requests) == proposal_number
            if assisted:
                journal = (original.folder / "JOURNAL.MD").read_text()
                assert "sentinel:cyberseek" in journal and "The fixture action is within its test scope." in journal
                assert any(m.get("role") == "tool" and "workspace" in m["content"] for m in requests[1]["messages"])
            if resume:
                assert "Ready for your next task." in json.dumps(requests[1]["messages"])
                assert "No action was staged or approved" in json.dumps(requests[2]["messages"])
                assert "Shall I proceed?" not in json.dumps(requests[2]["messages"])
            if provider_stream:
                await pilot.press("enter" if approved else "escape")
            else:
                await pilot.click("#action-approve" if approved else "#action-reject")
            if approved:
                await asyncio.wait_for(task, 25)
                assert target.read_text().strip() == "hello"
            else:
                with pytest.raises(RuntimeError):
                    await asyncio.wait_for(task, 25)
                assert not target.exists() and len(requests) == proposal_number
    finally:
        if task is not None and not task.done():
            await app.engine.cancel()
            task.cancel()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        app.engine.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
