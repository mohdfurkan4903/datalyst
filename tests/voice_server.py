"""A stand-in for the natural voice (Pocket TTS) that remembers what it was asked."""

import struct
import threading
import time
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

RATE = 24_000
UNKNOWN_LENGTH = 2_000_000_000


def sound_of_unknown_length(seconds: float = 0.5) -> bytes:
    """Like the real one: the header is sent before the length is known."""
    head = b"RIFF" + struct.pack("<I", UNKNOWN_LENGTH + 36) + b"WAVEfmt "
    head += struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16)
    head += b"data" + struct.pack("<I", UNKNOWN_LENGTH)
    return head + b"\x10\x20" * int(seconds * RATE)


class VoiceServer:
    def __init__(self) -> None:
        self.status = 200
        self.sound = sound_of_unknown_length()
        self.seconds_between_parts = 0.0
        self.breaks_off = False
        self.is_done = threading.Event()
        self.requests: list[dict[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            headers: Message

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                form = {name: values[0] for name, values in parse_qs(body).items()}
                outer.requests.append({"path": self.path, **form})
                self.send_response(outer.status)
                self.send_header("Content-Type", "audio/wav")
                half = len(outer.sound) // 2
                if outer.breaks_off:
                    self.send_header("Content-Length", str(len(outer.sound)))
                self.end_headers()
                if outer.breaks_off:
                    self.wfile.write(outer.sound[:half])
                    return
                for part in (outer.sound[:half], outer.sound[half:]):
                    self.wfile.write(part)
                    self.wfile.flush()
                    time.sleep(outer.seconds_between_parts)
                outer.is_done.set()

            def log_message(self, *args) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
