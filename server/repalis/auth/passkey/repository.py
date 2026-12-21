from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import joinedload

from repalis.kit.repository import (
    RepositoryBase,
    RepositorySoftDeletionIDMixin,
    RepositorySoftDeletionMixin,
)
from repalis.models import Passkey


class PasskeyRepository(
    RepositorySoftDeletionIDMixin[Passkey, UUID],
    RepositorySoftDeletionMixin[Passkey],
    RepositoryBase[Passkey],
):
    model = Passkey

    async def list_by_user(self, user_id: UUID) -> Sequence[Passkey]:
        statement = (
            self.get_base_statement()
            .where(Passkey.user_id == user_id)
            .order_by(Passkey.created_at.desc())
        )
        return await self.get_all(statement)

    async def get_by_id_and_user(
        self, passkey_id: UUID, user_id: UUID
    ) -> Passkey | None:
        statement = self.get_base_statement().where(
            Passkey.id == passkey_id,
            Passkey.user_id == user_id,
        )
        return await self.get_one_or_none(statement)

    async def get_by_credential_id(self, credential_id: bytes) -> Passkey | None:
        statement = (
            self.get_base_statement()
            .where(Passkey.credential_id == credential_id)
            .options(joinedload(Passkey.user))
        )
        return await self.get_one_or_none(statement)

    async def get_first_by_user(self, user_id: UUID) -> Passkey | None:
        statement = self.get_base_statement().where(Passkey.user_id == user_id).limit(1)
        return await self.get_one_or_none(statement)
