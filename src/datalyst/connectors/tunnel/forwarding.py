import contextlib
import select
import socket

import paramiko

BUFFER_BYTES = 64 * 1024
LONGEST_WAIT_SECONDS = 60


def forward(local: socket.socket, channel: paramiko.Channel) -> None:
    """Carries what either side sends to the other, until one of them closes. Then
    closes both."""
    try:
        while True:
            readable, _, _ = select.select(
                [local, channel], [], [], LONGEST_WAIT_SECONDS
            )
            if local in readable and not _pass_on(local, channel):
                break
            if channel in readable and not _pass_on(channel, local):
                break
            if channel.closed:
                break
    except (OSError, EOFError, ValueError, paramiko.SSHException):
        # Either side went away (ValueError: select on a just-closed socket);
        # the driver sees a closed connection and reports it.
        pass
    finally:
        with contextlib.suppress(Exception):
            channel.close()  # may fail once the SSH session is gone
        local.close()


def _pass_on(
    sender: socket.socket | paramiko.Channel, receiver: socket.socket | paramiko.Channel
) -> bool:
    """False if the sender has closed."""
    received = sender.recv(BUFFER_BYTES)
    if not received:
        return False
    receiver.sendall(received)
    return True
