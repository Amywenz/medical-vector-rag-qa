# -*- coding: utf-8 -*-
"""向量库：Qdrant（标准形态）与本地矩阵（离线自检形态），接口一致。

设计要点：
- 集合固定 ``size=EMBED_DIM`` / ``COSINE``，换模型必须全量重建（``drop`` + 重索引）。
- 混合检索 = 向量 ANN + ``entities[]`` 精确过滤；过滤后为空**自动降级**为纯向量，
  避免实体识别错导致整条链路拒答（VB4）。
- ``chunk_id`` 是内容哈希（uint64），重复入库天然幂等（VB2 / VB12）。
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from config import (COLLECTION, EMBED_DIM, QDRANT_API_KEY, QDRANT_PREFER_GRPC, QDRANT_URL,
                    STORE_BACKEND, STORE_DIR)

from log_utils import log_event


@dataclass
class Hit:
    id: int
    score: float
    payload: dict = field(default_factory=dict)


# ---------------------------------------------------------------- Qdrant
class QdrantStore:
    backend = "qdrant"

    def __init__(self) -> None:
        from qdrant_client import QdrantClient
        self.client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY or None,
                                    prefer_grpc=QDRANT_PREFER_GRPC, timeout=30)
        self.collection = COLLECTION

    def init_collection(self, recreate: bool = False) -> dict:
        from qdrant_client import models
        exists = self.client.collection_exists(self.collection)
        if recreate and exists:
            self.client.delete_collection(self.collection)
            exists = False
        if not exists:
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(size=EMBED_DIM,
                                                   distance=models.Distance.COSINE),
            )
            log_event("rag", "info", f"创建 collection {self.collection} dim={EMBED_DIM} cosine")
        schema = self.client.get_collection(self.collection).payload_schema or {}
        for field_name in ("entities", "source", "doc_id", "kind", "dept"):
            if field_name not in schema:
                self.client.create_payload_index(self.collection, field_name,
                                                 field_schema=models.PayloadSchemaType.KEYWORD,
                                                 wait=True)
        return self.info()

    def info(self) -> dict:
        try:
            c = self.client.get_collection(self.collection)
            vectors = c.config.params.vectors
            size = getattr(vectors, "size", EMBED_DIM)
            dist = str(getattr(vectors, "distance", "Cosine")).split(".")[-1]
            return {"backend": "qdrant", "name": self.collection, "dim": size,
                    "distance": dist, "count": c.points_count or 0,
                    "status": str(c.status).split(".")[-1]}
        except Exception as exc:
            return {"backend": "qdrant", "name": self.collection, "dim": EMBED_DIM,
                    "distance": "Cosine", "count": 0, "error": str(exc)}

    def exists_many(self, ids: Iterable[int]) -> set[int]:
        ids = list(ids)
        if not ids:
            return set()
        found: set[int] = set()
        step = 256
        for i in range(0, len(ids), step):
            recs = self.client.retrieve(self.collection, ids=ids[i:i + step],
                                        with_payload=False, with_vectors=False)
            found.update(int(r.id) for r in recs)
        return found

    def exists(self, chunk_id: int) -> bool:
        return bool(self.exists_many([chunk_id]))

    def upsert_chunks(self, chunks: list[dict], wait: bool = True) -> int:
        from qdrant_client import models
        if not chunks:
            return 0
        points = [models.PointStruct(
            id=int(c["chunk_id"]), vector=c["dense"],
            payload={"text": c["text"], "source": c["source"], "doc_id": c["doc_id"],
                     **({"source_url": c["source_url"]} if "source_url" in c else {}),
                     "section": c["section"], "published": c.get("published", ""),
                     "evidence_level": c.get("evidence_level", "指南"),
                     "entities": c.get("entities", []), "dept": c.get("dept", ""),
                     "kind": c.get("kind", "doc")},
        ) for c in chunks]
        for i in range(0, len(points), 256):
            self.client.upsert(collection_name=self.collection,
                               points=points[i:i + 256], wait=wait)
        return len(points)

    def hybrid_search(self, dense: list[float], entities: list[str] | None = None,
                      top_k: int = 10, query_text: str = "") -> tuple[list[Hit], str]:
        from qdrant_client import models
        flt = None
        ents = [e for e in (entities or []) if e]
        if ents:
            flt = models.Filter(should=[
                models.FieldCondition(key="entities", match=models.MatchAny(any=ents))])
        hits = self.client.query_points(collection_name=self.collection, query=dense,
                                        query_filter=flt, limit=top_k,
                                        with_payload=True).points
        mode = "hybrid" if flt is not None else "vector"
        if not hits and flt is not None:                    # 降级：实体过滤为空 → 纯向量
            hits = self.client.query_points(collection_name=self.collection, query=dense,
                                            limit=top_k, with_payload=True).points
            mode = "vector_fallback"
        return [Hit(int(h.id), float(h.score), dict(h.payload or {})) for h in hits], mode

    def prune_source(self, source: str, doc_id: str, keep_ids: set[int],
                     legacy_inbox: bool = False) -> int:
        from qdrant_client import models
        flt = models.Filter(must=[
            models.FieldCondition(key="source", match=models.MatchValue(value=source)),
            models.FieldCondition(key="kind" if legacy_inbox else "doc_id",
                                  match=models.MatchValue(value="inbox" if legacy_inbox else doc_id))])
        offset, stale = None, []
        while True:
            points, offset = self.client.scroll(self.collection, scroll_filter=flt, offset=offset,
                                               limit=256, with_payload=False, with_vectors=False)
            stale.extend(p.id for p in points if int(p.id) not in keep_ids)
            if offset is None:
                break
        if stale:
            self.client.delete(self.collection, points_selector=models.PointIdsList(points=stale), wait=True)
        return len(stale)

    def count(self) -> int:
        return int(self.info().get("count", 0))

    def counts_by(self, field: str) -> dict[str, int]:
        response = self.client.facet(self.collection, key=field, limit=200, exact=True)
        return {str(hit.value): hit.count for hit in response.hits}

    def all_payloads(self, limit: int = 10000) -> list[dict]:
        out, offset = [], None
        while len(out) < limit:
            recs, offset = self.client.scroll(self.collection, limit=min(512, limit - len(out)),
                                              offset=offset, with_payload=True,
                                              with_vectors=False)
            out.extend(dict(r.payload or {}) for r in recs)
            if offset is None:
                break
        return out

    def sample(self, n: int = 3) -> list[dict]:
        return self.all_payloads(limit=n)

    def drop(self) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 本地矩阵
class LocalStore:
    """numpy 矩阵 + JSON 元数据，落盘在 data/store_b/。

    只用于没有 Docker 的机器自检：语义能力来自 embed 后端，检索逻辑与 Qdrant 对齐
    （余弦相似度 + entities 过滤 + 空结果降级）。
    """

    backend = "local"

    def __init__(self) -> None:
        self.collection = COLLECTION
        self.dir = STORE_DIR
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.dir / f"{COLLECTION}.meta.json"
        self.vec_path = self.dir / f"{COLLECTION}.vectors.npz"
        self._payloads: dict[int, dict] = {}
        self._vectors: dict[int, list[float]] = {}
        self._dirty = False
        self._load()

    # -- 持久化
    def _load(self) -> None:
        if self.meta_path.exists():
            try:
                data = json.loads(self.meta_path.read_text(encoding="utf-8"))
                for row in data.get("points", []):
                    self._payloads[int(row["id"])] = row["payload"]
            except Exception as exc:
                log_event("rag", "warn", f"本地库元数据损坏，已忽略：{exc}")
        if self.vec_path.exists():
            try:
                import numpy as np
                arr = np.load(self.vec_path)
                self._ids = [int(x) for x in arr["ids"]]
                self._mat = arr["vectors"].astype("float32")
                return
            except Exception as exc:
                log_event("rag", "warn", f"本地库向量损坏，已忽略：{exc}")
        self._ids: list[int] = []
        import numpy as np
        self._mat = np.zeros((0, EMBED_DIM), dtype="float32")

    def flush(self) -> None:
        if not self._dirty:
            return
        import numpy as np
        meta = {"collection": self.collection, "dim": EMBED_DIM, "distance": "Cosine",
                "points": [{"id": i, "payload": self._payloads.get(i, {})} for i in self._ids]}
        self.meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        np.savez_compressed(self.vec_path, ids=np.array(self._ids, dtype="uint64"),
                            vectors=self._mat)
        self._dirty = False

    # -- 接口
    def init_collection(self, recreate: bool = False) -> dict:
        if recreate:
            self._ids, self._payloads = [], {}
            import numpy as np
            self._mat = np.zeros((0, EMBED_DIM), dtype="float32")
            self._dirty = True
            self.flush()
        return self.info()

    def info(self) -> dict:
        return {"backend": "local", "name": self.collection, "dim": EMBED_DIM,
                "distance": "Cosine", "count": len(self._ids), "status": "green"}

    def exists_many(self, ids: Iterable[int]) -> set[int]:
        ids = {int(i) for i in ids}
        return ids & set(self._ids)

    def exists(self, chunk_id: int) -> bool:
        return int(chunk_id) in set(self._ids)

    def upsert_chunks(self, chunks: list[dict], wait: bool = True) -> int:
        import numpy as np
        if not chunks:
            return 0
        pos = {cid: i for i, cid in enumerate(self._ids)}
        new_vecs, new_ids = [], []
        for c in chunks:
            cid = int(c["chunk_id"])
            vec = np.asarray(c["dense"], dtype="float32")
            self._payloads[cid] = {k: c[k] for k in
                                   ("text", "source", "source_url", "doc_id", "section", "entities") if k in c}
            self._payloads[cid].update({k: c.get(k, "") for k in ("published", "evidence_level", "dept")})
            self._payloads[cid]["kind"] = c.get("kind", "doc")
            if cid in pos:
                self._mat[pos[cid]] = vec
            else:
                new_ids.append(cid)
                new_vecs.append(vec)
        if new_ids:
            self._ids.extend(new_ids)
            add = np.vstack(new_vecs)
            self._mat = add if self._mat.size == 0 else np.vstack([self._mat, add])
        self._dirty = True
        return len(chunks)

    def hybrid_search(self, dense: list[float], entities: list[str] | None = None,
                      top_k: int = 10, query_text: str = "") -> tuple[list[Hit], str]:
        import numpy as np
        if not self._ids:
            return [], "empty"
        q = np.asarray(dense, dtype="float32")
        n = np.linalg.norm(q) or 1.0
        sims = (self._mat @ (q / n))
        ents = {e for e in (entities or []) if e}
        mode = "vector"
        idx = list(range(len(self._ids)))
        if ents:
            idx = [i for i in idx if ents & set(self._payloads.get(self._ids[i], {}).get("entities", []))]
            mode = "hybrid"
            if not idx:
                idx = list(range(len(self._ids)))
                mode = "vector_fallback"
        if not idx:
            return [], mode
        order = sorted(idx, key=lambda i: float(sims[i]), reverse=True)[:max(top_k * 4, 32)]
        # 句级重排：本地词法向量对长段落会被稀释，取「最相关句」的相似度作为最终分。
        # 用稀疏 token 相交算余弦（不生成 1024 维向量），否则一次检索要多花上百毫秒。
        # 这是 offline 后端的补救；Qdrant 路径用真实 0.6B 语义向量，不需要这一步。
        from rag.embed import sparse_cos, sparse_tokens
        q_sparse = sparse_tokens(query_text) if query_text else None
        rescored = []
        for i in order:
            text = self._payloads.get(self._ids[i], {}).get("text", "")
            best = float(sims[i])
            if q_sparse:
                for sent in re.split(r"[。；\n]", text):
                    sent = sent.strip()
                    if len(sent) < 8:
                        continue
                    dot = sparse_cos(q_sparse, sparse_tokens(sent))
                    if dot > best:
                        best = dot
            rescored.append((best, i))
        rescored.sort(reverse=True)
        top = rescored[:top_k]
        return [Hit(self._ids[i], float(score), self._payloads.get(self._ids[i], {}))
                for score, i in top], mode

    def count(self) -> int:
        return len(self._ids)

    def counts_by(self, field: str) -> dict[str, int]:
        return dict(Counter(p[field] for p in self._payloads.values() if field in p))

    def prune_source(self, source: str, doc_id: str, keep_ids: set[int],
                     legacy_inbox: bool = False) -> int:
        stale = {cid for cid, payload in self._payloads.items()
                 if payload.get("source") == source and payload.get("doc_id") == doc_id
                 and cid not in keep_ids}
        if legacy_inbox:
            stale = {cid for cid, payload in self._payloads.items()
                     if payload.get("source") == source and payload.get("kind") == "inbox"
                     and cid not in keep_ids}
        if stale:
            keep = [i for i, cid in enumerate(self._ids) if cid not in stale]
            self._mat = self._mat[keep]
            self._ids = [self._ids[i] for i in keep]
            for cid in stale:
                self._payloads.pop(cid)
            self._dirty = True
        return len(stale)

    def all_payloads(self, limit: int = 10000) -> list[dict]:
        return [self._payloads.get(i, {}) for i in self._ids[:limit]]

    def sample(self, n: int = 3) -> list[dict]:
        return self.all_payloads(limit=n)

    def drop(self) -> None:
        self._ids, self._payloads = [], {}
        import numpy as np
        self._mat = np.zeros((0, EMBED_DIM), dtype="float32")
        self._dirty = True
        self.flush()

    def close(self) -> None:
        self.flush()


# ---------------------------------------------------------------- 工厂
_STORE = None


def _build():
    global _STORE
    if STORE_BACKEND == "qdrant":
        try:
            s = QdrantStore()
            s.info()
            return s
        except Exception as exc:
            log_event("rag", "warn", f"Qdrant 不可用，降级本地矩阵库：{exc}")
    return LocalStore()


def get_store():
    global _STORE
    if _STORE is None:
        _STORE = _build()
        try:
            _STORE.init_collection()
        except Exception as exc:
            log_event("rag", "warn", f"初始化 collection 失败：{exc}")
    return _STORE


def reset_store() -> None:
    global _STORE
    _STORE = None
