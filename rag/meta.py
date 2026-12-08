# -*- coding: utf-8 -*-
"""元数据与日志存储：MongoDB（标准形态）/ 本地 JSON（离线自检形态）。

存三样东西：
- ``qa_logs``    问答日志（问题哈希、状态、证据 id、耗时、脱敏后的文本）
- ``kb_pending`` 待审核的新块（``KB_REQUIRE_REVIEW=true`` 时）
- ``meta``       同步状态、评测结果等键值
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from config import DATA_DIR, MONGO_DB, MONGO_URI, STORE_DIR, STORE_META_BACKEND

from log_utils import log_event

JSON_DIR = STORE_DIR


def _json_path(name: str) -> Path:
    JSON_DIR.mkdir(parents=True, exist_ok=True)
    return JSON_DIR / f"{name}.json"


class _JsonTable:
    def __init__(self, name: str) -> None:
        self.path = _json_path(name)
        self._data: list[dict] = []
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                self._data = []

    def insert_one(self, doc: dict) -> None:
        self._data.append(doc)
        self.flush()

    def insert_many(self, docs: list[dict]) -> None:
        self._data.extend(docs)
        self.flush()

    def find(self, **kw) -> list[dict]:
        out = []
        for d in self._data:
            if all(d.get(k) == v for k, v in kw.items()):
                out.append(d)
        return out

    def count(self) -> int:
        return len(self._data)

    def recent(self, n: int = 50) -> list[dict]:
        return list(reversed(self._data[-n:]))

    def delete(self, **kw) -> int:
        before = len(self._data)
        self._data = [d for d in self._data if not all(d.get(k) == v for k, v in kw.items())]
        self.flush()
        return before - len(self._data)

    def flush(self) -> None:
        # 日志类数据只保留最近 5000 条，避免文件无限膨胀
        if len(self._data) > 5000:
            self._data = self._data[-5000:]
        self.path.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")


def _map_point_ids(doc: dict, convert) -> dict:
    """Qdrant uses uint64 IDs, while BSON integers are signed."""
    out = dict(doc)
    if "chunk_id" in out:
        out["chunk_id"] = convert(out["chunk_id"])
    if "evidence_ids" in out:
        out["evidence_ids"] = [convert(value) for value in out["evidence_ids"]]
    return out


def _encode_point_id(value):
    return str(value) if isinstance(value, int) and value >= 1 << 63 else value


def _decode_point_id(value):
    return int(value) if isinstance(value, str) and value.isdecimal() else value


class _MongoTable:
    def __init__(self, db, name: str) -> None:
        self.col = db[name]

    def insert_one(self, doc: dict) -> None:
        self.col.insert_one(_map_point_ids(doc, _encode_point_id))

    def insert_many(self, docs: list[dict]) -> None:
        if docs:
            self.col.insert_many([_map_point_ids(d, _encode_point_id) for d in docs])

    def find(self, **kw) -> list[dict]:
        rows = self.col.find(_map_point_ids(kw, _encode_point_id), {"_id": 0})
        return [_map_point_ids(row, _decode_point_id) for row in rows]

    def count(self) -> int:
        return int(self.col.estimated_document_count())

    def recent(self, n: int = 50) -> list[dict]:
        cur = self.col.find({}, {"_id": 0}).sort("_ts", -1).limit(n)
        return [_map_point_ids(row, _decode_point_id) for row in cur]

    def delete(self, **kw) -> int:
        return int(self.col.delete_many(_map_point_ids(kw, _encode_point_id)).deleted_count)

    def flush(self) -> None:
        return None


class Meta:
    """门面：优先 MongoDB，连不上自动降级 JSON（离线自检也能跑通全链路）。"""

    def __init__(self) -> None:
        self.backend = "json"
        self.error = ""
        self._db = None
        if STORE_META_BACKEND == "mongo":
            try:
                from pymongo import MongoClient
                client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2500)
                client.admin.command("ping")
                self._db = client[MONGO_DB]
                self.backend = "mongo"
            except Exception as exc:
                self.error = str(exc)
                log_event("rag", "warn", f"MongoDB 不可用，降级 JSON 存储：{exc}")
        self.qa_logs = self._table("qa_logs")
        self.kb_pending = self._table("kb_pending")
        self.kb_indexed = self._table("kb_indexed")

    def _table(self, name: str):
        if self._db is not None:
            return _MongoTable(self._db, name)
        return _JsonTable(name)

    # -- qa_logs
    def log_qa(self, question_hash: str, status: str, evidence: list[dict],
               timings: dict, question_len: int, redacted_question: str = "") -> None:
        self.qa_logs.insert_one({
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "_ts": time.time(),
            "q_hash": question_hash, "q_len": question_len,
            "q_redacted": redacted_question[:200], "status": status,
            "evidence_ids": [e.get("chunk_id") for e in evidence],
            "sources": [e.get("source") for e in evidence][:6],
            "timings": {k: round(v, 2) for k, v in timings.items()},
        })

    # -- meta kv
    def meta_set(self, key: str, value) -> None:
        if self._db is not None:
            self._db.runtime_meta.update_one({"_id": key}, {"$set": {"value": value}}, upsert=True)
            return
        path = _json_path("meta")
        data = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        data[key] = value
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def meta_get(self, key: str, default=None):
        if self._db is not None:
            row = self._db.runtime_meta.find_one({"_id": key})
            if row is not None:
                return row["value"]
        path = _json_path("meta")
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8")).get(key, default)
        except Exception:
            return default

    def status(self) -> dict:
        try:
            count = self.qa_logs.count()
        except Exception as exc:
            return {"backend": self.backend, "ok": False, "qa_logs": 0,
                    "error": type(exc).__name__}
        return {"backend": self.backend, "ok": self.backend == STORE_META_BACKEND,
                "qa_logs": count, "error": bool(self.error)}


_META: Meta | None = None


def get_meta() -> Meta:
    global _META
    if _META is None:
        _META = Meta()
    return _META
