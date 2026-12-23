"""Host-owned network policy; mode consent controls each brokered request."""

import base64
import hashlib
import http.client
import ipaddress
import json
import re
import secrets
import socket
import ssl
import struct
import threading
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

from velocicyber.cautious.identity import EMERGENCY_MODE, HEADER, clean_field, utc_instant
from velocicyber.engine.sessions import private_read, private_write
from velocicyber.journal import append_private

MAX_BODY = 2 * 1024 * 1024
MAX_EXCEPTIONS = 16


def now():
    return datetime.now(timezone.utc).isoformat()


def exception_entry(value):
    if not isinstance(value, dict):
        raise ValueError("Each named exception must be an object.")
    fields = {"name", "protocol", "ip", "port", "purpose"}
    if value.get("protocol") == "dns":
        fields |= {"query", "query_type"}
    if set(value) != fields:
        raise ValueError("An exception needs name, protocol, ip, port, purpose; DNS also needs query and query_type.")
    result = dict(value)
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", str(result["name"])):
        raise ValueError("Exception names use 1–32 lowercase letters, numbers or hyphens, starting with a letter.")
    if result["protocol"] not in {"tcp", "ssh", "dns"}:
        raise ValueError("Exception protocol must be tcp, ssh or dns.")
    result["ip"] = str(ipaddress.ip_address(result["ip"]))
    if type(result["port"]) is not int or not 1 <= result["port"] <= 65535:
        raise ValueError("Exception port must be between 1 and 65535.")
    result["purpose"] = clean_field(result["purpose"], "Exception purpose")
    if result["protocol"] == "dns":
        query = result["query"]
        if not isinstance(query, str) or len(query) > 253 or not all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
            for part in query.rstrip(".").split(".")
        ):
            raise ValueError("DNS exception query must be one literal DNS name, without wildcards.")
        if result["query_type"] not in {"A", "AAAA"}:
            raise ValueError("DNS exceptions support a single A or AAAA query over TCP.")
    return result


def exception_list(value):
    if not isinstance(value, list) or len(value) > MAX_EXCEPTIONS:
        raise ValueError(f"Provide a list of at most {MAX_EXCEPTIONS} named exceptions; [] means none.")
    entries = [exception_entry(entry) for entry in value]
    if len({entry["name"] for entry in entries}) != len(entries):
        raise ValueError("Exception names must be unique.")
    return entries


def target(url, connect_ip):
    url = clean_field(url, "Target URL", 4096)
    parsed = urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment or not url.isascii()):
        raise ValueError("Use an ASCII HTTP(S) URL without credentials or fragments.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid target port.")
    ip = str(ipaddress.ip_address(connect_ip))
    try:
        literal = str(ipaddress.ip_address(parsed.hostname))
    except ValueError:
        literal = None
    if literal and literal != ip:
        raise ValueError("A literal-IP URL must match the pinned connection IP.")
    host = parsed.hostname.lower()
    display = "[" + host + "]" if ":" in host else host
    origin = f"{parsed.scheme}://{display}:{port}"
    return {"url": url, "scheme": parsed.scheme, "host": host, "port": port, "ip": ip,
            "origin": origin, "key": origin + "|" + ip,
            "path": (parsed.path or "/") + ("?" + parsed.query if parsed.query else ""),
            "host_header": display + (":" + str(port) if port != (443 if parsed.scheme == "https" else 80) else "")}


def log_payload(text):
    if len(text.encode()) > MAX_BODY:
        raise ValueError("Target-log evidence is too large.")

    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON fields in target log.")
        return obj

    try:
        value = json.loads(text, object_pairs_hook=unique)
    except RecursionError:
        raise ValueError("Target-log JSON is nested too deeply.") from None
    if not isinstance(value, dict):
        raise ValueError("Paste a JSON object from the target log.")
    return value


