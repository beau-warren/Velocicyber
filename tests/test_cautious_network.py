"""Loopback-only assessment boundary tests; no real targets or providers."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from velocicyber.cautious.identity import HEADER, AssessmentIdentity
from velocicyber.cautious.network import MAX_EXCEPTIONS, AssessmentNetwork, exception_list
from velocicyber.cautious.storage import activate
from velocicyber.engine.runner import Engine
from velocicyber.state import State


@pytest.fixture
def identity():
    return AssessmentIdentity.create({
        "company": "Example Assessment Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "QA duplicate",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })


@pytest.fixture
def policy(settings, identity):
    engine = Engine(settings, State())
    session = engine.ensure_session()
    engine._journal = activate(session, engine.scrubber, identity)
    result = AssessmentNetwork(session, identity)
    yield result
    result.cancel()
    engine.close()


@pytest.fixture
def echo():
    received = []
    mode = {"echo": True, "redirect": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            received.append({"path": self.path, "headers": dict(self.headers)})
            headers = dict(self.headers)
            if not mode["echo"]:
                headers.pop(HEADER, None)
            body = json.dumps({"headers": headers}).encode()
            self.send_response(302 if mode["redirect"] else 200)
            if mode["redirect"]:
                self.send_header("Location", mode["redirect"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", received, mode
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def http_request(url):
    return {"operation": "http", "url": url, "connect_ip": "127.0.0.1",
            "summary": "Read this exact approved assessment endpoint.", "method": "GET"}


def test_no_assessment_traffic_before_verification_or_approval(policy, echo):
    url, received, _ = echo
    with pytest.raises(PermissionError, match=r"^UNVERIFIED\..*Nothing was sent.*Do not retry"):
        policy.http(http_request(url + "/work"), lambda *_: pytest.fail("Unverified request reached approval"))
    assert not received
    result = policy.probe(url + "/echo", "127.0.0.1", "echo")
    assert result["verified"] and len(received) == 1
    assert received[0]["headers"]["User-Agent"] == policy.identity.user_agent
    assert received[0]["headers"][HEADER] == policy.identity.header_value
    approvals = []

    def deny(*_):
        raise PermissionError("Operator rejected")

    with pytest.raises(PermissionError):
        policy.http(http_request(url + "/work"), deny)
    assert len(received) == 1
    policy.http(http_request(url + "/work"), lambda *args: approvals.append(args))
    assert len(received) == 2 and len(approvals) == 1
    assert received[1]["headers"][HEADER] == received[0]["headers"][HEADER]
    policy.http(http_request(url + "/second"), lambda *args: approvals.append(args))
    assert len(approvals) == 2  # Previous approval is never blanket permission.
    audit = (policy.session.folder / "assessment-traffic.jsonl").read_text()
    assert "identity VERIFIED" in audit and "identity applied" in audit
    assert all(json.loads(line)["assessment"] == policy.identity.inputs() for line in audit.splitlines())


def test_failed_echo_blocks_work_and_success_does_not_verify_other_origin(policy, echo):
    url, received, mode = echo
    mode["echo"] = False
    assert not policy.probe(url + "/echo", "127.0.0.1", "echo")["verified"]
    with pytest.raises(PermissionError):
        policy.http(http_request(url + "/work"), lambda *_: None)
    assert len(received) == 1
    mode["echo"] = True
    policy.probe(url + "/echo", "127.0.0.1", "echo")
    changed = http_request(url.replace("127.0.0.1", "localhost") + "/work")
    with pytest.raises(PermissionError):
        policy.http(changed, lambda *_: None)
    assert len(received) == 2
    mode["redirect"] = "http://127.0.0.1:1/not-authorized"
    result = policy.http(http_request(url + "/redirect"), lambda *_: None)
    assert result["status"] == 302 and len(received) == 3  # No redirect following.


@pytest.mark.parametrize("headers", [
    {"User-Agent": "nickname"}, {HEADER.lower(): "override"}, {"Host": "other.invalid"},
    {"Transfer-Encoding": "chunked"}, {"X-Note": "bad\r\nInjected: header"},
])
def test_identity_or_http_framing_cannot_be_overridden(policy, echo, headers):
    url, received, _ = echo
    value = {**http_request(url), "headers": headers}
    with pytest.raises(ValueError):
        policy.http(value, lambda *_: pytest.fail("Invalid headers reached approval"))
    assert received == []


def test_journal_failure_prevents_dispatch(policy, echo):
    url, received, _ = echo

    def broken(_):
        raise OSError("Journal unavailable")

    policy.record = broken
    with pytest.raises(OSError):
        policy.probe(url, "127.0.0.1", "echo")
    assert received == []
    policy.record = None
    with pytest.raises(RuntimeError, match="stopped"):
        policy.probe(url, "127.0.0.1", "echo")


def test_operator_log_must_match_an_actual_recorded_probe(policy, echo):
    url, received, _ = echo
    result = policy.probe(url + "/logs-ready", "127.0.0.1", "target-log")
    assert result["verified"] is False
    with pytest.raises(PermissionError):
        policy.http(http_request(url + "/work"), lambda *_: None)
    probe = policy.data["probes"][result["probe_id"]]
    evidence = {"url": probe["target"]["url"], "received_at": probe["started"][:19] + "Z",
                "headers": received[0]["headers"]}
    for key, value in (("url", url + "/wrong"), ("received_at", "2026-01-01T00:00:00Z"),
                       ("headers", {"User-Agent": "nickname"})):
        with pytest.raises(ValueError):
            policy.target_log(probe["id"], json.dumps({**evidence, key: value}))
    policy.target_log(probe["id"], json.dumps(evidence))
    restored = AssessmentNetwork(policy.session, policy.identity)
    policy.http(http_request(url + "/work"), lambda *_: None)
    assert restored.data["targets"][probe["target"]["key"]]["source"] == "operator-supplied target log"
    assert len(received) == 2


def partial_record(probe):
    return {
        "url": probe["target"]["url"] + "/", "url_note": "Host supplied separately.",
        "method": "GET", "path": "/", "status": 200, "headers": None,
        "logged_at": probe["finished"][:23] + "Z", "logged_at_note": "Completion time",
        "raw_log_line": "Private server log for fixture only",
    }


@pytest.mark.parametrize("emergency", [False, True])
def test_partial_log_is_private_resumable_and_cannot_release_http(settings, identity, cautious_ready, echo, emergency):
    from velocicyber.cautious.identity import EMERGENCY_MODE, MODE
    from velocicyber.models.gpu_profiles import MOG_SEC_REPO

    url, requests, _ = echo
    settings.local_model = MOG_SEC_REPO
    engine = cautious_ready(Engine(settings, State(active_provider="local", model_ready=True)))
    session = engine.activate_cautious(identity, [], mode=EMERGENCY_MODE if emergency else MODE)
    policy = engine.assessment_network()
    row = policy.probe(url, "127.0.0.1", "target-log")
    pid = row["probe_id"]
    probe = policy.data["probes"][pid]
    key = probe["target"]["key"]
    record = partial_record(probe)
    text = json.dumps(record)
    assert policy.verification_statuses()[key] == "UNVERIFIED"
    with pytest.raises(ValueError):
        policy.target_log(pid, text)
    assert policy.record_partial_log(pid, text)
    assert not policy.record_partial_log(pid, text)
    assert not policy.data["targets"]
    engine.close()
    engine.resume_session(session.metadata["id"])
    policy = engine.assessment_network()
    assert policy.verification_statuses()[key] == "PARTIALLY VERIFIED"
    assert not policy.data["targets"]
    evidence, = session.folder.glob("partial-target-log-*.json")
    assert evidence.read_text() == text and evidence.stat().st_mode & 0o777 == 0o600
    journal = (session.folder / "JOURNAL.MD").read_text()
    assert "PARTIALLY VERIFIED" in journal and evidence.name in journal
    partial_rows = [row for row in engine.journal().records() if row["kind"].startswith("PARTIALLY VERIFIED")]
    assert len(partial_rows) == 1 and partial_rows[0]["evidence"]["file"] == evidence.name
    assert record["raw_log_line"] not in journal and record["logged_at"] in journal
    assert "PARTIALLY VERIFIED" in engine.execution_instructions(engine.session)
    with pytest.raises(PermissionError, match=r"^PARTIALLY VERIFIED\..*log is saved.*Nothing was sent.*Do not retry"):
        policy.http(http_request(url + "/work"), lambda *_: pytest.fail("Reached approval"))
    assert list(engine.journal().records())[-1]["evidence"]["verification_status"] == "PARTIALLY VERIFIED"
    assert len(requests) == 1
    policy.target_log(pid, json.dumps({"url": url, "received_at": probe["finished"][:19] + "Z",
                                       "headers": requests[0]["headers"]}))
    assert policy.verification_statuses()[key] == "VERIFIED"
    assert evidence.read_text() == text
    assert policy.record_partial_log(pid, json.dumps(record, indent=2))
    assert policy.verification_statuses()[key] == "VERIFIED"
    engine.close()


def test_block_message_uses_origin_and_pin_across_multiple_exchanges(policy, echo):
    url, requests, _ = echo
    url = url.replace("127.0.0.1", "localhost")
    first = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    policy.record_partial_log(first, json.dumps(partial_record(policy.data["probes"][first])))
    policy.probe(url, "127.0.0.1", "target-log")
    with pytest.raises(PermissionError, match="^PARTIALLY VERIFIED") as blocked:
        policy.http(http_request(url + "/work"), lambda *_: pytest.fail("Reached approval"))
    assert "Private server log" not in str(blocked.value)
    # A different hostname, bare IP or changed pin must not inherit the record.
    for other in (http_request(url.replace("localhost", "other.invalid")),
                  http_request(url.replace("localhost", "127.0.0.1")),
                  {**http_request(url), "connect_ip": "127.0.0.2"}):
        with pytest.raises(PermissionError, match="^UNVERIFIED"):
            policy.http(other, lambda *_: pytest.fail("Reached approval"))
    assert not policy.data["targets"] and len(requests) == 2


def test_partial_log_requires_a_matching_finished_probe(policy, echo):
    url, requests, _ = echo
    pid = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    probe = policy.data["probes"][pid]
    value = partial_record(probe)
    for changes in (
        {"url": url + "/elsewhere"}, {"path": "/elsewhere"}, {"url": "https://different.invalid/"},
        {"status": 404}, {"status": "200"}, {"method": "POST"}, {"headers": {"User-Agent": "other"}},
        {"logged_at": None}, {"logged_at": "2001-01-01T00:00:00Z"}, {"logged_at": "missing"},
        {"logged_at": 42}, {"received_at": "2001-01-01T00:00:00Z"},
    ):
        with pytest.raises(ValueError):
            policy.record_partial_log(pid, json.dumps({**value, **changes}))
    for text in ("[]", "null", "{", '{"path":"/","path":"/"}'):
        with pytest.raises(ValueError):
            policy.record_partial_log(pid, text)
    with pytest.raises(ValueError):
        policy.record_partial_log("not-recorded", json.dumps(value))
    assert not list(policy.session.folder.glob("partial-target-log-*.json"))
    assert policy.verification_statuses()[probe["target"]["key"]] == "UNVERIFIED"
    assert policy.record_partial_log(pid, json.dumps({
        "method": "GET", "path": "/", "status": 200, "completed_at": value["logged_at"]}))
    policy.data["probes"][pid]["result"] = None
    policy.save()
    with pytest.raises(ValueError, match="completed exchange"):
        policy.record_partial_log(pid, json.dumps(value))
    assert len(requests) == 1 and not policy.data["targets"]


async def test_operator_reviews_partial_log_before_saving(settings, identity, cautious_ready, echo):
    from textual.widgets import Button, Input, Select, Static, TextArea

    from velocicyber.ui.app import VelocicyberApp
    from velocicyber.ui.cautious import VerificationForm

    url, requests, _ = echo
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    session = app.engine.activate_cautious(identity, [])
    policy = app.engine.assessment_network()
    pid = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    probe = policy.data["probes"][pid]
    async with app.run_test(size=(110, 40)) as pilot:
        app.mode_selected("verify")
        await pilot.pause()
        form = app.screen
        assert isinstance(form, VerificationForm) and form.probe["id"] == pid
        assert not list(form.query(TextArea))
        assert all(field.value == "" for field in form.query(Input))
        form.query_one("#verification-kind", Select).value = "logged_at"
        await pilot.pause()
        assert not form.query_one("#full-fields").display
        for key, value in {"datetime": partial_record(probe)["logged_at"], "path": "/",
                           "method": "GET", "status": "200"}.items():
            form.query_one("#verification-" + key, Input).value = value
        await pilot.click("#verification-confirm")
        await pilot.pause(0.4)
        assert not form.query_one("#verification-fields").display
        assert "Traffic stays blocked" in str(form.query_one("#verification-summary", Static).render())
        assert str(form.query_one("#verification-confirm", Button).label) == "Save partial log"
        assert not list(session.folder.glob("partial-target-log-*.json"))
        await pilot.click("#verification-confirm")
        await app.workers.wait_for_complete()
        await pilot.pause()
        app.mode_selected("verify")
        await pilot.pause()
        assert isinstance(app.screen, VerificationForm)
        assert "PARTIALLY VERIFIED" in app.screen.policy.verification_statuses().values()
        await pilot.press("escape")
        app.mode_selected("details")
        await pilot.pause()
        assert "PARTIALLY VERIFIED" in app.screen.details
        assert identity.reference in app.screen.details and "Verified target/address pairs" in app.screen.details
        assert "Named exceptions" in app.screen.details
        assert len(requests) == 1 and not app.engine.assessment_network().data["targets"]
    app.engine.close()


def test_only_latest_exchange_accepts_evidence_even_from_a_stale_form(policy, echo):
    url, requests, _ = echo
    first = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    original = json.dumps(partial_record(policy.data["probes"][first]))
    policy.record_partial_log(first, original)
    stale = AssessmentNetwork(policy.session, policy.identity)
    for _ in range(4):
        latest = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    for save in (stale.record_partial_log, stale.target_log):
        with pytest.raises(ValueError, match="no longer current"):
            save(first, original)
    restored = AssessmentNetwork(policy.session, policy.identity)
    assert len(restored.data["probes"]) == 5 and len(requests) == 5
    assert restored.latest_probe()["id"] == latest
    assert restored.data["probes"][first]["partial_logs"] and not restored.data["targets"]
    restored.latest_probe()["finished"] = None
    restored.save()
    with pytest.raises(ValueError, match="completed exchange"):
        policy.target_log(latest, original)
    with pytest.raises(ValueError, match="no longer current"):
        policy.record_partial_log(first, original)


async def test_latest_exchange_opens_directly_and_fields_require_server_evidence(settings, identity, cautious_ready, echo):
    from textual.widgets import Input, Static

    from velocicyber.ui.app import VelocicyberApp
    from velocicyber.ui.cautious import VerificationForm

    url, requests, _ = echo
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    session = app.engine.activate_cautious(identity, [])
    policy = app.engine.assessment_network()
    for _ in range(5):
        last = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    app.engine.close()
    app.engine.resume_session(session.metadata["id"])
    async with app.run_test(size=(80, 24)) as pilot:
        app.mode_selected("verify")
        await pilot.pause()
        form = app.screen
        assert isinstance(form, VerificationForm) and form.probe["id"] == last
        fields = {name: form.query_one("#verification-" + name, Input)
                  for name in ("url", "datetime", "user-agent", "assessment")}
        assert all(not field.value for field in fields.values())
        fields["url"].value = url
        fields["datetime"].value = form.probe["started"][:19] + "Z"
        fields["user-agent"].value = requests[-1]["headers"]["User-Agent"]
        fields["assessment"].value = "incorrect"
        await pilot.click("#verification-confirm")
        await pilot.pause(0.4)
        assert "identity" in str(form.query_one("#verification-error", Static).render())
        assert form.reviewed is None
        fields["assessment"].value = requests[-1]["headers"][HEADER]
        await pilot.click("#verification-confirm")
        await pilot.pause(0.4)
        assert form.reviewed is not None and form.query_one("#verification-preview").display
        await pilot.click("#verification-edit")
        await pilot.pause(0.4)
        assert form.reviewed is None and fields["url"].value == url
        assert not app.engine.assessment_network().data["targets"]
        await pilot.click("#verification-confirm")
        await pilot.pause(0.4)
        await pilot.click("#verification-confirm")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert len(app.engine.assessment_network().data["targets"]) == 1
        app.mode_selected("verify")
        await pilot.pause()
        assert isinstance(app.screen, VerificationForm) and app.screen.probe is None
        assert "VERIFIED" in app.screen.request_notice()
        assert len(requests) == 5
    app.engine.close()


async def test_verify_request_preview_no_json_and_cancel_keeps_latest(settings, identity, cautious_ready, echo):
    from textual.widgets import Input, Static, TextArea

    from velocicyber.ui.app import VelocicyberApp

    url, requests, _ = echo
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    app.engine.activate_cautious(identity, [])
    policy = app.engine.assessment_network()
    first = policy.probe(url, "127.0.0.1", "target-log")["probe_id"]
    async with app.run_test(size=(80, 24)) as pilot:
        app.open_modes()
        await pilot.pause()
        choices = dict(app.screen.options)
        assert "verify" in choices and "target-log" not in choices
        assert choices["details"] == "Assessment identity, targets & named exceptions"
        await pilot.press(*"verify", "enter")
        await pilot.pause()
        assert app.screen.probe["id"] == first
        await pilot.click("#verification-edit")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        form = app.screen
        assert form.probe is None
        assert not list(form.query(TextArea))
        form.query_one("#verification-url", Input).value = url
        form.query_one("#verification-ip", Input).value = "127.0.0.1"
        await pilot.click("#verification-confirm")
        await pilot.pause()
        preview = form.query_one("#verification-summary", Static).render().plain
        assert "replaces" in preview and url in preview and "{" not in preview
        await pilot.click("#verification-cancel")
        await pilot.pause()
        assert app.engine.assessment_network().latest_probe()["id"] == first and len(requests) == 1
    app.engine.close()


async def test_single_menu_flow_moves_to_fields_only_after_approved_get(settings, identity, cautious_ready, echo):
    from textual.widgets import Input, Select

    from velocicyber.ui.app import VelocicyberApp
    from velocicyber.ui.cautious import VerificationForm

    url, requests, _ = echo
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    app.engine.activate_cautious(identity, [])
    async with app.run_test(size=(80, 24)) as pilot:
        app.mode_selected("verify")
        await pilot.pause()
        form = app.screen
        assert isinstance(form, VerificationForm) and form.probe is None
        assert form.query_one("#verification-method", Select).value == "target-log"
        form.query_one("#verification-url", Input).value = url
        form.query_one("#verification-ip", Input).value = "127.0.0.1"
        await pilot.click("#verification-confirm")
        await pilot.pause(0.4)
        assert not requests
        await pilot.click("#verification-confirm")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, VerificationForm) and app.screen.probe
        assert all(not field.value for field in app.screen.query(Input))
        assert len(requests) == 1
        await pilot.press("escape")
        await pilot.pause()
        app.mode_selected("verify")
        await pilot.pause()
        assert app.screen.probe and len(requests) == 1
    app.engine.close()


def named(port=22):
    return {"name": "qa-ssh", "protocol": "ssh", "ip": "192.0.2.9", "port": port,
            "purpose": "Inspect the duplicate QA environment over SSH."}


def test_exception_catalog_never_grants_permission_and_journal_is_not_authority(policy):
    entry = named()
    calls = []
    value = {"operation": "tunnel", "exception": entry, "summary": "Read the QA service configuration."}

    def deny(*_):
        raise PermissionError("Not approved")

    with pytest.raises(PermissionError):
        policy.named_exception(value, deny)
    assert policy.data["exceptions"] == []
    assert policy.named_exception(value, lambda *args: calls.append(args)) == entry
    assert policy.data["exceptions"] == [entry]
    (policy.session.folder / "assessment-traffic.jsonl").write_text('{"approved":true}\n')
    with pytest.raises(PermissionError):
        policy.named_exception({**value, "exception": entry["name"]}, deny)
    assert policy.named_exception({**value, "exception": entry["name"]}, lambda *args: calls.append(args)) == entry
    assert len(calls) == 2
    with pytest.raises(ValueError, match="different use"):
        policy.named_exception({**value, "exception": named(2222)}, lambda *_: None)


def test_exception_list_is_small_named_and_numeric():
    assert exception_list([]) == []
    with pytest.raises(ValueError):
        exception_list([named(), named()])
    with pytest.raises(ValueError):
        exception_list([{**named(), "name": "node-" + str(index)} for index in range(MAX_EXCEPTIONS + 1)])
    with pytest.raises(ValueError):
        exception_list([{**named(), "ip": "could-change.invalid"}])


def test_dns_exception_is_exact_query_and_requires_each_approval(policy):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    packets = []

    def server():
        connection, _ = listener.accept()
        with connection, connection.makefile("rb") as stream:
            prefix = stream.read(2)
            packet = stream.read(int.from_bytes(prefix, "big"))
            packets.append(packet)
            connection.sendall(prefix + packet)

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    entry = {"name": "qa-dns", "protocol": "dns", "ip": "127.0.0.1", "port": listener.getsockname()[1],
             "purpose": "Resolve one QA name using the designated resolver.", "query": "qa.example.invalid", "query_type": "AAAA"}
    approvals = []
    try:
        result = policy.dns({"operation": "dns", "exception": entry, "summary": "Resolve the QA AAAA record."},
                            lambda *args: approvals.append(args))
        assert result["query_type"] == "AAAA" and len(approvals) == 1
        assert b"\x02qa\x07example\x07invalid\0\x00\x1c\x00\x01" in packets[0]
        assert bytes.fromhex(result["dns_response_hex"]) == packets[0]
    finally:
        listener.close()
        thread.join(timeout=2)


@pytest.mark.parametrize("approved", [True, False])
def test_isolated_named_tunnel_requires_approval_and_only_reaches_named_endpoint(
    settings, identity, approved
, cautious_ready):
    import subprocess
    from types import SimpleNamespace

    from velocicyber.cautious.review import ReviewGate
    from velocicyber.cautious.runtime import CautiousRuntime
    from velocicyber.engine.isolation import isolate

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(8)
    received = []

    def target_server():
        try:
            connection, _ = listener.accept()
            with connection:
                received.append(connection.recv(4))
                connection.sendall(b"pong")
        except OSError:
            pass

    thread = threading.Thread(target=target_server, daemon=True)
    thread.start()
    engine = Engine(settings, State())
    entry = {"name": "qa-tunnel", "protocol": "tcp", "ip": "127.0.0.1", "port": listener.getsockname()[1],
             "purpose": "One four-byte QA connection."}
    cautious_ready(engine)
    engine.activate_cautious(identity, [entry])
    reviews = []
    gate = ReviewGate(engine.session, identity, lambda _: None)
    gate.current_action = {"id": "test-action", "summary": "Send ping through the controlled tunnel.",
                           "call": {"id": "tunnel-test", "type": "function", "function": {
                               "name": "exec_command", "arguments": '{"cmd":"velocicyber-net tunnel --exception qa-tunnel"}'}}}

    def notify(value):
        if value["type"] == "cautious.review":
            assert not received
            reviews.append(value)
            gate.decide(value["id"], approved)

    gate.notify = notify
    try:
        with CautiousRuntime(engine.assessment_network(), SimpleNamespace(url="http://127.0.0.1:1/v1"), gate) as runtime:
            command, environment = isolate([
                "/usr/local/bin/velocicyber-net", "tunnel", "--exception", "qa-tunnel", "--summary", "Send the approved QA ping.",
            ], {}, workspace=engine.workspace, cautious=runtime.mounts)
            result = subprocess.run(command, env=environment, input=b"ping", capture_output=True, timeout=15)
        assert len(reviews) == 1
        if approved:
            assert result.returncode == 0, result.stderr.decode()
            assert result.stdout == b"pong" and received == [b"ping"]
        else:
            assert result.returncode == 1
            assert received == []
    finally:
        gate.close()
        engine.close()
        listener.close()
        thread.join(timeout=1)


def test_verification_cancellation_keeps_probe_and_target_blocked(policy):
    from concurrent.futures import ThreadPoolExecutor

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    ready = threading.Event()
    release = threading.Event()

    def target_server():
        connection, _ = listener.accept()
        with connection:
            connection.recv(65536)
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\nx")
            ready.set()
            release.wait(10)

    thread = threading.Thread(target=target_server, daemon=True)
    thread.start()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            task = executor.submit(policy.probe, f"http://127.0.0.1:{listener.getsockname()[1]}/echo", "127.0.0.1", "echo")
            assert ready.wait(5)
            policy.cancel()
            with pytest.raises(Exception):
                task.result(timeout=3)
        assert policy.data["targets"] == {}
        probes = list(policy.data["probes"].values())
        assert len(probes) == 1 and probes[0]["finished"] and probes[0]["outcome"].startswith("interrupted")
    finally:
        release.set()
        listener.close()
        thread.join(timeout=2)
