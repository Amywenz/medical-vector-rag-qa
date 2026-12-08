# -*- coding: utf-8 -*-
"""入库：语料 → 切块 → 打标 → 本地 0.6B 批量编码 → 向量库 upsert。

幂等性来自 ``chunk_id = sha256(doc_id:index:text)[:16]``：
同一份语料重复跑，``exists_many`` 全命中，新增恒为 0（VB2 / VB12）。

用法：
    python -m rag.ingest                 # 全量增量（只补新增块）
    python -m rag.ingest --reindex       # 换模型后全量重建
    python -m rag.ingest --limit 200     # 只处理前 200 个文件（演示用）
    python -m rag.ingest --stats         # 只看统计
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import Counter
from pathlib import Path

from config import (CHUNK_OVERLAP, CHUNK_SIZE, CORPUS_DIR, DICT_PATH, EMBED_BATCH,
                    EMBED_MODEL, EMBED_WORKERS, ROOT)
from rag import embed, store as store_mod
from rag.chunk import refresh_entities, split_and_tag
from rag.meta import get_meta

from log_utils import log_event


def _files(corpus: Path) -> list[Path]:
    if corpus.is_file():
        return [corpus] if corpus.suffix == ".md" else []
    return sorted(corpus.rglob("*.md"))


def _corpus_signature(files: list[Path]) -> str:
    digest = hashlib.sha256()
    digest.update(repr((str(CORPUS_DIR), CHUNK_SIZE, CHUNK_OVERLAP, EMBED_MODEL,
                        embed.backend())).encode("utf-8"))
    inputs = files + [DICT_PATH, ROOT / "rag/chunk.py", ROOT / "rag/product_catalog.py",
                      ROOT / "rag/condition_catalog.py"]
    inputs.extend(sorted((ROOT / "resource").glob("*.json")))
    for path in inputs:
        try:
            info = path.stat()
            digest.update(repr((str(path), info.st_size, info.st_mtime_ns)).encode("utf-8"))
        except FileNotFoundError:
            digest.update(repr((str(path), None)).encode("utf-8"))
    return digest.hexdigest()


def ingest_corpus(corpus: Path | str = CORPUS_DIR, reindex: bool = False,
                  limit: int | None = None) -> dict:
    corpus = Path(corpus)
    st = store_mod.get_store()
    meta = get_meta()
    t_all = time.perf_counter()
    if reindex:
        st.init_collection(recreate=True)
        log_event("rag", "info", "已重建 collection（换模型/换切块策略时使用）")
    had_vectors = not reindex and st.count() > 0

    files = _files(corpus)
    if limit:
        files = files[:limit]
    full_corpus = not limit and corpus.resolve() == CORPUS_DIR.resolve()
    signature = _corpus_signature(files) if full_corpus else None
    manifest = (meta.meta_get("corpus_manifest") or {}) if signature else {}
    if not reindex and signature and manifest.get("signature") == signature:
        point_ids = {int(cid) for cid in manifest["ids"]}
        if st.exists_many(point_ids) == point_ids:
            info = st.info()
            previous = {"scanned": len(files), "chunks": len(point_ids), "added": 0,
                        "skipped": len(point_ids), "failed": 0, "embed_ms": 0.0,
                        "total_ms": round((time.perf_counter() - t_all) * 1000, 1),
                        "embed_backend": embed.backend(), "store": info["backend"],
                        "total_chunks": info["count"], "dim": info["dim"],
                        "distance": info["distance"], "by_kind": {}, "avg_embed_ms_per_chunk": 0.0}
            meta.meta_set("kb_stats", previous)
            log_event("rag", "info", f"入库完成 扫描文件={len(files)} 跳过={len(point_ids)} 新增=0")
            return previous
    source_root = CORPUS_DIR if corpus.resolve().is_relative_to(CORPUS_DIR.resolve()) else corpus
    source_counts = Counter(p.name for p in (files if full_corpus else _files(source_root)))
    refresh_entities()

    scanned = chunks_total = added = skipped = failed = 0
    embed_ms = 0.0
    by_kind: Counter = Counter()
    corpus_kinds: Counter = Counter()
    corpus_ids: set[int] = set()
    pending: list[tuple[Path, list[dict]]] = []
    pending_count = 0
    group_size = max(1, EMBED_BATCH) * max(1, EMBED_WORKERS)
    vectors_by_text: dict[str, list[float]] = {}

    def write_group() -> None:
        nonlocal added, skipped, embed_ms
        existing = st.exists_many(c["chunk_id"] for _, chunks in pending for c in chunks)
        fresh = [c for _, chunks in pending for c in chunks if c["chunk_id"] not in existing]
        skipped += sum(len(chunks) for _, chunks in pending) - len(fresh)
        if fresh:
            t0 = time.perf_counter()
            missing_texts = list(dict.fromkeys(c["text"] for c in fresh if c["text"] not in vectors_by_text))
            vectors = embed.encode_docs(missing_texts)
            embed_ms += (time.perf_counter() - t0) * 1000
            vectors_by_text.update(zip(missing_texts, vectors, strict=True))
            for chunk in fresh:
                chunk["dense"] = vectors_by_text[chunk["text"]]
            added += st.upsert_chunks(fresh)
            if corpus != CORPUS_DIR or existing:
                written = st.exists_many(c["chunk_id"] for c in fresh)
                if len(written) != len({c["chunk_id"] for c in fresh}):
                    raise RuntimeError("向量写入不完整，保留旧版本")
            by_kind.update(c["kind"] for c in fresh)
        if not reindex:
            for path, chunks in pending:
                if not chunks or source_counts[path.name] != 1:
                    continue
                keep = {c["chunk_id"] for c in chunks}
                if corpus != CORPUS_DIR or chunks[0]["kind"] == "label" or (
                    had_vectors and not keep.issubset(existing)
                ):
                    st.prune_source(path.name, path.stem, keep)

    for path in files:
        scanned += 1
        try:
            chunks = split_and_tag(path)
        except Exception as exc:
            failed += 1
            log_event("rag", "warn", f"切块失败 {path.name}: {exc}")
            continue
        chunks_total += len(chunks)
        if full_corpus:
            corpus_ids.update(c["chunk_id"] for c in chunks)
            corpus_kinds.update(c["kind"] for c in chunks)
        pending.append((path, chunks))
        pending_count += len(chunks)
        if pending_count >= group_size:
            write_group()
            if added and (scanned <= 8 or scanned % 100 < len(pending)):
                log_event("rag", "info", f"入库进度 文件={scanned}/{len(files)} 新增={added} 跳过={skipped}")
            if len(vectors_by_text) > 1024:
                vectors_by_text.clear()
            pending.clear()
            pending_count = 0
    if pending:
        write_group()

    st.flush()
    total_ms = (time.perf_counter() - t_all) * 1000
    info = st.info()
    stats = {"scanned": scanned, "chunks": chunks_total, "added": added,
             "skipped": skipped, "failed": failed,
             "embed_ms": round(embed_ms, 1), "total_ms": round(total_ms, 1),
             "embed_backend": embed.backend(), "store": info.get("backend"),
             "total_chunks": info.get("count", 0), "dim": info.get("dim"),
             "distance": info.get("distance"), "by_kind": dict(by_kind),
             "avg_embed_ms_per_chunk": round(embed_ms / added, 2) if added else 0.0}
    meta.meta_set("kb_stats", stats)
    if signature and not failed and len(corpus_ids) == chunks_total:
        meta.meta_set("corpus_manifest", {"signature": signature, "ids": list(map(str, sorted(corpus_ids))),
                                         "by_kind": dict(corpus_kinds)})
    log_event("rag", "info", "入库完成 " + json.dumps(
        {k: stats[k] for k in ("scanned", "chunks", "added", "skipped", "total_chunks")},
        ensure_ascii=False))
    return stats


def chunk_stats() -> dict:
    """不编码、只看切块规模：用于快速确认语料是否达到数据量要求。"""
    files = _files(CORPUS_DIR)
    manifest = get_meta().meta_get("corpus_manifest") or {}
    st = store_mod.get_store()
    info = st.info()
    if manifest.get("signature") == _corpus_signature(files):
        return {"corpus_files": len(files), "chunks": len(manifest["ids"]), "by_kind": manifest["by_kind"],
                "indexed": info["count"], "store": info}
    by_kind: Counter = Counter()
    total = 0
    for p in files:
        for c in split_and_tag(p):
            total += 1
            by_kind[c["kind"]] += 1
    return {"corpus_files": len(files), "chunks": total, "by_kind": dict(by_kind),
            "indexed": info["count"], "store": info}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(CORPUS_DIR))
    ap.add_argument("--reindex", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()
    if args.stats:
        print(json.dumps(chunk_stats(), ensure_ascii=False, indent=1))
        return 0
    stats = ingest_corpus(args.corpus, reindex=args.reindex, limit=args.limit or None)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return int(stats["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())

