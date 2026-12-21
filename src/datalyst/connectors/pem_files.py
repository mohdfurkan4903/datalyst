"""Certificates and keys as files, for drivers that only take file paths.

PostgreSQL's client library reads ``sslrootcert``, ``sslcert`` and ``sslkey``
from disk, and refuses a key file others can read. The PEM text stored with a
connection is written to a private folder (only this user can open it), and
the folder is removed when the data source closes or the process exits.
"""

import atexit
import os
import shutil
import tempfile
import threading
from pathlib import Path

_open: set[Path] = set()
_lock = threading.Lock()


class PemFiles:
    def __init__(self) -> None:
        self._dir: Path | None = None

    def write(self, name: str, pem: str) -> str:
        if self._dir is None:
            self._dir = Path(tempfile.mkdtemp(prefix="datalyst-tls-"))
            self._dir.chmod(0o700)
            with _lock:
                _open.add(self._dir)
        path = self._dir / name
        # Created readable by this user only, before any secret is written.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as file:
            file.write(pem)
        return str(path)

    def close(self) -> None:
        if self._dir is None:
            return
        shutil.rmtree(self._dir, ignore_errors=True)
        with _lock:
            _open.discard(self._dir)
        self._dir = None


@atexit.register
def _remove_leftovers() -> None:
    with _lock:
        for path in list(_open):
            shutil.rmtree(path, ignore_errors=True)
        _open.clear()