def partial_log_match(probe, value):
    """Correlate a server log with one completed GET. Never certify identity."""
    if value.get("headers") not in (None, {}):
        raise ValueError("Partial records must omit headers or set them to null.")
    destination = probe["target"]
    result = probe.get("result") or {}
    if not probe.get("finished") or type(result.get("status")) is not int:
        raise ValueError("Choose a completed exchange with a recorded HTTP response.")
    if value.get("method") != "GET" or value.get("path") != destination["path"]:
        raise ValueError("The logged GET and path must match the selected exchange.")
    if type(value.get("status")) is not int or value["status"] != result["status"]:
        raise ValueError("The logged HTTP status must match the recorded response.")
    # A server may log only the path. Check any supplied URL, including the
    # equivalence of an omitted root path and '/', without inferring a host.
    if value.get("url") is not None:
        supplied = target(value["url"], destination["ip"])
        if supplied["key"] != destination["key"] or supplied["path"] != destination["path"]:
            raise ValueError("The supplied URL conflicts with the selected exchange.")
    start = datetime.fromisoformat(probe["started"]).timestamp()
    end = datetime.fromisoformat(probe["finished"]).timestamp()
    times = {}
    for key in ("logged_at", "completed_at", "received_at"):
        stamp = value.get(key)
        if stamp is None:
            continue
        if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", stamp):
            raise ValueError(f"{key} must be a UTC timestamp including seconds and ending in Z.")
        if not start - 5 <= datetime.fromisoformat(stamp).timestamp() <= end + 5:
            raise ValueError(f"{key} falls outside the recorded exchange (5 second tolerance).")
        times[key] = stamp
    if not times:
        raise ValueError("Include logged_at, completed_at or received_at from the server log.")
    return {"method": "GET", "status": result["status"], **times}


def connect(ip, port, timeout=20):
    # No implicit DNS: domain URLs require an explicitly pinned numeric address.
    address = ipaddress.ip_address(ip)
    connection = socket.socket(socket.AF_INET6 if address.version == 6 else socket.AF_INET, socket.SOCK_STREAM)
    connection.settimeout(timeout)
    try:
        connection.connect((str(address), port))
        return connection
    except BaseException:
        connection.close()
        raise


class PinnedConnection(http.client.HTTPConnection):
    def __init__(self, destination):
        super().__init__(destination["host"], destination["port"], timeout=20)
        self.destination = destination

    def connect(self):
        destination = self.destination
        raw = connect(destination["ip"], destination["port"], self.timeout)
        try:
            self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=destination["host"]) \
                if destination["scheme"] == "https" else raw
        except BaseException:
            raw.close()
            raise


