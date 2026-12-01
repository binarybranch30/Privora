"""A local stand-in for an n8n webhook: receives Privora events and verifies their signatures.

Use it to check a LIVE_WEBHOOKS entry before you have n8n running, or in tests:

    PRIVORA_WEBHOOK_SECRET=... python integrations/n8n/verify_receiver.py --port 3150 [--log events.jsonl]

and in the workspace env file:  LIVE_WEBHOOKS=local|http://127.0.0.1:3150/hook|*|<the same secret>

It checks the signature twice, the way a receiver can: over the raw body, and over the body parsed and
re-serialised compactly (what the n8n workflows do with JSON.stringify). It answers 401 for a bad
signature (Privora does not retry a 4xx), 200 otherwise, and ignores an event id it has already seen.
Standard library only.
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 64_000


def signature(secret, body):
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def check(secret, body, header):
    """(raw_ok, reserialised_ok). Both use constant-time comparison."""
    header = (header or "").strip()
    raw = bool(header) and hmac.compare_digest(signature(secret, body), header)
    try:
        again = json.dumps(json.loads(body), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return raw, False
    return raw, bool(header) and hmac.compare_digest(signature(secret, again), header)


class Receiver(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, secret, log_path=None):
        super().__init__(address, Handler)
        self.secret, self.log_path = secret, log_path
        self.events, self.rejected, self.seen = [], 0, set()
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server: Receiver

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self.answer(413 if length > MAX_BODY else 400, {"error": "body size"})
        body = self.rfile.read(length)
        raw, reserialised = check(self.server.secret, body, self.headers.get("X-Privora-Signature"))
        if not (raw and reserialised):
            with self.server.lock:
                self.server.rejected += 1
            return self.answer(401, {"error": "invalid signature"})
        envelope = json.loads(body)
        if self.headers.get("X-Privora-Event-Id") != envelope.get("id") or self.headers.get("X-Privora-Event") != envelope.get("type"):
            return self.answer(400, {"error": "headers do not match the body"})
        with self.server.lock:
            duplicate = envelope["id"] in self.server.seen
            self.server.seen.add(envelope["id"])
            if not duplicate:
                self.server.events.append(envelope)
                if self.server.log_path:
                    with open(self.server.log_path, "a", encoding="utf-8") as log:
                        log.write(json.dumps(envelope, ensure_ascii=False) + "\n")
        print(f"{envelope['type']:<20} {envelope['id']} {'(duplicate)' if duplicate else ''}", file=sys.stderr)
        return self.answer(200, {"received": envelope["id"], "duplicate": duplicate})

    def answer(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3150)
    parser.add_argument("--log", help="append each verified event to this JSON Lines file")
    args = parser.parse_args()
    secret = os.environ.get("PRIVORA_WEBHOOK_SECRET", "")
    if len(secret) < 16:
        parser.error("set PRIVORA_WEBHOOK_SECRET to the webhook's secret (at least 16 characters)")
    server = Receiver((args.host, args.port), secret, args.log)
    print(f"Listening on http://{args.host}:{server.server_port}/hook", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
