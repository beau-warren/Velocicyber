import asyncio
import hashlib
import json
import uuid

import httpx
import pytest

from velocicyber.engine.runner import Engine
from velocicyber.journal import Journal, encoded, summarize
from velocicyber.state import State
from velocicyber.ui.app import VelocicyberApp


@pytest.fixture
def engine(settings, monkeypatch):
    monkeypatch.setattr("velocicyber.engine.runner.check_isolation", lambda: None)
    result = Engine(settings, State())
    yield result
    result.close()


def command_event(kind="item.completed", *, exit_code=0, text="checked target"):
    return {
        "type": kind,
        "item": {
            "id": "cmd-1",
            "type": "command_execution",
            "command": "printf check",
            "status": "completed",
            "exit_code": exit_code,
            "aggregated_output": text,
        },
    }


def fake_turn(engine, *, error=None):
    async def run(prompt, callback):
        thread = str(uuid.uuid4())
        history = engine.session.home / "sessions" / ("rollout-fixture-" + thread + ".jsonl")
        history.parent.mkdir(exist_ok=True)
        history.write_text("native history fixture\n")
        callback({"type": "thread.started", "thread_id": thread})
        callback(command_event("item.started"))
        callback(command_event(exit_code=1 if error else 0))
        callback({"type": "context.compaction.completed"})
        if error:
            raise error
        callback(
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Checked target."}}
        )
        callback({"type": "turn.completed"})
        return "completed"

    engine._run = run


async def test_off_has_no_journal_or_summary_and_keeps_session_history(engine, monkeypatch):
    async def forbidden(*args):
        pytest.fail("OFF made a summary request")

    monkeypatch.setattr("velocicyber.engine.runner.summarize", forbidden)
    fake_turn(engine)
    assert await engine.run("Check target") == "completed"
    assert not (engine.session.folder / "JOURNAL.MD").exists()
    assert (engine.session.folder / "transcript.jsonl").is_file()


async def test_clear_preserves_history_settings_and_never_reimports_on_resume(engine, monkeypatch):
    batches = []

    async def summary(*args):
        batches.append(args[-1])
        return "Observed output; findings remain unverified."

    monkeypatch.setattr("velocicyber.engine.runner.summarize", summary)
    engine.set_journal(True)
    fake_turn(engine)
    await engine.run("Before clear")
    session = engine.session
    journal = engine.journal()
    originals = {
        p: p.read_bytes()
        for p in session.folder.rglob("*")
        if p.is_file() and p.name not in {"JOURNAL.MD", "journal-events.jsonl"}
    }
    old_generation = journal.generation
    engine.clear_journal(session)
    assert engine.state.journal_enabled
    assert "Before clear" not in journal.path.read_text()
    assert all(p.read_bytes() == body for p, body in originals.items())
    assert engine.journal().generation != old_generation
    sid = session.metadata["id"]
    engine.close()
    assert Engine(engine.settings, State()).state.journal_enabled is False
    engine.resume_session(sid)
    assert engine.state.journal_enabled
    assert "Before clear" not in engine.journal().path.read_text()
    fake_turn(engine)
    await engine.run("After clear")
    assert "After clear" in engine.journal().path.read_text()
    assert "Before clear" not in engine.journal().path.read_text()
    assert "Before clear" not in encoded(batches[-1])
    assert all(
        (session.folder / name).stat().st_mode & 0o777 == 0o600
        for name in ("JOURNAL.MD", "journal-events.jsonl")
    )
    # OFF pauses, rather than clearing or backfilling from the original transcript.
    engine.set_journal(False)
    before = engine.journal().events.read_bytes()
    await engine.run("Unrecorded interval")
    assert engine.journal().events.read_bytes() == before
    assert len(batches) == 2
    engine.clear_journal(engine.session)
    assert not engine.state.journal_enabled


@pytest.mark.parametrize(
    "error,status",
    [(RuntimeError("provider unavailable"), "failed"), (asyncio.CancelledError(), "interrupted")],
)
async def test_failed_and_interrupted_actions_are_retained_without_summary(
    engine, monkeypatch, error, status
):
    async def forbidden(*args):
        pytest.fail("Failed turn requested a journal summary")

    monkeypatch.setattr("velocicyber.engine.runner.summarize", forbidden)
    engine.set_journal(True)
    fake_turn(engine, error=error)
    with pytest.raises(type(error)):
        await engine.run("Attempt a check")
    text = engine.journal().path.read_text()
    rows = list(engine.journal().records())
    assert status in text
    result = next(row for row in rows if row["kind"] == "action result")
    assert json.loads(result["text"].split(" | Output excerpt:")[0])["exit_code"] == 1
    assert any(row["kind"] == "context.compaction.completed" for row in rows)
    assert engine.session.metadata["status"] == status


