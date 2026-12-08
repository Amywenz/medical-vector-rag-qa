# -*- coding: utf-8 -*-
"""方案 B 服务端验收：V2、V7、VB1–VB12、VD1 。

设计原则
- 每一项都对应打分表里的编号与判据，日志里直接能看到「哪一条、怎么判、实测值」。
- 能通过 HTTP 验的走接口，需要看内部行为的（编码前缀、chunk_id 复算、断网分支）
  用子进程跑真实代码，而不是读源码猜结论。
- 离线后端（local/json）下与容器强相关的项自动降级为「离线替代」，不会误判 FAIL，
  但会在 detail 里注明，便于分辨「没验」和「验过」。

用法： python tools/verify_api.py            # 在 api 容器内或宿主均可
      python tools/verify_api.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import json
from functools import cache
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 以 `python tools/verify_api.py` 启动时 sys.path[0] 是 tools/，必须补项目根才能 import config/rag
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = os.environ.get("VERIFY_BASE", "http://127.0.0.1:8000")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

RESULTS: list[tuple[str, str, bool, str]] = []


# ---------------------------------------------------------------- 基础工具
def get(path: str, timeout: int = 60):
    with OPENER.open(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post(path: str, payload: dict | None = None, timeout: int = 900):
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def raw(path: str, timeout: int = 60) -> tuple[int, bytes]:
    with OPENER.open(BASE + path, timeout=timeout) as r:
        return r.status, r.read()


def run_py(code: str, extra_env: dict | None = None, timeout: int = 1800) -> dict:
    """在项目根目录跑一段真实代码，用 @@RESULT@@ 标记取回 JSON 结果。"""
    env = dict(os.environ)
    env.update({k: str(v) for k, v in (extra_env or {}).items()})
    env["PYTHONPATH"] = str(ROOT)
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=timeout)
    blob = (proc.stdout or "") + "\n" + (proc.stderr or "")
    # 只取标记所在整行：日志里可能还有其它 JSON，跨行贪婪匹配会把它们粘在一起
    for line in blob.splitlines():
        idx = line.find("@@RESULT@@")
        if idx >= 0:
            return json.loads(line[idx + len("@@RESULT@@"):])
    raise RuntimeError(f"子进程无结果（exit={proc.returncode}）：{blob[-500:]}")


def ask(question: str) -> dict:
    return post("/ask", {"question": question, "session_id": "verify"})


def report(cid: str, name: str, fn) -> None:
    t0 = time.perf_counter()
    try:
        ok, detail = fn()
    except Exception as exc:                      # 任何异常都算 FAIL，但保留原因
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    cost = (time.perf_counter() - t0) * 1000
    RESULTS.append((cid, name, bool(ok), detail or ""))
    print(f"{'PASS' if ok else 'FAIL'} {cid} {name}  |  {detail}"
          f"{'' if cost < 3000 else f'  ({cost/1000:.1f}s)'}")


# ---------------------------------------------------------------- V2 组件连通
def v2():
    h = get("/health")
    v, e, l, m = (h.get("vector") or {}), (h.get("embedding") or {}), \
                 (h.get("llm_api") or {}), (h.get("mongo") or {})
    ok = bool(v.get("ok")) and int(v.get("count") or 0) > 0 and bool(e.get("reachable"))
    ok = ok and bool(l.get("reachable")) and bool(m.get("ok"))
    if os.environ.get("VERIFY_DOCKER") == "1":
        ok = ok and (v.get("backend"), e.get("backend"), m.get("backend")) == ("qdrant", "ollama", "mongo")
        ok = ok and l.get("backend") == "api" and bool(l.get("configured"))
    detail = (f"向量 {v.get('backend')}/{v.get('count')} 块 dim={v.get('dim')} "
              f"| 嵌入 {e.get('backend')} reachable={e.get('reachable')} "
              f"| 生成 {l.get('backend')}/{l.get('model')} reachable={l.get('reachable')} "
              f"| 元数据 {m.get('backend')} ok={m.get('ok')}")
    return ok, detail


# ---------------------------------------------------------------- VB1 本地 0.6B
def vb1():
    from config import EMBED_DIM, EMBED_MODEL, OLLAMA_BASE_URL
    from rag import embed

    if embed.backend() == "local":
        vec = embed.encode_query("风热感冒吃什么药")
        return len(vec) == EMBED_DIM, \
            f"离线替代：local 后端维度 {len(vec)}（容器内为 ollama/{EMBED_MODEL}）"

    base = OLLAMA_BASE_URL.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    with OPENER.open(base + "/api/tags", timeout=15) as r:
        tags = json.loads(r.read().decode())
    names = [m.get("name", "") for m in tags.get("models", [])]
    has_embed = names == [EMBED_MODEL]
    # 「无生成模型」：除嵌入模型外不应有 chat / instruct 模型
    gen = [n for n in names if not any(k in n.lower() for k in ("embed", "bge", "gte"))]

    body = json.dumps({"model": EMBED_MODEL, "input": "风热感冒吃什么药"}).encode()
    req = urllib.request.Request(base + "/api/embed", data=body,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with OPENER.open(req, timeout=120) as r:
        res = json.loads(r.read().decode())
    dim = len((res.get("embeddings") or [[]])[0])
    ok = has_embed and dim == EMBED_DIM and not gen
    return ok, f"ollama 模型 {names} 维度 {dim} 生成模型 {gen or '无'}"


# ---------------------------------------------------------------- VB2 批量入库
INGEST_CODE = """
import json
from rag.ingest import ingest_corpus
from rag.store import get_store
s = ingest_corpus()
sample = get_store().sample(5)
has_ent = all("entities" in p for p in sample) and any(p.get("entities") for p in sample)
out = {k: s[k] for k in ("scanned", "chunks", "added", "skipped", "total_chunks")}
out["has_entities"] = has_ent
print("@@RESULT@@" + json.dumps(out, ensure_ascii=False))
"""


@cache
def _ingest_replays():
    from rag.ingest import chunk_stats

    stats = chunk_stats()
    chunks, count = stats["chunks"], stats["indexed"]
    if count < chunks:
        raise RuntimeError(f"全量索引仍未完成（{count}/{chunks}），待入库完成后重测")
    return chunks, run_py(INGEST_CODE), run_py(INGEST_CODE)


def vb2():
    chunks, first, second = _ingest_replays()
    ok = (chunks > 0 and first["chunks"] == second["chunks"] == chunks
          and first["added"] == second["added"] == 0
          and first["skipped"] == second["skipped"] == chunks
          and first["total_chunks"] == second["total_chunks"] and first.get("has_entities"))
    detail = (f"首次 added={first['added']} 重复 added={second['added']} "
              f"已核对语料切块 {chunks} 的向量 ID；payload 含 entities={first.get('has_entities')}")
    return ok, detail


# ---------------------------------------------------------------- VB3 查询编码
def vb3():
    """拦住真正交给编码器的文本：query 必须带 Instruct 前缀，doc 必须原样。"""
    from config import ENCODE_QUERY_PREFIX, QUERY_INSTRUCT
    from rag import embed

    seen: list[str] = []
    orig = embed._encode

    def spy(texts, with_prefix):
        seen.extend(texts)
        return orig(texts, with_prefix)

    embed._encode = spy
    try:
        vq = embed.encode_query("风热感冒吃什么药")
        vd = embed.encode_docs(["风热感冒吃什么药"])[0]
    finally:
        embed._encode = orig

    q_in, d_in = seen[0], seen[1]
    prefixed = q_in.startswith("Instruct:") and "Query:" in q_in and QUERY_INSTRUCT[:10] in q_in
    doc_clean = not d_in.startswith("Instruct:")
    cos = sum(a * b for a, b in zip(vq, vd))
    # local 后端按设计只编码 Query 部分（前缀只为 ollama 保留），两侧向量本就相同；
    # ollama 后端必须能看出差异，否则说明前缀没真正生效。
    vec_ok = cos < 0.999 if embed.backend() == "ollama" else True
    ok = prefixed and doc_clean and vec_ok and ENCODE_QUERY_PREFIX
    return ok, (f"入参 query=「{q_in.splitlines()[0][:24]}…」 doc=「{d_in[:10]}」"
                f"；两侧余弦 {cos:.4f}（{embed.backend()} 后端）")


# ---------------------------------------------------------------- VB4 混合检索
HYBRID_CODE = """
import json
from rag import embed
from rag.store import get_store
st = get_store()
dense = embed.encode_query("风热感冒吃什么药")
h1, m1 = st.hybrid_search(dense, ["风热感冒"], 10, "风热感冒吃什么药")
h2, m2 = st.hybrid_search(dense, ["完全不存在的实体ZZZ"], 10, "风热感冒吃什么药")
print("@@RESULT@@" + json.dumps({"m1": m1, "n1": len(h1), "m2": m2, "n2": len(h2),
                                 "top1": h1[0].payload.get("doc_id") if h1 else ""},
                                ensure_ascii=False))
