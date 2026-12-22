"""A TLS endpoint in front of a plain TCP server, for a database whose own TLS
is hard to set up in a test (Oracle needs a Java tool to make its wallet)."""

import contextlib
import socket
import ssl
import tempfile
import threading
from pathlib import Path

from tests.certs import TestCA


class TlsFront:
    def __init__(
        self, ca: TestCA, target: tuple[str, int], ask_client: bool = False
    ) -> None:
        self._target = target
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        with tempfile.TemporaryDirectory() as folder:
            cert, key = Path(folder, "cert.pem"), Path(folder, "key.pem")
            cert.write_text(ca.server.cert)
            key.write_text(ca.server.key)
            self._context.load_cert_chain(cert, key)
        if ask_client:
            self._context.verify_mode = ssl.CERT_REQUIRED
            self._context.load_verify_locations(cadata=ca.ca.cert)
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        self.handshakes = 0
        self.clients: list[str] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        self._server.close()

    def _accept(self) -> None:
        while True:
            try:
                raw, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(raw,), daemon=True).start()

    def _serve(self, raw: socket.socket) -> None:
        try:
            client = self._context.wrap_socket(raw, server_side=True)
        except (OSError, ssl.SSLError):
            raw.close()
            return
        self.handshakes += 1
        if peer := client.getpeercert():
            self.clients.append(dict(p[0] for p in peer["subject"])["commonName"])
        server = socket.create_connection(self._target)
        # One thread may read a TLS connection while another writes to it.
        back = threading.Thread(target=_copy, args=(server, client), daemon=True)
        back.start()
        _copy(client, server)
        back.join(5)
        for sock in (client, server):
            sock.close()


def _copy(source: socket.socket, target: socket.socket) -> None:
    with contextlib.suppress(OSError):
        while data := source.recv(65536):
            target.sendall(data)
    with contextlib.suppress(OSError):
        target.shutdown(socket.SHUT_WR)
