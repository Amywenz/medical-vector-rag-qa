# -*- coding: utf-8 -*-
"""检索评测：把「模型自评」换成「评测集口径」。

评测集 ``data/eval/rag_eval.jsonl`` 每行：
    {"question": ..., "expect_doc_id": ..., "expect_section": ..., "expect_status": ...}

指标：
- ``retrieval_hit@N``    top-N 证据里是否出现期望文档（正常问句）
- ``status_accuracy``    5 类 status 判定是否符合预期
- ``citation_rate``      返回 ok 的答案中引用覆盖校验通过的比例
- ``avg_embed_search_ms`` 本地 0.6B 编码 + ANN 检索的平均耗时（B-V1 判据）
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

# 以 `python tools/eval_rag.py` 运行时 sys.path[0] 是 tools/，补上项目根
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import config
from rag.meta import get_meta
from rag.pipeline import rag_answer

from log_utils import log_event


def load_cases(limit: int | None = None) -> list[dict]:
    rows = []
    with open(config.EVAL_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows[:limit] if limit else rows


def run_eval(limit: int | None = None) -> dict:
    cases = load_cases(limit)
    t0 = time.perf_counter()
    hit = ok_total = status_ok = cite_ok = 0
    embed_search, totals = [], []
    misses = []
    for c in cases:
        r = rag_answer(c["question"])
        got = r.get("status")
        expect = c.get("expect_status", "ok")
        if got == expect:
            status_ok += 1
        elif len(misses) < 20:
            misses.append({"question": c["question"], "expect": expect, "got": got})
        ts = r.get("timings", {})
        if ts:
            embed_search.append(ts.get("embed", 0) + ts.get("search", 0))
            totals.append(ts.get("total", 0))
        if got == "ok":
            ok_total += 1
            cite_ok += 1 if r.get("citation", {}).get("ok") else 0
            doc_ids = {e.get("doc_id") for e in r.get("evidence", [])}
            want = c.get("expect_doc_ids") or c.get("expect_doc_id")
            wants = set(want if isinstance(want, list) else [want]) if want else set()
            if not wants or wants & doc_ids:
                hit += 1
            elif len(misses) < 20:
                misses.append({"question": c["question"], "expect_doc": want,
                               "got_docs": list(doc_ids)[:4]})
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "eval_set": len(cases),
        "embed_backend": __import__("rag.embed", fromlist=["backend"]).backend(),
        "llm_backend": __import__("rag.llm", fromlist=["backend"]).backend(),
        "indexed_chunks": __import__("rag.store", fromlist=["get_store"]).get_store().count(),
        "status_accuracy": round(status_ok / len(cases), 4) if cases else 0,
        "retrieval_hit_rate": round(hit / ok_total, 4) if ok_total else 0,
        "citation_rate": round(cite_ok / ok_total, 4) if ok_total else 0,
        "ok_answers": ok_total,
        "avg_embed_search_ms": round(statistics.mean(embed_search), 2) if embed_search else 0,
        "avg_total_ms": round(statistics.mean(totals), 2) if totals else 0,
        "duration_s": round(time.perf_counter() - t0, 1),
        "misses": misses,
    }
    targets = {"retrieval_hit_rate": 0.90, "status_accuracy": 0.95, "citation_rate": 0.98,
               "avg_embed_search_ms": 150}
    report["targets"] = targets
    report["pass"] = {
        "retrieval_hit_rate": report["retrieval_hit_rate"] >= targets["retrieval_hit_rate"],
        "status_accuracy": report["status_accuracy"] >= targets["status_accuracy"],
        "citation_rate": report["citation_rate"] >= targets["citation_rate"],
        "embed_search_latency": report["avg_embed_search_ms"] < targets["avg_embed_search_ms"],
    }
    path = config.DATA_DIR / "eval" / "report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    get_meta().meta_set("last_eval", report)
    log_event("api", "info", f"评测完成 hit={report['retrieval_hit_rate']} "
                             f"status={report['status_accuracy']} cite={report['citation_rate']}")
    return report


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="检索与状态评测（口径绑定 data/eval/rag_eval.jsonl）")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0 = 全量）")
    ap.add_argument("--quiet", action="store_true", help="只打印关键指标")
    args = ap.parse_args()
    rep = run_eval(args.limit or None)
    if args.quiet:
        print(json.dumps({k: rep[k] for k in ("eval_set", "status_accuracy", "retrieval_hit_rate",
                                              "citation_rate", "avg_embed_search_ms", "pass")},
                         ensure_ascii=False, indent=1))
    else:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
