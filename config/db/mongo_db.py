from __future__ import annotations

import copy
import os
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

from config.log.logger import logger

load_dotenv()

MONGODB_URI = (os.getenv("MONGODB_URI") or "").strip()
MONGODB_DB_NAME = (os.getenv("MONGODB_DB_NAME") or "redwhale").strip()


class DuplicateKeyError(Exception):
    """Raised when a unique index constraint is violated."""


def is_duplicate_key_error(exc: BaseException) -> bool:
    """Matches both InMemoryAsyncCollection DuplicateKeyError and pymongo.errors.DuplicateKeyError."""
    return isinstance(exc, DuplicateKeyError) or exc.__class__.__name__ == "DuplicateKeyError"


def _mongo_comparable_key(val: Any) -> Tuple[int, Any]:
    """Provides MongoDB-consistent ordering (null < numbers < strings < dates) instead of ASCII coercion."""
    if val is None:
        return (0, 0)
    if isinstance(val, bool):
        return (1, int(val))
    if isinstance(val, (int, float)):
        return (2, float(val))
    if isinstance(val, datetime):
        return (4, val.timestamp())
    if isinstance(val, date):
        return (4, val.toordinal())
    return (3, str(val))


class _InMemoryCursor:
    """Lightweight async Motor-compatible cursor used when MONGODB_URI is unset (tests/local dev)."""

    def __init__(self, docs: List[Dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, key: str | List[Tuple[str, int]], direction: int = 1) -> _InMemoryCursor:
        if isinstance(key, list):
            for k, d in reversed(key):
                self._docs.sort(key=lambda doc: _mongo_comparable_key(doc.get(k)), reverse=(d < 0))
            return self
        reverse = direction < 0
        self._docs.sort(key=lambda d: _mongo_comparable_key(d.get(key)), reverse=reverse)
        return self

    def limit(self, count: int) -> _InMemoryCursor:
        self._docs = self._docs[:count]
        return self

    async def to_list(self, length: Optional[int] = None) -> List[Dict[str, Any]]:
        if length is None:
            return list(self._docs)
        return list(self._docs[:length])


class InMemoryAsyncCollection:
    """Minimal Motor-compatible async collection fallback with unique index & atomic operator support."""

    def __init__(self) -> None:
        self._docs: List[Dict[str, Any]] = []
        self._next_id = 1
        self._unique_indexes: List[Tuple[List[str], bool]] = []

    @staticmethod
    def _matches(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
        for k, v in query.items():
            doc_val = doc.get(k)
            if isinstance(v, dict):
                if "$lt" in v and not (doc_val is not None and doc_val < v["$lt"]):
                    return False
                if "$lte" in v and not (doc_val is not None and doc_val <= v["$lte"]):
                    return False
                if "$gt" in v and not (doc_val is not None and doc_val > v["$gt"]):
                    return False
                if "$gte" in v and not (doc_val is not None and doc_val >= v["$gte"]):
                    return False
                if "$ne" in v and not (doc_val != v["$ne"]):
                    return False
                if "$nin" in v:
                    excluded = v["$nin"]
                    if isinstance(doc_val, list):
                        if any(item in excluded for item in doc_val):
                            return False
                    elif doc_val in excluded:
                        return False
                if "$in" in v:
                    allowed = v["$in"]
                    if isinstance(doc_val, list):
                        if not any(item in allowed for item in doc_val):
                            return False
                    elif doc_val not in allowed:
                        return False
            else:
                if doc_val != v:
                    return False
        return True

    @staticmethod
    def _project(doc: Dict[str, Any], projection: Optional[Dict[str, int]]) -> Dict[str, Any]:
        result = copy.deepcopy(doc)
        if projection:
            for key, flag in projection.items():
                if flag == 0:
                    result.pop(key, None)
        return result

    async def create_index(
        self,
        keys: List[Tuple[str, int]] | str,
        unique: bool = False,
        sparse: bool = False,
        **_: Any,
    ) -> str:
        if isinstance(keys, str):
            fields = [keys]
        else:
            fields = [k for k, _ in keys]
        if unique and (fields, sparse) not in self._unique_indexes:
            self._unique_indexes.append((fields, sparse))
        return "_".join(fields)

    def _enforce_unique(self, candidate: Dict[str, Any], ignore_id: Any = None) -> None:
        for fields, sparse in self._unique_indexes:
            vals = tuple(candidate.get(f) for f in fields)
            if sparse and any(v is None for v in vals):
                continue
            if all(v is None for v in vals):
                continue
            for existing in self._docs:
                if ignore_id is not None and existing.get("_id") == ignore_id:
                    continue
                if tuple(existing.get(f) for f in fields) == vals:
                    raise DuplicateKeyError(f"Duplicate key on {fields}: {vals}")

    async def count_documents(self, query: Dict[str, Any]) -> int:
        return sum(1 for doc in self._docs if self._matches(doc, query))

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
        self._enforce_unique(document)
        stored = copy.deepcopy(document)
        stored.setdefault("_id", f"{self._next_id:08d}")
        self._next_id += 1
        self._docs.append(stored)
        document["_id"] = stored["_id"]
        return SimpleNamespace(inserted_id=stored["_id"])

    async def update_one(
        self,
        query: Dict[str, Any],
        update: Dict[str, Any],
        upsert: bool = False,
    ) -> SimpleNamespace:
        for doc in self._docs:
            if self._matches(doc, query):
                candidate = copy.deepcopy(doc)
                if "$set" in update:
                    candidate.update(copy.deepcopy(update["$set"]))
                if "$inc" in update:
                    for key, delta in update["$inc"].items():
                        candidate[key] = candidate.get(key, 0) + delta
                if "$addToSet" in update:
                    for key, item in update["$addToSet"].items():
                        lst = list(candidate.get(key) or [])
                        if item not in lst:
                            lst.append(item)
                        candidate[key] = lst
                self._enforce_unique(candidate, ignore_id=doc.get("_id"))
                doc.clear()
                doc.update(candidate)
                return SimpleNamespace(matched_count=1, modified_count=1, upserted_id=None)

        if upsert:
            new_doc: Dict[str, Any] = {
                k: v for k, v in query.items() if not isinstance(v, dict)
            }
            if "$setOnInsert" in update:
                new_doc.update(copy.deepcopy(update["$setOnInsert"]))
            if "$set" in update:
                new_doc.update(copy.deepcopy(update["$set"]))
            if "$inc" in update:
                for key, delta in update["$inc"].items():
                    new_doc[key] = new_doc.get(key, 0) + delta
            if "$addToSet" in update:
                for key, item in update["$addToSet"].items():
                    lst = list(new_doc.get(key) or [])
                    if item not in lst:
                        lst.append(item)
                    new_doc[key] = lst
            res = await self.insert_one(new_doc)
            return SimpleNamespace(matched_count=0, modified_count=0, upserted_id=res.inserted_id)

        return SimpleNamespace(matched_count=0, modified_count=0, upserted_id=None)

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
        "Set MONGODB_URI on Render for persistent user data."
    )


async def ensure_production_indexes() -> None:
    """Creates production compound unique & query indexes idempotently on startup."""
    try:
        users_col = redwhale_db["users_collection"]
        submissions_col = redwhale_db["task_submission_collection"]
        reflections_col = redwhale_db["global_wave_reflections"]
        media_col = redwhale_db["media_uploads_collection"]
        deleted_col = redwhale_db["deleted_accounts_collection"]

        await users_col.create_index([("uid", 1)], unique=True)
        await users_col.create_index([("auth_email", 1)], unique=True, sparse=True)

        await submissions_col.create_index([("uid", 1), ("local_date", 1)], unique=True)
        await submissions_col.create_index([("idempotency_key", 1)], unique=True, sparse=True)
        await submissions_col.create_index([("uid", 1), ("created_at", -1)])
        await submissions_col.create_index([("uid", 1), ("local_date", -1)])

        await reflections_col.create_index([("reflection_id", 1)], unique=True)
        await reflections_col.create_index(
            [("local_date", 1), ("moderation_status", 1), ("ripples_count", -1)]
        )
        await media_col.create_index([("media_key", 1)], unique=True)
        await media_col.create_index([("uid", 1)])
        await deleted_col.create_index([("uid", 1)], unique=True)
    except Exception as exc:
        logger.warning(f"Index initialization warning: {exc}")
