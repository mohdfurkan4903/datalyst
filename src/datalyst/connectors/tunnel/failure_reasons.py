import paramiko

# By the code the SSH server gives.
CHANNEL_REFUSALS = {
    1: "the server does not allow forwarding (AllowTcpForwarding)",
    2: "connection failed",
    3: "unknown channel type",
    4: "resource shortage",
}


def failure_reason(error: BaseException) -> str:
    if isinstance(error, paramiko.ChannelException):
        return CHANNEL_REFUSALS.get(error.code, str(error))
    if isinstance(error, TimeoutError):
        return "timed out"
    if isinstance(error, EOFError):
        return "the server closed the connection"
    return " ".join(str(error).split()) or type(error).__name__