class AssessmentNetwork:
    def __init__(self, session, identity, *, record=None):
        self.session, self.identity, self.record = session, identity, record
        self.path = session.folder / "assessment-network.json"
        self.lock = threading.Lock()
        self.broken = False
        self.connections = set()
        self.connections_lock = threading.Lock()
        self.cancelled = threading.Event()
        self._load_policy()

    def _load_policy(self):
        if not self.path.exists():
            raise ValueError("Assessment network policy is missing; do not run this session.")
        self.data = json.loads(private_read(self.path))
        if self.data.get("schema") != 1:
            raise ValueError("Unsupported assessment network policy.")
        exception_list(self.data.get("exceptions"))
        if not isinstance(self.data.get("targets"), dict) or not isinstance(self.data.get("probes"), dict):
            raise ValueError("Assessment target verification records are missing.")

    @staticmethod
    def initialize(session, exceptions):
        private_write(session.folder / "assessment-network.json", json.dumps({
            "schema": 1, "exceptions": exception_list(exceptions), "targets": {}, "probes": {},
        }) + "\n")

    def save(self):
        private_write(self.path, json.dumps(self.data) + "\n")

    def audit(self, kind, details):
        try:
            row = {"at": now(), "kind": kind, "assessment": self.identity.inputs(), **details}
            append_private(self.session.folder / "assessment-traffic.jsonl", json.dumps(row) + "\n")
            if self.record:
                self.record(row)
        except BaseException:
            self.broken = True
            raise

    def require_live(self):
        if self.broken or self.cancelled.is_set():
            raise RuntimeError("Assessment network access is stopped; no further traffic is allowed.")
        self.identity.check_window()

    def track(self, connection):
        with self.connections_lock:
            if self.cancelled.is_set():
                connection.close()
                raise RuntimeError("Assessment stopped before connecting.")
            self.connections.add(connection)

    def untrack(self, connection):
        with self.connections_lock:
            self.connections.discard(connection)
        connection.close()

    def cancel(self):
        self.cancelled.set()
        with self.connections_lock:
            for connection in tuple(self.connections):
                try:
                    raw = connection if isinstance(connection, socket.socket) else getattr(connection, "sock", None)
                    if raw:
                        raw.shutdown(socket.SHUT_RDWR)
                    connection.close()
                except OSError:
                    pass

    def _send(self, destination, method, headers, body, *, phase, request_id=None):
        self.require_live()
        request_id = request_id or uuid.uuid4().hex
        details = {"request_id": request_id, "phase": phase, "target": destination,
                   "method": method, "identity_headers": self.identity.headers(),
                   "body_sha256": hashlib.sha256(body).hexdigest(), "body_bytes": len(body)}
        self.audit("request prepared — not sent", details)
        connection = PinnedConnection(destination)
        self.track(connection)
        raw, deadline = None, None
        expired = threading.Event()
        try:
            connection.connect()
            raw = connection.sock
            self.track(raw)
            end = utc_instant(self.identity.utc_window.split("/")[1].strip())
            budget = min(60, max(0, (end - datetime.now(timezone.utc)).total_seconds()))

            def expire():
                expired.set()
                try:
                    raw.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            deadline = threading.Timer(budget, expire)
            deadline.daemon = True
            deadline.start()
            self.require_live()
            connection.request(method, destination["path"], body=body, headers={
                **headers, **self.identity.headers(), "Host": destination["host_header"], "Connection": "close",
            })
            self.audit("identity applied — request dispatched", details)
            response = connection.getresponse()
            payload = response.read(MAX_BODY + 1)
            if expired.is_set():
                raise TimeoutError("Assessment request exceeded its deadline.")
            self.require_live()
            truncated = len(payload) > MAX_BODY
            payload = payload[:MAX_BODY]
            result = {"request_id": request_id, "status": response.status,
                      "headers": dict(response.getheaders()), "body_base64": base64.b64encode(payload).decode(),
                      "truncated": truncated}
            self.audit("response received", {"request_id": request_id, "status": response.status,
                       "response_sha256": hashlib.sha256(payload).hexdigest(), "truncated": truncated})
            return result
        except BaseException as exc:
            self.audit("request interrupted — outcome may be uncertain", {"request_id": request_id,
                       "error_type": type(exc).__name__})
            raise
        finally:
            if deadline:
                deadline.cancel()
            if raw:
                self.untrack(raw)
            self.untrack(connection)

    def probe(self, url, ip, evidence_kind):
        """Operator-only, explicitly confirmed verification exchange. Never a helper operation."""
        if evidence_kind not in {"echo", "target-log"}:
            raise ValueError("Choose a header echo or operator-supplied target log.")
        destination = target(url, ip)
        with self.lock:
            self.require_live()
            self._load_policy()
            started = now()
            previous = self.latest_probe()
            self.audit("operator approved verification exchange", {
                "target": destination, "evidence_kind": evidence_kind,
                "previous_probe_id": previous["id"] if previous else None,
            })
            probe = {"id": uuid.uuid4().hex, "target": destination, "started": started, "finished": None,
                     "evidence_kind": evidence_kind, "result": None, "outcome": "sending"}
            self.data["probes"][probe["id"]] = probe
            self.save()
            try:
                result = self._send(destination, "GET", {}, b"", phase="operator-approved verification exchange",
                                    request_id=probe["id"])
                probe.update(result=result, outcome="response received")
            except BaseException:
                probe["outcome"] = "interrupted — receipt unconfirmed"
                raise
            finally:
                probe["finished"] = now()
                self.save()
            if evidence_kind == "echo":
                try:
                    echo = json.loads(base64.b64decode(result["body_base64"]))
                    if not 200 <= result["status"] < 300 or result["truncated"]:
                        raise ValueError
                    self.match_headers(echo["headers"])
                except (ValueError, KeyError, TypeError, UnicodeError):
                    self.audit("verification failed — target remains blocked", {"probe_id": probe["id"]})
                    return {"verified": False, "probe_id": probe["id"], "message":
                            "The response did not echo both exact identity values. Assessment traffic remains blocked."}
                self.verify(probe, "response echo", hashlib.sha256(base64.b64decode(result["body_base64"])).hexdigest())
                return {"verified": True, "probe_id": probe["id"], "message":
                        "Both identity values were echoed. Verified for this origin and pinned IP during this assessment."}
            return {"verified": False, "probe_id": probe["id"], "message":
                    "Verification exchange sent. Target remains blocked until matching target-log evidence is supplied."}

    def match_headers(self, headers):
        if not isinstance(headers, dict) or any(not isinstance(key, str) for key in headers):
            raise ValueError("Evidence must contain the received request headers.")
        lower = {key.lower(): value for key, value in headers.items()}
        if len(lower) != len(headers) or any(lower.get(key.lower()) != value for key, value in self.identity.headers().items()):
            raise ValueError("Evidence does not contain both exact stored identity values.")

    def verify(self, probe, source, evidence_sha):
        record = {"probe_id": probe["id"], "source": source, "evidence_sha256": evidence_sha,
                  "at": now(), "identity_sha256": hashlib.sha256(json.dumps(self.identity.headers(), sort_keys=True).encode()).hexdigest()}
        self.audit("identity VERIFIED", {"target": probe["target"], **record})
        self.data["targets"][probe["target"]["key"]] = record
        self.save()

    def verification_statuses(self):
        """Display only. HTTP authorization consults fully verified targets alone."""
        statuses = {}
        for probe in self.data["probes"].values():
            key = probe["target"]["key"]
            statuses.setdefault(key, "UNVERIFIED")
            if probe.get("partial_logs"):
                statuses[key] = "PARTIALLY VERIFIED"
        expected = hashlib.sha256(json.dumps(self.identity.headers(), sort_keys=True).encode()).hexdigest()
        for key, record in self.data["targets"].items():
            if record.get("identity_sha256") == expected:
                statuses[key] = "VERIFIED"
        return statuses

    def latest_probe(self):
        # Each approved GET is appended before dispatch. Never fall back to an
        # older exchange, even if the latest was interrupted or has no evidence.
        return next(reversed(self.data["probes"].values()), None)

    def pending_probe(self):
        probe = self.latest_probe()
        if (probe and probe.get("finished") and type((probe.get("result") or {}).get("status")) is int
                and self.verification_statuses()[probe["target"]["key"]] != "VERIFIED"):
            return probe
        return None

    def evidence_probe(self, probe_id):
        """Only the latest completed exchange can receive operator evidence."""
        probe = self.latest_probe()
        if not probe or probe.get("id") != probe_id:
            raise ValueError("This exchange is no longer current. Reopen /Modes > Verify target.")
        if not probe.get("finished") or type((probe.get("result") or {}).get("status")) is not int:
            raise ValueError("The latest request has no completed exchange. Previous requests are read-only.")
        return probe

    def record_partial_log(self, probe_id, text):
        """Archive supporting evidence separately from identity verification."""
        with self.lock:
            self.require_live()
            self._load_policy()
            probe = self.evidence_probe(probe_id)
            match = partial_log_match(probe, log_payload(text))
            digest = hashlib.sha256(text.encode()).hexdigest()
            if digest in probe.get("partial_logs", {}):
                return False
            filename = f"partial-target-log-{digest}.json"
            private_write(self.session.folder / filename, text)
            record = {"file": filename, "evidence_sha256": digest, "saved_at": now(), **match}
            self.audit("PARTIALLY VERIFIED — supporting log only, no identity proof",
                       {"probe_id": probe_id, "actor": "operator", **record})
            probe.setdefault("partial_logs", {})[digest] = record
            self.save()
            return True

    def validate_target_log(self, probe_id, text):
        probe = self.evidence_probe(probe_id)
        if self.verification_statuses()[probe["target"]["key"]] == "VERIFIED":
            raise ValueError("This target was already verified. No existing evidence was changed.")
        value = log_payload(text)
        self.match_headers(value.get("headers"))
        if value.get("url") != probe["target"]["url"]:
            raise ValueError("The target log must match the exact verification URL.")
        received = utc_instant(value["received_at"])
        start = datetime.fromisoformat(probe["started"])
        end = datetime.fromisoformat(probe["finished"])
        if not start.timestamp() - 5 <= received.timestamp() <= end.timestamp() + 5:
            raise ValueError("The target-log timestamp must match the recorded exchange (within 5 seconds).")
        return probe

    def target_log(self, probe_id, text):
        """Only invoked from the operator UI, never by a model/tool endpoint."""
        with self.lock:
            self.require_live()
            self._load_policy()
            probe = self.validate_target_log(probe_id, text)
            evidence = self.session.folder / ("target-log-" + probe_id + ".json")
            private_write(evidence, text)
            self.verify(probe, "operator-supplied target log", hashlib.sha256(text.encode()).hexdigest())

    def http(self, value, approve):
        destination = target(value.get("url"), value.get("connect_ip"))
        method = value.get("method", "GET")
        if method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
            raise ValueError("Unsupported assessment HTTP method.")
        headers = value.get("headers", {})
        if not isinstance(headers, dict) or len(headers) > 64:
            raise ValueError("Invalid request headers.")
        for key, item in headers.items():
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9-]+", key):
                raise ValueError("Invalid HTTP header name.")
            if key.lower() in {"user-agent", HEADER.lower(), "host", "connection", "content-length", "transfer-encoding", "upgrade", "expect"}:
                raise ValueError("Identity and HTTP framing headers are controlled by the harness.")
            clean_field(item, "HTTP header", 8192)
            if not item.isascii():
                raise ValueError("HTTP header values must be ASCII.")
        body = base64.b64decode(value.get("body_base64", ""), validate=True)
        if len(body) > MAX_BODY:
            raise ValueError("Assessment request body exceeds 2 MiB.")
        summary = clean_field(value.get("summary"), "Request explanation", 8000)
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Another assessment network action is active; wait for it to finish.")
        try:
            self.require_live()
            verified = self.data["targets"].get(destination["key"])
            expected = hashlib.sha256(json.dumps(self.identity.headers(), sort_keys=True).encode()).hexdigest()
            if not verified or verified.get("identity_sha256") != expected:
                # The target is already blocked. Use the same display status as /Modes
                # so an archived partial log isn't mistaken for a failed save.
                status = self.verification_statuses().get(destination["key"], "UNVERIFIED")
                self.audit("unverified target blocked — nothing sent",
                           {"target": destination, "verification_status": status})
                if status == "PARTIALLY VERIFIED":
                    raise PermissionError(
                        "PARTIALLY VERIFIED. A matching server log is saved, but receipt of both identity "
                        "headers is not verified. Nothing was sent. Do not retry. Pause live work until the "
                        "operator confirms VERIFIED in /Modes > Verify target."
                    )
                raise PermissionError(
                    "UNVERIFIED. Target identity is not verified. Nothing was sent. Do not retry. "
                    "Only the operator can verify a target in /Modes."
                )
            details = {"operation": "http", "target": destination, "method": method,
                       "headers": {**headers, **self.identity.headers()}, "body_base64": value.get("body_base64", ""),
                       "verification": verified}
            approve(summary, details)
            self.require_live()
            return self._send(destination, method, headers, body, phase="assessment")
        finally:
            self.lock.release()

    def named_exception(self, value, approve):
        """Release one exact endpoint under the mode policy; never authorize from a journal."""
        self.require_live()
        entries = {item["name"]: item for item in self.data["exceptions"]}
        candidate = value.get("exception")
        if isinstance(candidate, str):
            if candidate not in entries:
                raise ValueError("Unknown exception name. Propose a complete named exception for review.")
            entry = entries[candidate]
        else:
            entry = exception_entry(candidate)
            if entry["name"] in entries and entries[entry["name"]] != entry:
                raise ValueError("That exception name already describes a different use case. Choose another name.")
            if entry["name"] not in entries and len(entries) >= MAX_EXCEPTIONS:
                raise ValueError("The named exception list is full; start a new assessment to revise its scope.")
        summary = clean_field(value.get("summary"), "Exception use explanation", 8000)
        operation = value.get("operation")
        if (operation == "dns") != (entry["protocol"] == "dns"):
            raise ValueError("Use the DNS operation for DNS exceptions; tunnels support tcp or ssh only.")
        approve(summary, {"operation": operation, "named_exception": entry,
                          "new_entry": entry["name"] not in entries,
                          "identity": "HTTP identity cannot be applied; this is an explicit untagged exception.",
                          "permission": ("This connection/query uses the exact exception authorized at Emergency Response setup; "
                                         "the saved scope and UTC window still apply."
                                         if self.session.metadata.get("mode") == EMERGENCY_MODE else
                                         "This single connection/query only; saving the name grants no future permission.")})
        self.require_live()
        entries[entry["name"]] = entry
        self.data["exceptions"] = list(entries.values())
        self.audit("named exception approved for one use", {"exception": entry})
        self.save()
        return entry

    def dns(self, value, approve):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Another network action is active.")
        try:
            entry = self.named_exception(value, approve)
            packet_id = secrets.token_bytes(2)
            query = b"".join(bytes([len(part)]) + part.encode("ascii") for part in entry["query"].rstrip(".").split(".")) + b"\0"
            packet = packet_id + struct.pack("!HHHHH", 0x100, 1, 0, 0, 0) + query + struct.pack("!HH", 1 if entry["query_type"] == "A" else 28, 1)
            self.require_live()
            connection = connect(entry["ip"], entry["port"])
            self.track(connection)
            try:
                connection.sendall(struct.pack("!H", len(packet)) + packet)
                stream = connection.makefile("rb")
                with stream:
                    prefix = stream.read(2)
                    if len(prefix) != 2:
                        raise ValueError("Incomplete DNS response.")
                    response = stream.read(struct.unpack("!H", prefix)[0])
                if response[:2] != packet_id:
                    raise ValueError("DNS response ID mismatch.")
                self.audit("named DNS exception used", {"exception": entry, "response_sha256": hashlib.sha256(response).hexdigest()})
                return {"query": entry["query"], "query_type": entry["query_type"], "dns_response_hex": response.hex()}
            finally:
                self.untrack(connection)
        finally:
            self.lock.release()