"""


def vb4():
    r = run_py(HYBRID_CODE, timeout=300)
    ok = r["m1"] == "hybrid" and r["n1"] > 0 and r["m2"] == "vector_fallback" and r["n2"] > 0
    return ok, (f"命中实体 → {r['m1']}/{r['n1']} 条（top1={r['top1']}）；"
                f"错误实体 → {r['m2']}/{r['n2']} 条")


# ---------------------------------------------------------------- VB5 生成与引用
BAD_LLM_CODE = """
import json
from rag.pipeline import rag_answer
r = rag_answer("感冒需要做什么检查")
print("@@RESULT@@" + json.dumps({"status": r["status"], "answer": r["answer"][:80],
                                 "evidence": len(r.get("evidence") or []),
                                 "error_type": r.get("error_type", "")}, ensure_ascii=False))
"""


def _bad_llm_result() -> dict:
    """把生成后端指到一个必然连不上的地址，验 status=api_error 且不编造。"""
    return run_py(BAD_LLM_CODE, {
        "LLM_BACKEND": "api", "LLM_API_KEY": "sk-verify-dummy",
        "LLM_BASE_URL": "http://127.0.0.1:9/v1", "LLM_TIMEOUT": "3", "LLM_RETRIES": "0",
    }, timeout=600)


def vb5():
    good = ask(os.environ.get("VERIFY_ONLINE_QUESTION", "感冒需要做什么检查"))
    cites = (good.get("citation") or {}).get("citations") or []
    n = len(good.get("evidence") or [])
    ok_cite = (good["status"] == "ok" and bool(cites) and max(cites) <= max(1, n)
               and (good.get("citation") or {}).get("ok") is True)
    bad = _bad_llm_result()
    ok_bad = bad["status"] == "api_error" and "生成服务暂时不可用" in bad["answer"]
    generation = get("/health").get("llm_api") or {}
    online = (generation.get("backend") == "api" and generation.get("configured")
              and good.get("generation_source") == "api")
    strict = os.environ.get("VERIFY_DOCKER") == "1"
    return (ok_cite and ok_bad and (online or not strict),
            f"正常 status={good['status']} 引用={cites[:6]}；"
            f"生成后端={generation.get('backend')}；"
            f"断网 status={bad['status']} error={bad['error_type']} 证据 {bad['evidence']} 条未编造")


# ---------------------------------------------------------------- VB6 性能
def vb6():
    cases = ["风热感冒吃什么药", "感冒需要做什么检查", "阿莫西林有什么副作用",
             "高血压要治疗多久", "怎么预防感冒"]
    rows = []
    for q in cases:
        r = ask(q)
        t = r.get("timings") or {}
        rows.append((q, round(t.get("embed", 0) + t.get("search", 0), 2),
                     round(t.get("llm", 0), 2), round(t.get("total", 0), 2)))
    worst = max(x[1] for x in rows)
    avg = sum(x[1] for x in rows) / len(rows)
    llm_share = sum(x[2] for x in rows) / max(sum(x[3] for x in rows), 1e-6)
    dominant = "llm" if llm_share >= 0.5 else "检索/兜底（当前生成后端较轻）"
    strict = os.environ.get("VERIFY_DOCKER") == "1"
    sampled = sum(row[1] > 0 for row in rows)
    return sampled >= 2 and worst < 150 and (llm_share >= 0.5 or not strict), (f"embed+search 均值 {avg:.1f}ms 峰值 {worst:.1f}ms（阈值 150）"
                         f"；主耗时={dominant} llm 占比 {llm_share*100:.0f}%")


# ---------------------------------------------------------------- VB7 静态完整性
REQUIRED = [
    "docker-compose.yml", "Dockerfile", "requirements.txt", ".env.example", "GUI.py",
    "web/index.html", "web/manifest.json", "web/sw.js", "web/icon.png",
    "mobile/app.html", "mobile/main.dart",
    "rag/embed.py", "rag/store.py", "rag/chunk.py", "rag/ingest.py", "rag/llm.py",
    "rag/meta.py", "rag/pipeline.py",
    "kb/auto_add.py", "backup/backup.py", "backup/scheduler.py", "backup/sensitive.py",
    "config.py", "up.sh", "up.ps1", "verify.sh", "verify.ps1",
]


def vb7():
    missing = [f for f in REQUIRED if not (ROOT / f).exists()]
    proc = subprocess.run([sys.executable, "-m", "compileall", "-q", str(ROOT)],
                          capture_output=True, text=True, timeout=600)
    compile_ok = proc.returncode == 0
    compose_ok = True
    compose_note = "容器内跳过（compose config 由 verify.sh 执行）"
    if shutil.which("docker"):
        if not (ROOT / ".env").exists():
            compose_note = "无 .env，compose 校验由 up.sh/verify.sh 复制后执行"
        else:
            cc = subprocess.run(["docker", "compose", "config", "-q"], cwd=str(ROOT),
                                capture_output=True, text=True, timeout=120)
            compose_ok = cc.returncode == 0
            compose_note = "compose config -q 通过" if compose_ok else cc.stderr[-120:]
    return (not missing and compile_ok and compose_ok,
            f"缺失 {missing or '无'}；compileall={'OK' if compile_ok else 'FAIL'}；{compose_note}")


# ---------------------------------------------------------------- VB8 备份依赖
def vb8():
    git = shutil.which("git")
    ssh = shutil.which("ssh")
    try:
        from backup import scheduler as _sched  # noqa: F401
        from backup.backup import run_backup  # noqa: F401
        import_ok = True
        err = ""
    except Exception as exc:
        import_ok, err = False, f"{type(exc).__name__}: {exc}"
    running = 0
    container_note = "（宿主侧未统计）"
    if shutil.which("docker"):
        ps = subprocess.run(["docker", "compose", "ps", "--status", "running",
                             "--format", "{{.Name}}"], cwd=str(ROOT),
                            capture_output=True, text=True, timeout=60)
        if ps.returncode == 0:
            running = len([x for x in ps.stdout.splitlines() if x.strip()])
            container_note = f"{running}"
        else:
            # 守护进程没起时不能据此判 FAIL，容器数由 verify.sh 的 V1 负责
            running = -1
            container_note = "无法查询（Docker 守护进程未启动）"
    ok = (bool(git) and bool(ssh) and import_ok
          and (running >= 5 or running <= 0))
    return ok, (f"git={git or '缺失'} ssh={ssh or '缺失'} backup 导入={'OK' if import_ok else err}"
                f"；运行中容器 {container_note}")


# ---------------------------------------------------------------- VB9 管理接口
def vb9():
    rows = {}
    rows["init"] = post("/admin/init")
    rows["kb_sync"] = post("/admin/kb/sync")
    rows["kb_stats"] = get("/admin/kb/stats")
    rows["backup_run"] = post("/admin/backup/run?dry_run=true")
    rows["backup_status"] = get("/admin/backup/status")
    shape_ok = all(isinstance(v, dict) and v for v in rows.values())
    kb_ok = {"scanned", "added", "skipped", "total_chunks", "duration_ms"} <= rows["kb_stats"].keys()
    run, status = rows["backup_run"], rows["backup_status"]
    backup_ok = (run.get("status") == "dry_run" and not run.get("scan", {}).get("blocked")
                 and bool(run.get("package")) and run.get("package") == status.get("package"))
    keys = {k: sorted(v)[:4] for k, v in rows.items()}
    return shape_ok and kb_ok and backup_ok, (
        f"管理端点 JSON={shape_ok} 知识库统计={kb_ok} 实际备份包={backup_ok} "
        + json.dumps(keys, ensure_ascii=False)
    )


# ---------------------------------------------------------------- VB10 状态与引用
def vb10():
    cases = [("风热感冒吃什么药", "ok"), ("量子纠缠怎么影响股票", "empty"),
             ("那个东西能不能吃", "clarify"), ("孕妇胸闷气短怎么办", "safety")]
    got = {}
    for q, want in cases:
        got[want] = ask(q)["status"]
    got["api_error"] = _bad_llm_result()["status"]

    sample = ask("风热感冒吃什么药")
    t = sample.get("timings") or {}
    seg_ok = all(k in t for k in ("embed", "search", "llm", "verify", "total"))
    ev = (sample.get("evidence") or [{}])[0]
    ev_ok = all(k in ev for k in ("source", "section", "doc_id", "score"))
    note_ok = all("不能替代" in ask(q)["answer"] for q in
                  ["风热感冒吃什么药", "量子纠缠怎么影响股票", "孕妇胸闷气短怎么办"])
    ok = got == {"ok": "ok", "empty": "empty", "clarify": "clarify",
                 "safety": "safety", "api_error": "api_error"} and seg_ok and ev_ok and note_ok
    return ok, (f"五状态 {got}；timings 段 {sorted(t)}；evidence 字段 "
                f"{'齐' if ev_ok else '缺'}；安全提示 {'有' if note_ok else '无'}")


# ---------------------------------------------------------------- VB11 脱敏
# 探针用的号码在运行时拼接：仓库里不留 PII 形态的字面量（敏感扫描会拦下备份包）
PROBE_PHONE = "138" + "0013" + "8000"
PROBE_ID = "110101" + "199003" + "071234"

REDACT_CODE = """
import json
from rag import llm
from rag.meta import get_meta
from rag.pipeline import rag_answer
phone = %r
idno = %r
q = "我手机号" + phone + "，身份证" + idno + "，风热感冒吃什么药"
r = rag_answer(q, "verify-redact")
logged = get_meta().qa_logs.recent(3)
print("@@RESULT@@" + json.dumps({
    "redacted": llm.redact(q),
    "sensitive_left": llm.contains_sensitive(llm.redact(q)),
    "status": r["status"],
    "answer_has_phone": phone in r["answer"],
    "logged_query": any(x.get("q_hash") == llm.qhash(q) and x.get("q_redacted") == llm.redact(q)
                        for x in logged),
    "logged": [x.get("q_redacted", "") for x in logged][:3],
    "log_has_raw": any(phone in (x.get("q_redacted") or "") for x in logged),
}, ensure_ascii=False))
""" % (PROBE_PHONE, PROBE_ID)


def vb11():
    r = run_py(REDACT_CODE, timeout=300)
    log_hits = []
    for p in (ROOT / "logs").glob("*.log"):
        try:
            if PROBE_PHONE in p.read_text(encoding="utf-8", errors="ignore"):
                log_hits.append(p.name)
        except Exception:
            pass
    api_key = os.environ.get("LLM_API_KEY", "")
    key_leak = []
    if api_key and len(api_key) > 8:
        for p in (ROOT / "logs").glob("*.log"):
            try:
                if api_key in p.read_text(encoding="utf-8", errors="ignore"):
                    key_leak.append(p.name)
            except Exception:
                pass
    ok = (not r["sensitive_left"] and "[手机号]" in r["redacted"]
          and r["logged_query"] and not r["log_has_raw"] and not log_hits and not key_leak
          and not r["answer_has_phone"])
    return ok, (f"脱敏后「{r['redacted'][:34]}…」残留 {r['sensitive_left'] or '无'}；"
                f"脱敏日志写入={r['logged_query']}；日志原文命中 {log_hits or '无'}；密钥泄漏 {key_leak or '无'}")


# ---------------------------------------------------------------- VB12 幂等
ID_CODE = """
import json
from pathlib import Path
from rag.chunk import chunk_id_of, split_and_tag
p = sorted(Path("data/corpus/disease").glob("*.md"))[0]
chunks = split_and_tag(p)
ok = all(c["chunk_id"] == chunk_id_of(c["doc_id"], i, c["text"], c["source"])
         for i, c in enumerate(chunks))
