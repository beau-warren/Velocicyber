#!/usr/bin/python3
"""Standalone client mounted read-only inside Cautious network namespaces."""

import argparse
import base64
import json
import socket
import sys
import threading

ENDPOINT = ("127.0.0.1", 18081)


def main():
    parser = argparse.ArgumentParser(description="Controlled assessment requests and read-only GitHub source imports.")
    parser.add_argument("operation", choices=("http", "dns", "tunnel", "github-import"))
    parser.add_argument("--summary", required=True, help="Explain this exact request or exception use for the operator.")
    parser.add_argument("--repo", help="GitHub source as owner/repository.")
    parser.add_argument("--folder", default="", help="Optional repository subfolder to copy.")
    parser.add_argument("--url")
    parser.add_argument("--connect-ip", help="Pinned numeric target IP; no automatic DNS.")
    parser.add_argument("--method", default="GET")
    parser.add_argument("--headers", default="{}", help="Additional HTTP headers as a JSON object.")
    parser.add_argument("--body-file")
    parser.add_argument("--exception", help="Existing exception name, or a complete new exception as a JSON object.")
    args = parser.parse_args()
    value = {"operation": args.operation, "summary": args.summary}
    if args.operation == "http":
        body = b""
        if args.body_file:
            with open(args.body_file, "rb") as stream:
                body = stream.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                parser.error("Body exceeds 2 MiB.")
        value.update(url=args.url, connect_ip=args.connect_ip, method=args.method,
                     headers=json.loads(args.headers), body_base64=base64.b64encode(body).decode())
    elif args.operation == "github-import":
        if not args.repo:
            parser.error("--repo is required")
        value.update(repo=args.repo, folder=args.folder)
    else:
        if not args.exception:
            parser.error("--exception is required")
        value["exception"] = json.loads(args.exception) if args.exception.startswith("{") else args.exception
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.connect(ENDPOINT)
        connection.sendall(json.dumps(value).encode() + b"\n")
        with connection.makefile("rb") as stream:
            line = stream.readline(4 * 1024 * 1024)
            result = json.loads(line)
            if "error" in result:
                print("Assessment request blocked: " + result["error"], file=sys.stderr)
                return 1
            if args.operation == "tunnel":
                def write_input():
                    try:
                        while chunk := sys.stdin.buffer.read1(65536):
                            connection.sendall(chunk)
                        connection.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                thread = threading.Thread(target=write_input, daemon=True)
                thread.start()
                while chunk := stream.read1(65536):
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()
                return 0
            if args.operation == "http":
                body = base64.b64decode(result.pop("body_base64"))
                print(json.dumps(result), flush=True)
                sys.stdout.buffer.write(body + b"\n")
            else:
                print(json.dumps(result))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        print("Assessment helper: " + str(error), file=sys.stderr)
        sys.exit(1)