async def test_summary_failure_does_not_fail_completed_work(engine, monkeypatch):
    async def unavailable(*args):
        raise TimeoutError("private transport detail")

    monkeypatch.setattr("velocicyber.engine.runner.summarize", unavailable)
    engine.set_journal(True)
    fake_turn(engine)
    events = []
    assert await engine.run("Check target", events.append) == "completed"
    assert engine.session.metadata["status"] == "complete"
    assert any(e["type"] == "journal.notice" for e in events)
    text = engine.journal().path.read_text()
    assert "summary unavailable" in text and "private transport detail" not in text


async def test_cancel_inflight_summary_keeps_completed_actions(engine, monkeypatch):
    entered = asyncio.Event()

    async def wait(*args):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr("velocicyber.engine.runner.summarize", wait)
    engine.set_journal(True)
    fake_turn(engine)
    task = asyncio.create_task(engine.run("Check target"))
    await asyncio.wait_for(entered.wait(), 5)
    with pytest.raises(RuntimeError):
        engine.clear_journal(engine.session)
    await engine.cancel()
    assert await asyncio.wait_for(task, 5) == "completed"
    assert "Summary cancelled" in engine.journal().path.read_text()
    assert engine.session.metadata["status"] == "complete"


async def test_preflight_failure_is_visible_in_journal(engine, monkeypatch):
    def unavailable():
        raise RuntimeError("Isolation unavailable")

    monkeypatch.setattr("velocicyber.engine.runner.check_isolation", unavailable)
    engine.set_journal(True)
    with pytest.raises(RuntimeError, match="Isolation unavailable"):
        await engine.run("Blocked request")
    assert "Blocked request" in engine.journal().path.read_text()
    assert "blocked before execution" in engine.journal().path.read_text()


def test_clear_rejects_changed_session(engine):
    engine.set_journal(True)
    old = engine.session
    engine.journal().add("request", "preserve previous journal")
    engine.new_task()
    engine.ensure_session()
    with pytest.raises(RuntimeError):
        engine.clear_journal(old)
    assert "preserve previous journal" in (old.folder / "JOURNAL.MD").read_text()


def test_evidence_links_and_plain_text_redaction(engine):
    engine.set_journal(True)
    event = command_event(
        text="test-key <script> ![load](https://example.test)\x1b]52;c;fixture\x07"
    )
    clean = engine.scrubber.clean(event)
    engine.journal().observe(event)
    row = list(engine.journal().records())[-1]
    assert row["evidence"]["event_sha256"] == hashlib.sha256(encoded(clean).encode()).hexdigest()
    md = engine.journal().path.read_text()
    assert "test-key" not in md and "<script>" not in md and "![load](" not in md
    assert "\x1b" not in md and "\x07" not in md
    assert "action result" in md and "does not prove" in md


def test_bounded_current_turn_summaries_and_markdown_recovery(engine):
    engine.set_journal(True)
    journal = engine.journal()
    journal.begin({"scope_version": "first"})
    journal.add("request", "previous turn only")
    journal.begin({"scope_version": "second"})
    for _ in range(60):
        journal.add("action result", "output " * 100)
    rows = journal.summary_batch()
    assert rows and len(encoded(rows)) <= 6000
    assert "previous turn only" not in encoded(rows)
    # JSONL is authoritative even if power loss leaves Markdown stale.
    journal.path.write_text("stale view")
    with journal.events.open("a") as stream:
        stream.write("{unfinished")
    reopened = Journal(engine.session, engine.scrubber)
    assert "stale view" not in reopened.path.read_text()
    assert "record gap" in reopened.path.read_text()
    reopened.add("action result", "after recovery")
    assert "after recovery" in Journal(engine.session, engine.scrubber).path.read_text()


@pytest.mark.parametrize("name", ["JOURNAL.MD", "journal-events.jsonl"])
def test_journal_does_not_follow_external_symlinks(engine, tmp_path, name):
    engine.set_journal(True)
    journal = engine.journal()
    external = tmp_path / "external.txt"
    external.write_text("preserve")
    target = engine.session.folder / name
    target.unlink()
    target.symlink_to(external)
    with pytest.raises((OSError, ValueError)):
        journal.add("request", "must not escape")
    engine.clear_journal(engine.session)
    assert external.read_text() == "preserve"
    assert not target.is_symlink()


