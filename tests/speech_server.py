"""A small OpenAI-compatible speech-to-text server that remembers requests."""

import io
import json
import threading
import wave
from array import array
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class SpeechServer:
    def __init__(self) -> None:
        self.text = "How many orders are paid?"
        self.status = 200
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                head = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n"
                form = BytesParser(policy=HTTP).parsebytes(head.encode() + body)
                fields = {
                    part.get_param("name", header="content-disposition"): (
                        part.get_payload(decode=True)
                    )
                    for part in form.iter_parts()
                }
                outer.requests.append(
                    {
                        "path": self.path,
                        "key": self.headers.get("Authorization"),
                        **{
                            k: v if k == "file" else v.decode()
                            for k, v in fields.items()
                        },
                    }
                )
                reply = {"text": outer.text}
                if outer.status != 200:
                    reply = {"error": {"message": "refused sk-secret"}}
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())

            def log_message(self, *args) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def recording(seconds: float = 1.0, loudness: int = 9000, rate: int = 16_000) -> bytes:
    samples = array(
        "h",
        (loudness if i // 40 % 2 else -loudness for i in range(int(seconds * rate))),
    )
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(samples.tobytes())
    return out.getvalue()
