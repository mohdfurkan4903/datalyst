"""SSH tunnels: reach a database that only a bastion (jump) host can see.

The tunnel listens on a free local port (127.0.0.1 only) and carries every
connection made to it through the SSH server to the database. The driver
connects to that local port; TLS, when on, still checks the database's real
host name, end to end.

The SSH server is checked against its saved host key, as ``ssh`` does with
``known_hosts``. When no key is saved yet, a connection test learns it (trust
on first use) and it is saved with the source; after that a different key is
refused, since it could mean someone is intercepting the connection.
"""

from datalyst.connectors.tunnel.host_keys import host_key_text
from datalyst.connectors.tunnel.private_keys import load_private_key
from datalyst.connectors.tunnel.tunnel import Tunnel

__all__ = ["Tunnel", "host_key_text", "load_private_key"]