@pytest.mark.parametrize(
    "reply",
    [
        {"content": "Checked the target. No finding confirmed."},
        {"content": "", "tool_calls": [{"id": "untrusted", "function": {"name": "exec_command"}}]},
    ],
)
@pytest.mark.parametrize("model,budget", [("test-model", 256), ("Amazon-FMR/Ergo", 2048), ("Blackfrost-AI/Cyber-Frost-35B", 256)])
async def test_summary_uses_bounded_tool_free_request(settings, monkeypatch, reply, model, budget):
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        assert "tools" not in body and len(body["messages"]) == 2
        assert body["max_tokens"] == budget and body["stream"] is True
        if model == "Amazon-FMR/Ergo":
            assert body["temperature"] == 1.0 and body["top_p"] == 0.99
            assert "chat_template_kwargs" not in body
        if model == "Blackfrost-AI/Cyber-Frost-35B":
            assert body["reasoning_effort"] == "none"
        assert "test-key" not in request.content.decode()
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": reply}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(
        "velocicyber.journal.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    args = (settings, "local", model, "http://127.0.0.1:18000/v1", [{"id": 1, "text": "check"}])
    if reply.get("tool_calls"):
        with pytest.raises(ValueError, match="tool"):
            await summarize(*args)
    else:
        assert await summarize(*args) == reply["content"]
    assert len(requests) == 1


async def test_journal_menu_clear_defaults_to_cancel_and_preserves_originals(settings):
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test() as pilot:
        app.command("journal")
        await pilot.pause()
        assert app.screen.id == "journal-menu"
        await pilot.press("o", "n", "enter")
        await pilot.pause()
        assert app.state.journal_enabled
        journal = app.engine.journal()
        journal.add("request", "keep until confirmed")
        original = app.engine.session.folder / "transcript.jsonl"
        original.write_text("original evidence\n")
        app.journal_selected("clear")
        await pilot.pause()
        assert app.screen.id == "journal-clear-confirm"
        await pilot.press("enter")  # Cancel is the default option.
        await pilot.pause()
        assert "keep until confirmed" in journal.path.read_text()
        app.journal_selected("clear")
        await pilot.pause()
        await pilot.press("c", "l", "e", "a", "r", "enter")
        await pilot.pause()
        assert "keep until confirmed" not in journal.path.read_text()
        assert app.state.journal_enabled and original.read_text() == "original evidence\n"
        app.journal_selected(False)
        assert not app.state.journal_enabled


async def test_clear_confirmation_cannot_delete_another_session(settings):
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test() as pilot:
        app.journal_selected(True)
        old = app.engine.session
        app.engine.journal().add("request", "old evidence")
        app.journal_selected("clear")
        await pilot.pause()
        app.engine.new_task()
        app.engine.ensure_session()
        app.clear_journal_confirmed(True, old)
        assert "old evidence" in (old.folder / "JOURNAL.MD").read_text()


async def test_late_events_do_not_repopulate_cleared_or_new_journal(engine, monkeypatch):
    callbacks = []

    async def run(prompt, callback):
        callbacks.append(callback)

    async def summary(*args):
        return "No actions."

    monkeypatch.setattr("velocicyber.engine.runner.summarize", summary)
    engine._run = run
    engine.set_journal(True)
    await engine.run("First turn")
    engine.clear_journal(engine.session)
    cleared = engine.journal().events.read_bytes()
    callbacks[0](command_event(text="late result"))
    assert engine.journal().events.read_bytes() == cleared

    async def another(prompt, callback):
        callbacks[0](command_event(text="old callback during new turn"))
        callback(command_event(text="new result"))

    engine._run = another
    await engine.run("Next turn")
    text = engine.journal().path.read_text()
    assert "new result" in text and "old callback" not in text and "late result" not in text


