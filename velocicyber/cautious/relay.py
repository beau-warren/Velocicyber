"""Standalone loopback-to-UDS inference relay inside an isolated network namespace."""

import ctypes
import select
import socket
import socketserver
import subprocess
import sys
import threading


class Relay(socketserver.BaseRequestHandler):
    def handle(self):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as upstream:
            upstream.connect(self.server.upstream)
            peers = {self.request: upstream, upstream: self.request}
            readers = list(peers)
            while readers:
                ready, _, _ = select.select(readers, [], [], 1)
                for source in ready:
                    data = source.recv(65536)
                    if data:
                        peers[source].sendall(data)
                    else:
                        readers.remove(source)
                        peers[source].shutdown(socket.SHUT_WR)


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    # Do not let an engine child inspect/steal the trusted relay's descriptors.
    if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) != 0:  # PR_SET_DUMPABLE
        sys.exit("Cannot protect the assessment relay")
    with Server(("127.0.0.1", 18080), Relay) as inference, Server(("127.0.0.1", 18081), Relay) as assessment:
        inference.upstream = "/run/velocicyber/inference.sock"
        assessment.upstream = "/run/velocicyber/assessment.sock"
        for server in (inference, assessment):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            result = subprocess.call(["/usr/bin/python3", "/run/velocicyber/restricted_exec.py", *sys.argv[1:]])
        finally:
            inference.shutdown()
            assessment.shutdown()
        sys.exit(result)
