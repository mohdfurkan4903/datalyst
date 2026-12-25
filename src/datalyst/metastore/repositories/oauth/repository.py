from datalyst.metastore.repositories.oauth.clients import Clients
from datalyst.metastore.repositories.oauth.codes import Codes
from datalyst.metastore.repositories.oauth.connections import Connections
from datalyst.metastore.repositories.oauth.expiry import Expiry
from datalyst.metastore.repositories.oauth.tokens import Tokens


class OAuthRepository(Clients, Codes, Tokens, Connections, Expiry):
    """Apps, approvals, codes and tokens. Every secret is stored as a hash. Every
    part works on its own and has its own file."""
