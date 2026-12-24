from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class Role(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"


class User(BaseModel):
    id: int
    email: str
    name: str = ""
    role: Role = Role.ANALYST
    active: bool = True
    token_version: int = 0
    created_at: datetime | None = None
    last_login_at: datetime | None = None
