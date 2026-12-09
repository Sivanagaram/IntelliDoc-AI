"""TenantScopedRepository: every query on a tenant table goes through here and gets `org_id` applied."""
from __future__ import annotations

from typing import Any, Generic, Protocol, TypeVar, TypeVarTuple
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession


class TenantModel(Protocol):
    """Any ORM class with `id` and `org_id` columns."""
    id: Any
    org_id: Any


M = TypeVar("M", bound=TenantModel)
Ts = TypeVarTuple("Ts")


class TenantScopedRepository(Generic[M]):
    model: type[M]

    def __init__(self, session: AsyncSession, org_id: UUID) -> None:
        self.s = session
        self.org_id = org_id

    def select(self, *entities: Any) -> Select[Any]:
        stmt: Select[Any] = select(*entities) if entities else select(self.model)
        return stmt.where(self.model.org_id == self.org_id)

    def scoped(self, stmt: Select[*Ts], model: type[TenantModel] | None = None) -> Select[*Ts]:
        """Add `<model>.org_id = :org` to an arbitrary select (any row shape)."""
        m: type[TenantModel] = model or self.model
        return stmt.where(m.org_id == self.org_id)

    async def get(self, obj_id: UUID) -> M | None:
        res = await self.s.execute(self.select().where(self.model.id == obj_id))
        obj: M | None = res.scalar_one_or_none()
        return obj

    def add(self, obj: M) -> M:
        if getattr(obj, "org_id", None) is None:
            obj.org_id = self.org_id
        elif obj.org_id != self.org_id:
            raise ValueError("cross-tenant write rejected")
        self.s.add(obj)
        return obj
