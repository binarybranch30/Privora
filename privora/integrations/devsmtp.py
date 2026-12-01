"""A local SMTP sink for development and tests (standard library only; stands in for Mailpit/MailHog).

    python -m privora.integrations.devsmtp --port 3161 --out logs/mail

Accepts mail on 127.0.0.1 only and saves each message as an .eml file. Point a workspace at it with
`LIVE_SMTP_URL=smtp://127.0.0.1:3161`. It never relays anything. Optional `--user/--password` require AUTH PLAIN/LOGIN.
"""
import argparse
import base64
import binascii
import socketserver
import threading
import time
from email import message_from_bytes, policy
from pathlib import Path

MAX_MESSAGE_BYTES = 10_000_000


class Sink:
    def __init__(self, port=0, *, out=None, username="", password=""):
        self.messages = []  # (envelope_from, [recipients], raw bytes)
        self.out = Path(out) if out else None
        self.username, self.password = username, password
        self.logins = []
        sink = self

        class Handler(socketserver.StreamRequestHandler):
            timeout = 30

            def send(self, line):
                self.wfile.write(line.encode() + b"\r\n")
                self.wfile.flush()

            def handle(self):
                sender, recipients, authed = None, [], not sink.username
                self.send("220 privora-devsmtp ready")
                while True:
                    raw = self.rfile.readline(4096)
                    if not raw:
                        return
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    verb, _, arg = line.partition(" ")
                    verb = verb.upper()
                    if verb in {"EHLO", "HELO"}:
                        if verb == "HELO":
                            self.send("250 privora-devsmtp")
                        else:
                            self.wfile.write(b"250-privora-devsmtp\r\n250-SIZE 10000000\r\n")
                            self.send("250 AUTH PLAIN LOGIN" if sink.username else "250 8BITMIME")
                    elif verb == "AUTH":
                        authed = self.auth(arg)
                        self.send("235 accepted" if authed else "535 rejected")
                    elif verb == "MAIL":
                        if not authed:
                            self.send("530 authentication required")
                            continue
                        sender, recipients = arg.partition(":")[2].strip().split(" ")[0].strip("<>"), []
                        self.send("250 ok")
                    elif verb == "RCPT":
                        recipients.append(arg.partition(":")[2].strip().strip("<>"))
                        self.send("250 ok")
                    elif verb == "DATA":
                        if sender is None or not recipients:
                            self.send("503 need MAIL and RCPT")
                            continue
                        self.send("354 end with <CRLF>.<CRLF>")
                        chunks, size = [], 0
                        while True:
                            part = self.rfile.readline(65536)
                            if not part or part in {b".\r\n", b".\n"}:
                                break
                            if part.startswith(b".."):
                                part = part[1:]
                            size += len(part)
                            if size <= MAX_MESSAGE_BYTES:
                                chunks.append(part)
                        sink.keep(sender, recipients, b"".join(chunks))
                        sender, recipients = None, []
                        self.send("250 queued")
                    elif verb == "RSET":
                        sender, recipients = None, []
                        self.send("250 ok")
                    elif verb == "NOOP":
                        self.send("250 ok")
                    elif verb == "QUIT":
                        self.send("221 bye")
                        return
                    else:
                        self.send("502 not implemented")

            def auth(self, arg):
                mechanism, _, initial = arg.partition(" ")
                try:
                    if mechanism.upper() == "PLAIN":
                        if not initial:
                            self.send("334 ")
                            initial = self.rfile.readline(4096).decode().strip()
                        _, user, secret = base64.b64decode(initial).decode().split("\0")
                    elif mechanism.upper() == "LOGIN":
                        if not initial:
                            self.send("334 VXNlcm5hbWU6")
                            initial = self.rfile.readline(4096).decode().strip()
                        user = base64.b64decode(initial).decode()
                        self.send("334 UGFzc3dvcmQ6")
                        secret = base64.b64decode(self.rfile.readline(4096).strip()).decode()
                    else:
                        return False
                except (ValueError, binascii.Error, UnicodeDecodeError):
                    return False
                sink.logins.append(user)
                return user == sink.username and secret == sink.password

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = Server(("127.0.0.1", port), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def keep(self, sender, recipients, data):
        self.messages.append((sender, recipients, data))
        if self.out:
            self.out.mkdir(parents=True, exist_ok=True)
            (self.out / f"{time.strftime('%Y%m%d-%H%M%S')}-{len(self.messages):04d}.eml").write_bytes(data)

    def parsed(self):
        return [message_from_bytes(data, policy=policy.default) for _, _, data in self.messages]

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=3161)
    parser.add_argument("--out", default="logs/mail")
    parser.add_argument("--user", default="")
    parser.add_argument("--password", default="")
    args = parser.parse_args()
    with Sink(args.port, out=args.out, username=args.user, password=args.password) as sink:
        print(f"Saving mail sent to smtp://127.0.0.1:{sink.port} in {args.out}/ (Ctrl+C to stop)", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
