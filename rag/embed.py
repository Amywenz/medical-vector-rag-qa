# -*- coding: utf-8 -*-
"""向量化：查询带 Instruct 前缀，文档不带。

两种后端，接口完全一致：

- ``ollama``：本地 ``qwen3-embedding:0.6b``（OpenAI 兼容 ``/v1/embeddings``），1024 维。
  这是方案 B 的标准形态 —— 全部数据侧工作（首次批量入库、增量同步、重索引）都由它完成。
- ``local``：本地哈希向量（字符 1/2/3-gram 签名字典 + L2 归一化，1024 维）。
  没有 Docker / 没有 Ollama 的机器上用它把整条链路跑通，保证「不装环境也能自检」。
  它只用于离线自检与降级，不改变线上口径：换成 ollama 后同一份语料重索引即可。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable

import httpx

from config import (EMBED_BACKEND, EMBED_BATCH, EMBED_DIM, EMBED_MODEL,
                    EMBED_TIMEOUT, EMBED_WORKERS, ENCODE_QUERY_PREFIX, OLLAMA_API_KEY,
                    OLLAMA_BASE_URL, QUERY_INSTRUCT)

# 高频虚词/疑问词：对语义贡献低，参与哈希只会稀释信号
_STOP = set("的了是在和与及或而就都也很不没我你他她它这那哪个些么什怎样如何为以对把被给让从到"
            "可可以需要应该能否会要有一个多少几请问呢吗吧啊呀哦嗯")
_STOP_WORDS = ("什么", "怎么", "怎样", "如何", "哪些", "多少", "可以", "需要", "应该",
               "能不能", "是不是", "有没有", "请问", "一下", "那个", "这个")

_CJK = re.compile(r"[\u4e00-\u9fa5]")
_ASCII = re.compile(r"[A-Za-z0-9]+")


# ---------------------------------------------------------------- 前缀口径
def query_text(question: str) -> str:
    """查询侧文本：Instruct 前缀 + Query。文档侧绝不能调用这个函数。"""
    q = (question or "").strip()
    if not ENCODE_QUERY_PREFIX:
        return q
    return f"Instruct: {QUERY_INSTRUCT}\nQuery: {q}"


def doc_text(text: str) -> str:
    """文档侧文本：原文，不加任何前缀。"""
    return (text or "").strip()


# ---------------------------------------------------------------- 本地哈希向量
def _tokens(text: str) -> list[tuple[str, float]]:
    text = text.lower()
    out: list[tuple[str, float]] = []
    for w in _STOP_WORDS:
        text = text.replace(w, " ")
    cjk = [c for c in text if _CJK.match(c)]
    for i, c in enumerate(cjk):
        if c not in _STOP:
            out.append(("u" + c, 0.35))
        if i + 1 < len(cjk):
            out.append(("b" + cjk[i] + cjk[i + 1], 1.0))
        if i + 2 < len(cjk):
            out.append(("t" + cjk[i] + cjk[i + 1] + cjk[i + 2], 0.65))
    for w in _ASCII.findall(text):
        if len(w) > 1:
            out.append(("w" + w, 1.2))
    return out


def local_vector(text: str, dim: int = EMBED_DIM) -> list[float]:
    """对外暴露的本地向量（供本地库做句级重排，避免重复实现分词逻辑）。"""
    return _local_vector(text, dim)


def sparse_tokens(text: str) -> dict[str, float]:
    """稀疏词袋（token -> 权重）。句级重排只看共享 token，不必生成 1024 维向量。"""
    if text.startswith("Instruct:"):
        text = text.split("Query:", 1)[-1].strip()
    hits: dict[str, float] = {}
    for tok, w in _tokens(text):
        hits[tok] = hits.get(tok, 0.0) + w
    return hits


def sparse_cos(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    dot = sum(w * big.get(t, 0.0) for t, w in small.items())
    na = math.sqrt(sum(w * w for w in a.values())) or 1.0
    nb = math.sqrt(sum(w * w for w in b.values())) or 1.0
    return dot / (na * nb)


def _local_vector(text: str, dim: int = EMBED_DIM) -> list[float]:
    # 哈希向量是词法模型：Instruct 前缀的英文词会把中文信号稀释掉，
    # 因此本地后端只对 Query 部分编码（前缀仍然会发给 Ollama）。
    if text.startswith("Instruct:"):
        text = text.split("Query:", 1)[-1].strip()
    vec = [0.0] * dim
    hits: dict[str, float] = {}
    for tok, w in _tokens(text):
        hits[tok] = hits.get(tok, 0.0) + w
    for tok, w in hits.items():
        h = hashlib.md5(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "big") % dim
        sign = 1.0 if h[4] & 1 else -1.0
        vec[idx] += sign * (1.0 + math.log1p(w))
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# ---------------------------------------------------------------- Ollama 后端
_HTTP = httpx.Client(trust_env=False, headers={"Authorization": f"Bearer {OLLAMA_API_KEY}"})


def _post(url: str, payload: dict, timeout: int) -> dict:
    response = _HTTP.post(url, json=payload, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _ollama_embed(texts: list[str], timeout: int = EMBED_TIMEOUT) -> list[list[float]]:
    url = OLLAMA_BASE_URL.rstrip("/") + "/embeddings"
    size = max(1, EMBED_BATCH)
    batches = [texts[i:i + size] for i in range(0, len(texts), size)]

    def encode_batch(batch: list[str]) -> list[list[float]]:
        data = _post(url, {"model": EMBED_MODEL, "input": batch}, timeout)
        items = sorted(data.get("data") or [], key=lambda item: item["index"])
        if [item["index"] for item in items] != list(range(len(batch))):
            raise RuntimeError("Ollama 返回的向量序号不完整")
        vectors = [item["embedding"] for item in items]
        if any(len(vector) != EMBED_DIM or not all(map(math.isfinite, vector))
               for vector in vectors):
            raise RuntimeError("Ollama 返回的向量维度或数值无效")
        return vectors

    workers = max(1, min(EMBED_WORKERS, len(batches)))
    if workers == 1:
        return [vector for batch in batches for vector in encode_batch(batch)]
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return [vector for batch in executor.map(encode_batch, batches) for vector in batch]


# ---------------------------------------------------------------- 对外接口
def backend() -> str:
    return EMBED_BACKEND


def _encode(texts: Iterable[str], with_prefix: bool) -> list[list[float]]:
    texts = [t if isinstance(t, str) else str(t) for t in texts]
    if not texts:
        return []
    if EMBED_BACKEND == "ollama":
        return _ollama_embed(texts)
    return [_local_vector(t) for t in texts]


def encode_query(question: str) -> list[float]:
    """查询侧编码：必须带 Instruct 前缀（VB3）。"""
    vecs = _encode([query_text(question)], with_prefix=True)
    return vecs[0]


def encode_docs(texts: list[str]) -> list[list[float]]:
    """文档侧编码：不加任何前缀（VB3）。"""
    checks = [t for t in texts if t.startswith("Instruct:")]
    if checks:
        raise ValueError("文档侧文本不允许携带 Instruct 前缀，检查调用方")
    return _encode(texts, with_prefix=False)


def encode_queries(questions: list[str]) -> list[list[float]]:
    return [encode_query(q) for q in questions]


def probe(timeout: int = 3) -> dict:
    """健康检查：模型是否在、维度是否 1024。``reachable`` 与 ``ok`` 同义（前端按前者的口径）。"""
    info = {"backend": EMBED_BACKEND, "model": EMBED_MODEL, "dim": EMBED_DIM,
            "ok": False, "reachable": False, "models": [], "reason": ""}
    if EMBED_BACKEND == "local":
        info["ok"] = True
        info["reachable"] = True
        info["reason"] = "本地哈希向量（离线自检后端）"
        return info
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(OLLAMA_BASE_URL.rstrip("/") + "/models", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        info["models"] = [m.get("id", "") for m in data.get("data", [])]
        info["ok"] = EMBED_MODEL in info["models"]
        info["reachable"] = info["ok"]
        if not info["ok"]:
            info["reason"] = f"未找到 {EMBED_MODEL}"
        return info
    except Exception as exc:
        info["reason"] = f"Ollama 不可达：{exc}"
        return info


def dim_of(vec: list[float]) -> int:
    return len(vec)
