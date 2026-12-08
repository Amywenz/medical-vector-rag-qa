# -*- coding: utf-8 -*-
"""知识库自动添加：watchdog 目录监听 + 定时扫描 + 手动接口，三条触发共用一条流水线。

    扫描 → 内容哈希去重 → 解析 → 切块（512/64，剂量与禁忌不切断）
     → 实体标注（词典最长匹配，写 entities[]）
     → 本地 0.6B 批量编码 → Qdrant upsert → 状态与日志

幂等：``chunk_id`` 由内容哈希生成，重复同步新增恒为 0（VB12）。
审核：``KB_REQUIRE_REVIEW=true`` 时先落 ``kb_pending``，人工确认后才入向量库。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import Counter
from pathlib import Path

from config import (INBOX_DIR, KB_REQUIRE_REVIEW, KB_WATCHDOG, CHUNK_OVERLAP,
                    CHUNK_SIZE)
from rag import embed, store as store_mod
from rag.chunk import chunk_id_of, refresh_entities, split_and_tag, tag_entities
from rag.meta import get_meta

from log_utils import log_event

_LOCK = threading.Lock()
_LAST: dict = {"scanned": 0, "added": 0, "skipped": 0, "embed_ms": 0.0,
               "total_chunks": 0, "review_pending": 0, "failed": 0,
               "at": "", "inbox": str(INBOX_DIR)}


def iter_files(inbox: Path | str = INBOX_DIR) -> list[Path]:
    inbox = Path(inbox)
    if not inbox.exists():
        return []
    out = []
    for p in sorted(inbox.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".md", ".txt", ".markdown", ".html"):
            out.append(p)
    return out


def content_doc_id(source: str) -> str:
    """文件身份由相对路径确定，块身份由内容确定。"""
    return "inbox-" + hashlib.sha256(source.encode("utf-8")).hexdigest()[:24]


def _apply(fresh: list[dict]) -> int:
    if not fresh:
        return 0
    st = store_mod.get_store()
    vectors = embed.encode_docs([c["text"] for c in fresh])
    for c, v in zip(fresh, vectors, strict=True):
        c["dense"] = v
    return st.upsert_chunks(fresh)


def sync_once(inbox: Path | str = INBOX_DIR, force: bool = False) -> dict:
    """同步 inbox。``force=True`` 时忽略审核开关，直接入库。"""
    with _LOCK:
        inbox = Path(inbox)
        t0 = time.perf_counter()
        st = store_mod.get_store()
        meta = get_meta()
        stats = {"scanned": 0, "chunks": 0, "added": 0, "skipped": 0, "failed": 0,
                 "embed_ms": 0.0, "review_pending": 0, "total_chunks": st.count(),
                 "inbox": str(inbox), "at": time.strftime("%Y-%m-%d %H:%M:%S")}
        revisions = meta.meta_get("kb_pending_revisions") or {}
        committed = meta.meta_get("kb_inbox_revisions") or {}
        files = iter_files(inbox)
        name_counts = Counter(path.name for path in files)
        refresh_entities()
        for path in files:
            stats["scanned"] += 1
            try:
                chunks = split_and_tag(path, CHUNK_SIZE, CHUNK_OVERLAP)
            except Exception as exc:
                stats["failed"] += 1
                log_event("kb", "warn", f"解析失败 {path.name}: {exc}")
                continue
            source = path.relative_to(inbox).as_posix()
            doc_id = content_doc_id(source)
            for c in chunks:
                c["doc_id"] = doc_id
                c["section"] = c.get("section") or path.stem
                c["chunk_id"] = chunk_id_of(doc_id, 0, c["section"] + "\n" + c["text"], source)
                c["source"] = source
                c["entities"] = tag_entities(c["text"])
                c["kind"] = "inbox"
            chunks = list({c["chunk_id"]: c for c in chunks}.values())
            stats["chunks"] += len(chunks)
            ids = sorted(c["chunk_id"] for c in chunks)
            existing = st.exists_many(ids)
            fresh = [c for c in chunks if c["chunk_id"] not in existing]
            revision = {"source": source, "ids": [str(cid) for cid in ids],
                        "legacy": path.name if source != path.name and name_counts[path.name] == 1 else ""}
            previous = revisions.get(doc_id)
            if KB_REQUIRE_REVIEW and not force:
                if previous == revision or (not previous and committed.get(doc_id) == revision and not fresh):
                    stats["skipped"] += len(chunks)
                    continue
                meta.kb_pending.delete(doc_id=doc_id)
                if fresh:
                    meta.kb_pending.insert_many(fresh)
                revisions[doc_id] = revision
                stats["review_pending"] += len(fresh)
                stats["skipped"] += len(chunks) - len(fresh)
                continue
            stats["skipped"] += len(chunks) - len(fresh)
            t_embed = time.perf_counter()
            stats["added"] += _apply(fresh)
            stats["embed_ms"] += (time.perf_counter() - t_embed) * 1000
            if fresh or committed.get(doc_id) != revision:
                _finish_revision(st, doc_id, revision)
                committed[doc_id] = revision
            if previous:
                meta.kb_pending.delete(doc_id=doc_id)
                revisions.pop(doc_id)
            for c in fresh:
                meta.kb_indexed.insert_one({"chunk_id": c["chunk_id"], "doc_id": c["doc_id"],
                                            "at": stats["at"]})
        st.flush()
        meta.meta_set("kb_pending_revisions", revisions)
        meta.meta_set("kb_inbox_revisions", committed)
        stats["total_chunks"] = st.count()
        stats["duration_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        stats["embed_ms"] = round(stats["embed_ms"], 1)
        stats["review_pending_total"] = meta.kb_pending.count()
        _LAST.update(stats)
        meta.meta_set("kb_sync_last", stats)
        log_event("kb", "info", "同步完成 " + json.dumps(
            {k: stats[k] for k in ("scanned", "added", "skipped", "total_chunks", "duration_ms")},
            ensure_ascii=False))
        return stats


def _finish_revision(st, doc_id: str, revision: dict) -> None:
    ids = {int(value) for value in revision["ids"]}
    if st.exists_many(ids) != ids:
        raise RuntimeError("同步向量不完整，保留旧版知识块")
    st.prune_source(revision["source"], doc_id, ids, legacy_inbox=True)
    if revision["legacy"]:
        st.prune_source(revision["legacy"], doc_id, ids, legacy_inbox=True)


def approve_pending() -> dict:
    """把 kb_pending 里的块确认入库（``KB_REQUIRE_REVIEW=true`` 时使用）。"""
    with _LOCK:
        meta = get_meta()
        st = store_mod.get_store()
        revisions = meta.meta_get("kb_pending_revisions") or {}
        committed = meta.meta_get("kb_inbox_revisions") or {}
        rows = meta.kb_pending.find()
        existing = st.exists_many(row["chunk_id"] for row in rows)
        added = _apply([dict(row) for row in rows if row["chunk_id"] not in existing])
        for doc_id, revision in revisions.items():
            _finish_revision(st, doc_id, revision)
            committed[doc_id] = revision
        st.flush()
        meta.meta_set("kb_inbox_revisions", committed)
        meta.meta_set("kb_pending_revisions", {})
        for row in rows:
            meta.kb_pending.delete(chunk_id=row["chunk_id"])
        out = {"approved": added, "total_chunks": st.count()}
        log_event("kb", "info", f"审核通过 {added} 块")
        return out


def last_stats() -> dict:
    meta = get_meta()
    saved = meta.meta_get("kb_sync_last") or {}
    st = store_mod.get_store()
    out = dict(_LAST)
    out.update(saved)
    out["total_chunks"] = st.count()
    out["store"] = st.info()
    out["review_pending_total"] = meta.kb_pending.count()
    out["require_review"] = KB_REQUIRE_REVIEW
    out["watchdog"] = KB_WATCHDOG
    return out


# ---------------------------------------------------------------- watchdog
_OBSERVER = None


def start_watchdog(on_change=None) -> bool:
    """监听 data/inbox，新增/修改文件即触发同步。"""
    global _OBSERVER
    if _OBSERVER is not None or not KB_WATCHDOG:
        return _OBSERVER is not None
    try:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers.polling import PollingObserver
    except Exception as exc:
        log_event("kb", "warn", f"watchdog 不可用：{exc}")
        return False

    class _Handler(FileSystemEventHandler):
        def on_created(self, event):
            if not event.is_directory:
                self.sync_path(event.src_path)

        on_modified = on_created

        def on_moved(self, event):
            if not event.is_directory:
                self.sync_path(event.dest_path)

        def sync_path(self, path):
            if Path(path).suffix.lower() not in (".md", ".txt", ".markdown", ".html"):
                return
            log_event("kb", "info", f"检测到文件变更：{Path(path).name}")
            try:
                stats = sync_once()
                if on_change:
                    on_change(stats)
            except Exception as exc:
                log_event("kb", "error", f"自动同步失败：{exc}")

    try:
        # Windows/macOS 的 Docker 绑定挂载不保证传递宿主文件变更事件。
        obs = PollingObserver()
        obs.schedule(_Handler(), str(INBOX_DIR), recursive=True)
        obs.daemon = True
        obs.start()
        _OBSERVER = obs
        log_event("kb", "info", f"watchdog 已启动：{INBOX_DIR}")
        return True
    except Exception as exc:
        log_event("kb", "warn", f"watchdog 启动失败：{exc}")
        return False


def stop_watchdog() -> None:
    global _OBSERVER
    if _OBSERVER is not None:
        try:
            _OBSERVER.stop()
            _OBSERVER.join(timeout=2)
        except Exception:
            pass
        _OBSERVER = None
