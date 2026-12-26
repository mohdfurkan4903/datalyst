import httpx

from ui.client.account import Account
from ui.client.activity import Activity
from ui.client.ai_tools import AiTools
from ui.client.catalog import Catalog
from ui.client.chats import Chats
from ui.client.files import Files
from ui.client.groups import Groups
from ui.client.memories import Memories
from ui.client.pdfs import Pdfs
from ui.client.questions import Questions
from ui.client.s3 import S3
from ui.client.server import Server
from ui.client.settings import Settings
from ui.client.sheets import Sheets
from ui.client.sources import Sources
from ui.client.users import Users


class DatalystClient:
    """Datalyst's API, by subject: ``client.chats.rename(...)``."""

    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
        address: str | None = None,
    ) -> None:
        server = Server(base_url, transport, token, address)
        self.account = Account(server)
        self.activity = Activity(server)
        self.ai_tools = AiTools(server)
        self.catalog = Catalog(server)
        self.chats = Chats(server)
        self.files = Files(server)
        self.groups = Groups(server)
        self.memories = Memories(server)
        self.pdfs = Pdfs(server)
        self.questions = Questions(server)
        self.s3 = S3(server)
        self.settings = Settings(server)
        self.sheets = Sheets(server)
        self.sources = Sources(server)
        self.users = Users(server)
