import paramiko

REASON_ATTEMPTS = 3
REASON_LOST = "Unable to open channel."  # Paramiko's words for no reason at all

Address = tuple[str, int]


class DatabaseChannels:
    """Opens channels to one database.

    Paramiko keeps one error for all channels: when several are refused at
    once, only one learns the reason. The others ask again, and in the end take
    the reason the server last gave for this same database."""

    def __init__(self, database: Address, *, timeout_seconds: float) -> None:
        self._database = database
        self._timeout = timeout_seconds
        self._last_refusal: paramiko.ChannelException | None = None

    def open(self, transport: paramiko.Transport, origin: Address) -> paramiko.Channel:
        for _attempt in range(REASON_ATTEMPTS):
            try:
                channel = transport.open_channel(
                    "direct-tcpip", self._database, origin, timeout=self._timeout
                )
            except paramiko.ChannelException as e:
                self._last_refusal = e
                raise
            except paramiko.SSHException as e:
                if str(e) != REASON_LOST or not transport.is_active():
                    raise
                refusal_without_reason = e
            else:
                self._last_refusal = None
                return channel
        raise self._last_refusal or refusal_without_reason
