import copy
import os
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from config.log.logger import logger

load_dotenv()

MONGODB_URI = (os.getenv("MONGODB_URI") or "").strip()
MONGODB_DB_NAME = (os.getenv("MONGODB_DB_NAME") or "redwhale").strip()


class _InMemoryCursor:
    """Lightweight async Motor-compatible cursor used when MONGODB_URI is unset (tests/local dev)."""

    def __init__(self, docs: List[Dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, key: str, direction: int = 1) -> "_InMemoryCursor":
        reverse = direction < 0
        self._docs.sort(key=lambda d: d.get(key) or "", reverse=reverse)
        return self

    def limit(self, count: int) -> "_InMemoryCursor":
        self._docs = self._docs[:count]
        return self

    async def to_list(self, length: Optional[int] = None) -> List[Dict[str, Any]]:
        if length is None:
            return list(self._docs)
        return list(self._docs[:length])


class InMemoryAsyncCollection:
    """Minimal Motor-compatible async collection fallback for tests and local smoke checks."""

    def __init__(self) -> None:
        self._docs: List[Dict[str, Any]] = []
        self._next_id = 1

    @staticmethod
    def _matches(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
        return all(doc.get(k) == v for k, v in query.items())

    @staticmethod
    def _project(doc: Dict[str, Any], projection: Optional[Dict[str, int]]) -> Dict[str, Any]:
        result = copy.deepcopy(doc)
        if projection:
            for key, flag in projection.items():
                if flag == 0:
                    result.pop(key, None)
        return result

    async def find_one(
        self,
        query: Dict[str, Any],
        projection: Optional[Dict[str, int]] = None,
    ) -> Optional[Dict[str, Any]]:
        for doc in self._docs:
            if self._matches(doc, query):
                return self._project(doc, projection)
        return None

    def find(
        self,
        query: Optional[Dict[str, Any]] = None,
        projection: Optional[Dict[str, int]] = None,
    ) -> _InMemoryCursor:
        q = query or {}
        matched = [
            self._project(doc, projection)
            for doc in self._docs
            if self._matches(doc, q)
        ]
        return _InMemoryCursor(matched)

    async def insert_one(self, document: Dict[str, Any]) -> SimpleNamespace:
        stored = copy.deepcopy(document)
        stored.setdefault("_id", str(self._next_id))
        self._next_id += 1
        self._docs.append(stored)
        document["_id"] = stored["_id"]
        return SimpleNamespace(inserted_id=stored["_id"])

    async def update_one(
        self,
        query: Dict[str, Any],
        update: Dict[str, Any],
    ) -> SimpleNamespace:
        for doc in self._docs:
            if self._matches(doc, query):
                if "$set" in update:
                    doc.update(copy.deepcopy(update["$set"]))
                if "$inc" in update:
                    for key, delta in update["$inc"].items():
                        doc[key] = doc.get(key, 0) + delta
                return SimpleNamespace(matched_count=1, modified_count=1)
        return SimpleNamespace(matched_count=0, modified_count=0)

    async def delete_one(self, query: Dict[str, Any]) -> SimpleNamespace:
        for idx, doc in enumerate(self._docs):
            if self._matches(doc, query):
                self._docs.pop(idx)
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    async def delete_many(self, query: Dict[str, Any]) -> SimpleNamespace:
        before = len(self._docs)
        self._docs = [d for d in self._docs if not self._matches(d, query)]
        return SimpleNamespace(deleted_count=before - len(self._docs))


class _InMemoryDatabase:
    def __init__(self) -> None:
        self._collections: Dict[str, InMemoryAsyncCollection] = {}

    def __getitem__(self, name: str) -> InMemoryAsyncCollection:
        if name not in self._collections:
            self._collections[name] = InMemoryAsyncCollection()
        return self._collections[name]


USING_MONGODB = bool(MONGODB_URI and MONGODB_URI.lower() != "memory")

if USING_MONGODB:
    from motor.motor_asyncio import AsyncIOMotorClient

    async_mongo_client = AsyncIOMotorClient(MONGODB_URI)
    redwhale_db = async_mongo_client[MONGODB_DB_NAME]
else:
    async_mongo_client = None
    redwhale_db = _InMemoryDatabase()
    logger.warning(
        "MONGODB_URI is not set — running with ephemeral in-memory storage. "
        "Set MONGODB_URI (e.g. MongoDB Atlas) on Render for persistent user data."
    )
