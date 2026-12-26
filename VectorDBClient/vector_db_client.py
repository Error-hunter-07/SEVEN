from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any


class VectorDBClient(ABC):

    @abstractmethod
    def add(self, id: str, text: str, metadata: dict[str, Any]) -> bool:
        pass

    @abstractmethod
    def search(self, query: str, k: int = 5, where: dict | None = None) -> list[dict]:
        pass

    @abstractmethod
    def get(self, id: str) -> dict | None:
        pass

    @abstractmethod
    def update(self, id: str, text: str | None = None, metadata: dict | None = None) -> bool:
        pass

    @abstractmethod
    def delete(self, id: str) -> bool:
        pass

    @abstractmethod
    def count(self) -> int:
        pass

    @abstractmethod
    def get_many(self, ids: list[str]) -> list[dict]:
        """Load existing records by ID."""

    @abstractmethod
    def get_by_metadata(self, where: dict, limit: int | None = None) -> list[dict]:
        """Return records matching a metadata predicate."""

    @abstractmethod
    def list_metadata(self) -> list[tuple[str, dict]]:
        """Read IDs and metadata without fetching document text."""

    @abstractmethod
    def update_metadata(self, id: str, metadata: dict) -> bool:
        """Patch metadata without regenerating the document embedding."""

    @abstractmethod
    def delete_many(self, ids: list[str]) -> bool:
        """Delete a batch of records."""

    @staticmethod
    def new_id() -> str:
        return f"m_{uuid.uuid4().hex[:12]}"

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