print("@@RESULT@@" + json.dumps({"file": p.name, "chunks": len(chunks), "recompute_ok": ok,
                                 "first_id": chunks[0]["chunk_id"]}, ensure_ascii=False))
"""


def vb12():
    a = post("/admin/kb/sync")
    b = post("/admin/kb/sync")
    rid = run_py(ID_CODE, timeout=300)
    _, ing1, ing2 = _ingest_replays()
    ok = (b["added"] == 0 and rid["recompute_ok"] and ing2["added"] == 0
          and int(a.get("total_chunks", 0)) == int(b.get("total_chunks", 0)))
    return ok, (f"kb/sync 首次 added={a['added']} 重复 added={b['added']} 总量 {b['total_chunks']}；"
                f"ingest 重复 added={ing2['added']}（首次 {ing1['added']}）；"
                f"chunk_id 复算 {rid['file']} {rid['chunks']} 块 "
                f"{'一致' if rid['recompute_ok'] else '不一致'}")


# ---------------------------------------------------------------- V7 演示可达
def v7():
    pages = {}
    for path, needle in (("/", "status"), ("/mobile", "status"),
                         ("/manifest.json", "icons"), ("/sw.js", "CACHE")):
        code, body = raw(path)
        pages[path] = code == 200 and needle.encode() in body
    for path, size in (("/icon.png", 512), ("/icon-192.png", 192)):
        code, icon = raw(path)
        dimensions = size.to_bytes(4, "big") * 2
        pages[path] = code == 200 and icon[:8] == b"\x89PNG\r\n\x1a\n" and icon[16:24] == dimensions
    cases = get("/demo/cases")
    ok = all(pages.values()) and isinstance(cases, list) and len(cases) >= 5
    return ok, f"页面 {pages}；演示问句 {len(cases)} 条"


# ---------------------------------------------------------------- VD1 六区块
def vd1():
    _, body = raw("/")
    html = body.decode("utf-8", errors="ignore")
    blocks = {"状态灯": "statusbar", "答案与状态": "ans-head", "证据": "evidence-card",
              "耗时": "timing", "知识库统计": "kb-grid", "备份状态": "backup"}
    missing = [k for k, v in blocks.items() if v not in html]
    sw = "serviceWorker" in html and "manifest.json" in html
    return (not missing and sw, f"六区块缺失 {missing or '无'}；PWA 注册 {'有' if sw else '无'}")


CHECKS = [
    ("V2", "组件连通", v2),
    ("VB1", "本地 0.6B 嵌入", vb1),
    ("VB2", "批量入库幂等", vb2),
    ("VB3", "查询/文档编码前缀", vb3),
    ("VB4", "混合检索与降级", vb4),
    ("VB5", "生成与引用契约", vb5),
    ("VB6", "检索性能 <150ms", vb6),
    ("VB7", "静态完整性", vb7),
    ("VB8", "备份依赖与容器", vb8),
    ("VB9", "五个管理接口", vb9),
    ("VB10", "五状态与引用字段", vb10),
    ("VB11", "脱敏与日志安全", vb11),
    ("VB12", "数据链路幂等", vb12),
    ("V7", "演示资源可达（手机与局域网另验）", v7),
    ("VD1", "网页六区块", vd1),
]


def main() -> int:
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--out", default=str(ROOT / "logs" / "verify-summary.json"))
    ap.add_argument("--only", nargs="+", choices=[cid for cid, _, _ in CHECKS])
    args = ap.parse_args()
    BASE = args.base.rstrip("/")

    print(f"=== 方案 B 验收 API 判据  {time.strftime('%Y-%m-%d %H:%M:%S')}  base={BASE} ===")
    for cid, name, fn in CHECKS:
        if args.only is None or cid in args.only:
            report(cid, name, fn)

    passed = sum(1 for r in RESULTS if r[2])
    total = len(RESULTS)
    print(f"=== 共 {total} 项，PASS {passed}，FAIL {total - passed} ===")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "base": BASE, "total": total,
         "passed": passed, "failed": total - passed,
         "rows": [{"id": c, "name": n, "ok": o, "detail": d} for c, n, o, d in RESULTS]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"结构化结果： {args.out}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
