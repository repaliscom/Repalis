from datetime import datetime
from typing import Any

from pydantic import UUID4, EmailStr, Field

from repalis.kit.schemas import Schema


class PasskeyRead(Schema):
    id: UUID4
    device_name: str
    device_type: str
    backed_up: bool
    transports: list[str]
    created_at: datetime
    last_used_at: datetime | None = None


class PasskeyList(Schema):
    items: list[PasskeyRead]


class PasskeyRename(Schema):
    device_name: str = Field(min_length=1, max_length=120)


class PasskeyOptionsResponse(Schema):
    challenge_token: str
    options: dict[str, Any]


class PasskeyRegisterVerify(Schema):
    challenge_token: str
    credential: dict[str, Any]
    device_name: str | None = Field(default=None, max_length=120)


class PasskeyLoginOptionsRequest(Schema):
    email: EmailStr | None = None


class PasskeyLoginVerify(Schema):
    challenge_token: str
    credential: dict[str, Any]
