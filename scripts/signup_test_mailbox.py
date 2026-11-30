"""Loopback SMTP sink for owned synthetic browser tests; never used by production apps."""

from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
import hashlib
from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
from tempfile import TemporaryDirectory
from threading import Thread


@contextmanager
def signup_mailbox():
    with TemporaryDirectory(prefix="nss-synthetic-mail-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o700)

        class Handler(StreamRequestHandler):
            def handle(self):
                self.wfile.write(b"220 synthetic local SMTP\r\n")
                while line := self.rfile.readline(8192):
                    command = line.split(b" ", 1)[0].strip().upper()
                    if command in {b"EHLO", b"HELO"}:
                        self.wfile.write(b"250-synthetic\r\n250 SMTPUTF8\r\n")
                    elif command == b"DATA":
                        self.wfile.write(b"354 send message\r\n")
                        content = bytearray()
                        while (piece := self.rfile.readline(8192)) != b".\r\n":
                            if not piece or len(content) > 16384:
                                return
                            content.extend(piece)
                        message = BytesParser(policy=policy.default).parsebytes(bytes(content))
                        key = hashlib.sha256(str(message["To"]).lower().encode()).hexdigest()
                        token = message.get_content().strip().splitlines()[-1]
                        path = directory / (key + ".code")
                        path.write_text(token)
                        path.chmod(0o600)
                        self.wfile.write(b"250 accepted\r\n")
                    elif command == b"QUIT":
                        self.wfile.write(b"221 bye\r\n")
                        return
                    else:
                        self.wfile.write(b"250 OK\r\n")

        server = ThreadingTCPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                {
                    "SIGNUP_SMTP_HOST": "127.0.0.1",
                    "SIGNUP_SMTP_PORT": str(server.server_address[1]),
                    "SIGNUP_SMTP_MODE": "local",
                    "SIGNUP_SMTP_FROM": "fixture@example.test",
                    "SIGNUP_SMTP_USERNAME": "",
                    "SIGNUP_SMTP_PASSWORD": "",
                },
                str(directory),
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
