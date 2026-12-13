"""Database handle.
DB_MODE=file    (default) saves to backend/data/*.json  -> survives restarts, no install needed
DB_MODE=mongo   uses MONGO_URL (real MongoDB)
DB_MODE=memory  in-memory only (lost on restart)
"""
import asyncio
import copy
import json
import logging
import os
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")
logger = logging.getLogger(__name__)

MODE = os.environ.get("DB_MODE") or ("memory" if os.environ.get("USE_MEMORY_DB") == "1" else "file")
DATA_DIR = Path(os.environ.get("DATA_DIR") or Path(__file__).parent.parent / "data")


def _plain(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat(timespec="microseconds") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items() if k != "_id"}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _match(doc: dict, query: dict) -> bool:
    for key, want in query.items():
        have = doc.get(key)
        if isinstance(want, dict) and "$in" in want:
            if have not in want["$in"]:
                return False
        elif have != want:
            return False
    return True


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, key, direction=1):
        self.docs = sorted(self.docs, key=lambda d: str(d.get(key, "")), reverse=direction == -1)
        return self

    async def to_list(self, length=None):
        return copy.deepcopy(self.docs if length is None else self.docs[:length])


class _FileCollection:
    def __init__(self, name: str):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.path = DATA_DIR / f"{name}.json"
        self.lock = asyncio.Lock()
        self.docs: list[dict] = json.loads(self.path.read_text("utf-8")) if self.path.exists() else []

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.docs, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)

    async def insert_one(self, doc):
        async with self.lock:
            clean = _plain(doc)
            if any(d.get("id") == clean.get("id") for d in self.docs):
                raise ValueError(f"Duplicate id {clean.get('id')}")
            self.docs.append(clean)
            self._save()

    async def find_one(self, query):
        for d in self.docs:
            if _match(d, query):
                return copy.deepcopy(d)
        return None

    def find(self, query=None):
        return _Cursor([d for d in self.docs if _match(d, query or {})])

    async def replace_one(self, query, new):
        async with self.lock:
            for i, d in enumerate(self.docs):
                if _match(d, query):
                    self.docs[i] = _plain(new)
                    self._save()
                    return

    async def create_indexes(self, _models):
        return None


class _FileDB:
    def __init__(self):
        self._cols: dict[str, _FileCollection] = {}

    def __getitem__(self, name):
        if name not in self._cols:
            self._cols[name] = _FileCollection(name)
        return self._cols[name]

    __getattr__ = __getitem__


client = None
if MODE == "mongo":
    from motor.motor_asyncio import AsyncIOMotorClient
    client = AsyncIOMotorClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=4000)
    db = client[os.environ.get("DB_NAME", "briefready")]
elif MODE == "memory":
    from mongomock_motor import AsyncMongoMockClient
    client = AsyncMongoMockClient()
    db = client[os.environ.get("DB_NAME", "briefready")]
    logger.warning("IN-MEMORY database: data is lost when the server stops.")
else:
    db = _FileDB()
    print(f"[scopeGuard] database: files in {DATA_DIR}", flush=True)

try:
    from pymongo import ASCENDING, DESCENDING, IndexModel
    INDEXES = {
        "brief_analyses": [IndexModel([("id", ASCENDING)], name="id_unique", unique=True), IndexModel([("created_at", DESCENDING)], name="created_desc")],
        "brief_snapshots": [IndexModel([("id", ASCENDING)], name="id_unique", unique=True), IndexModel([("analysis_id", ASCENDING), ("created_at", DESCENDING)], name="analysis_created")],
        "brief_signoffs": [IndexModel([("id", ASCENDING)], name="id_unique", unique=True), IndexModel([("analysis_id", ASCENDING), ("created_at", DESCENDING)], name="analysis_created")],
    }
except Exception:  # pragma: no cover
    INDEXES = {}


async def ensure_indexes() -> None:
    if MODE == "file":
        return
    for collection, models in INDEXES.items():
        for model in models:
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:
                logger.error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)