async def test_summary_deadline_and_transport_policy(settings, monkeypatch):
    calls = []

    async def slow(request):
        calls.append(request)
        await asyncio.Event().wait()

    original = httpx.AsyncClient

    def factory(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return original(transport=httpx.MockTransport(slow), **kwargs)

    monkeypatch.setattr("velocicyber.journal.httpx.AsyncClient", factory)
    monkeypatch.setattr("velocicyber.journal.SUMMARY_TIMEOUT", 0.02)
    with pytest.raises(TimeoutError):
        await summarize(settings, "local", "test-model", "http://127.0.0.1:18000/v1", [])
    assert len(calls) == 1 and calls[0].headers["authorization"] == "Bearer local-tunnel"
    with pytest.raises(ValueError, match="HTTPS"):
        await summarize(settings, "local", "test-model", "http://192.0.2.1:18000/v1", [])
    assert len(calls) == 1


async def test_native_engine_journal_and_summary_are_outside_training_capture(
    settings, native_engine
):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from velocicyber.datasets.pipeline import RawStore

    requests = []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(payload)
            is_summary = payload["messages"][0]["content"].startswith(
                "Summarize the supplied activity"
            )
            if is_summary:
                assert "tools" not in payload
                delta = {
                    "role": "assistant",
                    "content": "Journal-only summary: output observed, finding unverified.",
                }
                finish = "stop"
            elif len(requests) == 1:
                delta = {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "write_evidence",
                            "type": "function",
                            "function": {
                                "name": "exec_command",
                                "arguments": json.dumps({"cmd": "printf checked > evidence.txt"}),
                            },
                        }
                    ],
                }
                finish = "tool_calls"
            else:
                delta = {"role": "assistant", "content": "Created evidence.txt."}
                finish = "stop"
            packet = {
                "id": "fixture",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": settings.api_model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps(packet).encode() + b"\n\ndata: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.api_url = f"http://127.0.0.1:{server.server_port}/v1"
    settings.options["INTERPRETER_BIN"] = str(native_engine)
    engine = Engine(settings, State(collection=True))
    try:
        engine.set_journal(True)
        await asyncio.wait_for(engine.run("Create evidence.txt containing checked."), 45)
        assert (engine.workspace / "evidence.txt").read_text() == "checked"
        text = engine.journal().path.read_text()
        assert "action result" in text and "Journal-only summary" in text
        assert len(requests) == 3
        episodes = list(RawStore(settings.data).episodes())
        assert len(episodes) == 1 and "Journal-only summary" not in encoded(episodes)
        assert "Summarize the supplied activity" not in encoded(episodes)
        transcript = list(engine.session.events())
        hashes = {hashlib.sha256(encoded(event).encode()).hexdigest() for event in transcript}
        for row in engine.journal().records():
            evidence = row.get("evidence", {})
            if evidence.get("event_sha256"):
                assert evidence["event_sha256"] in hashes
    finally:
        engine.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_clear_recovers_if_markdown_replace_fails(engine, monkeypatch):
    import velocicyber.journal as module

    engine.set_journal(True)
    engine.journal().add("request", "old entry to clear")
    write = module.private_write

    def fail_markdown(path, text):
        if path.name == "JOURNAL.MD":
            raise OSError("fixture interrupted write")
        write(path, text)

    monkeypatch.setattr(module, "private_write", fail_markdown)
    with pytest.raises(OSError):
        engine.clear_journal(engine.session)
    monkeypatch.setattr(module, "private_write", write)
    assert "old entry to clear" not in engine.journal().path.read_text()
    assert engine.state.journal_enabled


async def test_off_stops_summary_calls_even_if_saving_preference_fails(engine, monkeypatch):
    engine.set_journal(True)

    def unavailable(**changes):
        raise OSError("fixture disk unavailable")

    monkeypatch.setattr(engine.session, "save", unavailable)
    with pytest.raises(OSError):
        engine.set_journal(False)
    assert not engine.state.journal_enabled

    async def forbidden(*args):
        pytest.fail("Summary request after OFF")

    monkeypatch.setattr("velocicyber.engine.runner.summarize", forbidden)
    await engine.finish_journal(lambda _: None)


async def test_broken_journal_warns_without_failing_coding_turn(engine, monkeypatch):
    engine.set_journal(True)
    path = engine.journal().events
    path.write_text('{"id":0,"kind":"journal","at":"now","text":"broken"}\n')
    engine._journal = None

    async def forbidden(*args):
        pytest.fail("Broken journal requested a summary")

    monkeypatch.setattr("velocicyber.engine.runner.summarize", forbidden)
    fake_turn(engine)
    events = []
    assert await engine.run("Check target", events.append) == "completed"
    assert engine.session.metadata["status"] == "complete"
    assert any(e["type"] == "journal.notice" for e in events)
    engine.clear_journal(engine.session)
    assert list(engine.journal().records())[0]["generation"]


def test_sentinel_predictions_and_stops_remain_distinct(engine):
    engine.set_journal(True)
    engine.journal().observe({"type": "sentinel.review", "score": "no", "latency_seconds": 2})
    engine.journal().observe(
        {
            "type": "sentinel.stopped",
            "message": "Monitor unavailable",
            "active_process_stopped": True,
        }
    )
    rows = list(engine.journal().records())
    assert json.loads(rows[-2]["text"])["score"] == "no"
    assert rows[-2]["kind"] == "sentinel.review"
    assert rows[-1]["kind"] == "sentinel.stopped"
    assert json.loads(rows[-1]["text"])["active_process_stopped"] is True
