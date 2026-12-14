"""Two narrow Unix sockets: fixed inference transport and approved assessment traffic."""

import json
import select
import socket
import socketserver
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

from velocicyber.cautious.network import connect


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def handle_error(self, *_):
        pass  # A disconnected helper cannot print private request data in a traceback.


class CautiousRuntime:
    def __init__(self, policy, proxy, gate, *, source_import=None):
        self.policy, self.proxy, self.gate = policy, proxy, gate
        self.source_import = source_import
        self.stopped = threading.Event()
        self.sockets, self.servers, self.threads = set(), [], []
        self.lock = threading.Lock()

    def track(self, connection):
        with self.lock:
            if self.stopped.is_set():
                connection.close()
                raise RuntimeError("Assessment runtime is stopping.")
            self.sockets.add(connection)

    def untrack(self, connection):
        with self.lock:
            self.sockets.discard(connection)
        connection.close()

    def forward(self, left, right, *, assessment=False):
        peers, counts = {left: right, right: left}, [0, 0]
        readers = list(peers)
        while readers and not self.stopped.is_set():
            if assessment:
                self.policy.require_live()
            ready, _, _ = select.select(readers, [], [], 0.5)
            for source in ready:
                chunk = source.recv(65536)
                if chunk:
                    peers[source].sendall(chunk)
                    counts[0 if source is left else 1] += len(chunk)
                else:
                    readers.remove(source)
                    peers[source].shutdown(socket.SHUT_WR)
        return counts

    def __enter__(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="vc-assessment-")
        folder = Path(self.temporary.name)
        owner = self
        provider_port = urlsplit(self.proxy.url).port

        class Inference(socketserver.BaseRequestHandler):
            def handle(self):
                owner.track(self.request)
                upstream = None
                try:
                    upstream = connect("127.0.0.1", provider_port)
                    owner.track(upstream)
                    owner.forward(self.request, upstream)
                finally:
                    if upstream:
                        owner.untrack(upstream)
                    owner.untrack(self.request)

        class Assessment(socketserver.StreamRequestHandler):
            def handle(self):
                owner.track(self.request)
                established = False
                try:
                    self.request.settimeout(30)
                    line = self.rfile.readline(4 * 1024 * 1024 + 1)
                    if not line.endswith(b"\n") or len(line) > 4 * 1024 * 1024:
                        raise ValueError("Invalid assessment request size.")
                    value = json.loads(line)
                    self.request.settimeout(None)
                    if not isinstance(value, dict):
                        raise ValueError("Assessment requests must be JSON objects.")
                    operation = value.get("operation")
                    approve = owner.gate.network_action
                    if operation == "http":
                        result = owner.policy.http(value, approve)
                    elif operation == "github-import" and owner.source_import is not None:
                        result = owner.source_import(owner.policy, value, approve)
                    elif operation == "dns":
                        result = owner.policy.dns(value, approve)
                    elif operation == "tunnel":
                        if not owner.policy.lock.acquire(blocking=False):
                            raise RuntimeError("Another assessment network action is active.")
                        remote = None
                        entry = None
                        try:
                            entry = owner.policy.named_exception(value, approve)
                            owner.policy.require_live()
                            remote = connect(entry["ip"], entry["port"])
                            owner.track(remote)
                            owner.policy.audit("named tunnel opened — identity exception", {"exception": entry})
                            self.wfile.write(b'{"connected":true}\n')
                            self.wfile.flush()
                            established = True
                            counts = owner.forward(self.request, remote, assessment=True)
                            owner.policy.audit("named tunnel closed", {"exception": entry, "bytes_sent": counts[0], "bytes_received": counts[1]})
                        finally:
                            if remote:
                                owner.untrack(remote)
                            owner.policy.lock.release()
                        return
                    else:
                        raise ValueError("Unsupported assessment operation. Verification is operator-only in /Modes.")
                    self.wfile.write(json.dumps(result).encode() + b"\n")
                    self.wfile.flush()
                except Exception as error:
                    # Error strings come from validation, socket errors or our host policy.
                    if not established:
                        try:
                            self.wfile.write(json.dumps({"error": str(error)}).encode() + b"\n")
                            self.wfile.flush()
                        except OSError:
                            pass
                    owner.policy.audit("network action stopped", {"error_type": type(error).__name__})
                finally:
                    owner.untrack(self.request)

        try:
            for name, handler in (("inference.sock", Inference), ("assessment.sock", Assessment)):
                server = UnixServer(str(folder / name), handler)
                self.servers.append(server)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                self.threads.append(thread)
                thread.start()
            self.proxy.engine_url = "http://127.0.0.1:18080/v1"
            self.mounts = {"inference_socket": folder / "inference.sock", "assessment_socket": folder / "assessment.sock"}
            return self
        except BaseException:
            self.__exit__()
            raise

    def cancel(self):
        self.stopped.set()
        self.policy.cancel()
        with self.lock:
            for connection in tuple(self.sockets):
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                connection.close()

    def __exit__(self, *_):
        self.cancel()
        for server in self.servers:
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=2)
        self.temporary.cleanup()
