# -*- coding: utf-8 -*-
"""FastAPI 应用：演示页 + 问答接口 + 五个管理接口 + 健康检查。

启动时挂三件事：初始化 collection、watchdog 监听 inbox、APScheduler 定时同步。
容器里以 ``uvicorn GUI:app --host 0.0.0.0 --port 8000`` 启动（必须 0.0.0.0，手机才能访问）。
"""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
from backup.backup import last_status, run_backup
from kb.auto_add import (approve_pending, last_stats, start_watchdog,
                         stop_watchdog, sync_once)
from log_utils import log_event, tail
from rag import embed, llm
from rag.ingest import chunk_stats, ingest_corpus
from rag.meta import get_meta
from rag.pipeline import rag_answer, regression
from rag.relations import find_relations
from rag.store import get_store, reset_store

DEMO_CASES = [
    "常见疾病清单",
    "腹泻怎么办",
    "小腿抽筋怎么办",
    "灰指甲怎么治疗",
    "过敏性鼻炎吃什么药，各年龄段每天用量是多少",
    "风热感冒吃什么药",
    "感冒需要做什么检查",
    "怎么预防感冒",
    "阿莫西林有什么副作用",
    "高血压要治疗多久",
    "量子纠缠怎么影响股票",
    "那个东西能不能吃",
    "孕妇胸闷气短怎么办",
]

_SCHED = None


def _start_sync_scheduler():
    """定时扫描 inbox（与 watchdog、手动接口共用同一条流水线）。"""
    global _SCHED
    if config.KB_SYNC_INTERVAL_MIN <= 0:
        return None
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        sched = BackgroundScheduler(timezone="Asia/Shanghai")
        sched.add_job(lambda: sync_once(), "interval",
                      minutes=config.KB_SYNC_INTERVAL_MIN, id="kb_sync",
                      max_instances=1, coalesce=True)
        sched.start()
        _SCHED = sched
        log_event("kb", "info", f"定时同步已启动 interval={config.KB_SYNC_INTERVAL_MIN}min")
        return sched
    except Exception as exc:
        log_event("kb", "warn", f"定时同步启动失败：{exc}")
        return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    log_event("api", "info", f"启动 scheme=B embed={embed.backend()} llm={llm.backend()} "
                             f"store={config.STORE_BACKEND}")
    try:
        get_store().init_collection()
    except Exception as exc:
        log_event("api", "error", f"初始化 collection 失败：{exc}")
    start_watchdog()
    _start_sync_scheduler()
    yield
    stop_watchdog()
    if _SCHED is not None:
        try:
            _SCHED.shutdown(wait=False)
        except Exception:
            pass
    try:
        get_store().close()
    except Exception:
        pass
    log_event("api", "info", "已停止")


app = FastAPI(title="医药向量 RAG 问答系统 · 方案 B", version="1.0.0", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=config.WEB_DIR / "assets"), name="web-assets")


class Ask(BaseModel):
    question: str
    session_id: str = ""


# ---------------------------------------------------------------- 页面与静态
@app.get("/")
def home():
    return FileResponse(config.WEB_DIR / "index.html")


