"""Connecting to a server that doesn't answer, or isn't the kind expected."""

import threading
from collections.abc import Callable


def no_answer(product: str, host: str, port: int | str | None) -> str:
    return (
        f"No answer from {product} at {host}:{port}. Check the host and the "
        f"port, and that nothing between here and there blocks the connection."
    )


def within[T](
    seconds: float, connect: Callable[[], T], close: Callable[[T], None]
) -> T:
    """Run ``connect``, giving up after ``seconds`` with a TimeoutError: for a
    driver that can wait for ever once a server has accepted the connection.
    One that completes after that is closed."""
    lock = threading.Lock()
    done = threading.Event()
    found: list[T] = []
    failed: list[BaseException] = []
    given_up = False

    def run() -> None:
        try:
            made = connect()
        except BaseException as e:  # noqa: BLE001 - raised by the caller below
            failed.append(e)
        else:
            with lock:
                late = given_up
                if not late:
                    found.append(made)
            if late:
                close(made)
        done.set()

    threading.Thread(target=run, name="connect", daemon=True).start()
    done.wait(seconds)
    with lock:
        if found:
            return found[0]
        if failed:
            raise failed[0]
        given_up = True
    raise TimeoutError("The server did not answer.")
