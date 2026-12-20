# The audit log (append-only).

from abc import ABC, abstractmethod

from app.models.model_audit import AuditLog
from app.repositories.base_repository import BaseRepository


class AuditRepositoryInf(ABC):
    @abstractmethod
    async def add(self, row: AuditLog) -> AuditLog: ...


class AuditRepository(BaseRepository[AuditLog], AuditRepositoryInf):
    model = AuditLog