@app.get("/manifest.json")
def manifest():
    return FileResponse(config.WEB_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(config.WEB_DIR / "sw.js", media_type="application/javascript")


@app.get("/icon.png")
def icon():
    return FileResponse(config.WEB_DIR / "icon.png", media_type="image/png")


@app.get("/icon-192.png")
def small_icon():
    return FileResponse(config.WEB_DIR / "icon-192.png", media_type="image/png")


@app.get("/mobile")
def mobile():
    return FileResponse(config.MOBILE_DIR / "app.html")


# ---------------------------------------------------------------- 健康检查
@app.get("/health")
def health():
    st = get_store()
    info = st.info()
    meta = get_meta()
    return {
        "scheme": "B",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "vector": {"backend": info.get("backend"), "collection": config.COLLECTION,
                   "dim": info.get("dim"), "distance": info.get("distance"),
                   "count": info.get("count"), "ok": bool(info.get("count"))},
        "embedding": embed.probe(),
        "llm_api": llm.probe(),
        "mongo": meta.status(),
        "kb": {"require_review": config.KB_REQUIRE_REVIEW,
               "interval_min": config.KB_SYNC_INTERVAL_MIN,
               "inbox": str(config.INBOX_DIR)},
        "backup": {"dry_run": config.BACKUP_DRY_RUN, "cron_hour": config.BACKUP_CRON_HOUR,
                   "repo": config.BACKUP_REPO},
        "config": {"top_k": config.RAG_TOP_K, "top_n": config.RAG_TOP_N,
                   "min_score": config.RAG_MIN_SCORE,
                   "chunk_size": config.CHUNK_SIZE, "overlap": config.CHUNK_OVERLAP},
    }


@app.get("/ready")
def ready():
    vector = get_store().info()
    embedding = embed.probe()
    mongo = get_meta().status()
    checks = {
        "qdrant": vector.get("backend") == "qdrant" and not vector.get("error"),
        "ollama": embedding["backend"] == "ollama" and embedding["reachable"],
        "mongo": mongo["backend"] == "mongo" and mongo["ok"],
    }
    ok = all(checks.values())
    return JSONResponse({"ready": ok, "checks": checks}, status_code=200 if ok else 503)


@app.get("/entities/relations")
def entity_relations(name: str = Query(min_length=1, max_length=100)):
    matches = find_relations(name)
    if not matches:
        raise HTTPException(status_code=404, detail="实体未收录于结构化种子知识库")
    return {"query": name, "source_type": "seed_corpus", "matches": matches}


@app.get("/demo/cases")
def cases():
    return DEMO_CASES


# ---------------------------------------------------------------- 问答
@app.post("/ask")
def ask(body: Ask):
    return rag_answer(body.question, body.session_id)


# ---------------------------------------------------------------- 管理接口
@app.post("/admin/init")
def admin_init():
    info = get_store().init_collection()
    return {"ok": True, "collection": info}


@app.post("/admin/reindex")
def admin_reindex():
    """换 embedding 模型后全量重建 collection（同一流水线，仍由本地 0.6B 完成）。"""
    reset_store()
    stats = ingest_corpus(reindex=True)
    return {"ok": True, "stats": stats}


@app.post("/admin/kb/sync")
def kb_sync():
    return sync_once()


@app.get("/admin/kb/stats")
def kb_stats():
    return last_stats()


@app.post("/admin/kb/approve")
def kb_approve():
    return approve_pending()


@app.post("/admin/backup/run")
def backup_run(dry_run: bool = False):
    return run_backup(reason="api", force_dry_run=dry_run)


@app.get("/admin/backup/status")
def backup_status():
    return last_status()


@app.get("/admin/stats")
def stats():
    st = get_store()
    info = st.info()
    corpus = chunk_stats()
    by_kind = st.counts_by("kind")
    by_dept = st.counts_by("dept")
    gen = json.loads((config.DATA_DIR / "stats.json").read_text(encoding="utf-8")) \
        if (config.DATA_DIR / "stats.json").exists() else {}
    indexed = int(info.get("count") or 0)
    return {"collection": info, "corpus": corpus, "by_kind": by_kind,
            "by_dept": by_dept, "generated": gen,
            # 可检索数据条数就是向量块数：FAQ 卡片与文档都已切块入库，不能重复相加
            "total_data": indexed,
            "sources": {"documents": corpus.get("corpus_files"),
                        "chunks": corpus.get("chunks"), "faq_cards": by_kind.get("faq", 0),
                        "eval_cases": gen.get("eval_rows")}}


@app.post("/admin/regression")
def admin_regression():
    return regression()


@app.get("/admin/logs")
def logs(limit: int = 80):
    return {"backup": tail("backup", limit), "kb": tail("kb", limit),
            "query": tail("query", limit), "api": tail("api", limit)}


@app.get("/admin/eval")
def admin_eval(limit: int = 0, run: bool = False):
    """检索/状态评测：命中率、引用覆盖率、状态准确率。

    默认只读上次结果；``?run=true`` 现场重跑（评测集见 ``data/eval/rag_eval.jsonl``）。
    """
    from tools.eval_rag import run_eval
    saved = get_meta().meta_get("last_eval")
    if not run and saved:
        return saved
    return run_eval(limit or None)
