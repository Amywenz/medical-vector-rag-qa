# -*- coding: utf-8 -*-
"""生成链路：证据片段 + 问句 → 带 [n] 引用的答案。

两条后端：
- ``api``  在线 OpenAI 兼容大模型（只做生成，不参与数据加工）。
- ``mock`` 抽取式兜底：从证据片段里挑与问句最相关的句子并标注引用编号。
  它绝不补充片段之外的信息，用于「没有密钥 / 断网」时把引用契约、状态机、
  兜底分支全部跑通；线上部署切回 ``api`` 即可，接口与返回结构完全一致。

两条铁律：
1. 每个事实句必须带有效引用编号，编号不得越界（VB5 / VB10）。
2. 外发内容与日志一律先 ``redact()``，密钥永不进日志（VB11）。
"""
from __future__ import annotations

import hashlib
import re

from config import (LLM_API_KEY, LLM_BASE_URL, LLM_BACKEND, LLM_MODEL,
                    LLM_RETRIES, LLM_TIMEOUT, MAX_TOKENS, SAFETY_NOTE)

from log_utils import log_event

SYSTEM_PROMPT = """你是医药知识问答助手，只依据【证据片段】作答。
1. 每个事实句必须标注引用编号 [1][2]，编号只能来自给定片段。
2. 片段里没有的信息一律不补充、不推断、不编造。
3. 涉及剂量、禁忌、孕妇儿童用药必须原文引用，不得改写。
4. 用简体中文回答，条理清楚，不使用 Markdown 表格。
5. 结尾固定追加：以上仅供参考，不能替代专业诊断，用药需遵医嘱，如症状加重或持续不缓解请及时就医。
"""

# 手机号 / 身份证 / 邮箱 / 银行卡 / 常见密钥前缀
SENSITIVE = [
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[手机号]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[证件号]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[邮箱]"),
    (re.compile(r"(?<!\d)\d{16,19}(?!\d)"), "[卡号]"),
    (re.compile(r"sk-[A-Za-z0-9_\-]{8,}"), "[密钥]"),
]

CITE = re.compile(r"\[(\d{1,3})\]")
SENT_SPLIT = re.compile(r"(?<=[。！？；\n])")
SKIP_SENT = ("仅供参考", "遵医嘱", "及时就医", "证据片段", "以下")

_KEYWORDS_CACHE: dict[str, list[str]] = {}


def redact(text: str) -> str:
    """外发前脱敏：手机号 / 证件号 / 邮箱 / 卡号 / 密钥。"""
    out = text or ""
    for pat, rep in SENSITIVE:
        out = pat.sub(rep, out)
    return out


def contains_sensitive(text: str) -> list[str]:
    return [pat.pattern for pat, _ in SENSITIVE if pat.search(text or "")]


def qhash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 引用校验
def citations_of(answer: str) -> list[int]:
    return [int(x) for x in CITE.findall(answer or "")]


def normalize_citations(text: str) -> str:
    """把「句末句号之后」的引用编号搬回句号之前，便于按句校验。

    模型常见的两种写法 ``…。[1]`` 与 ``…[1]。`` 语义相同，校验不能因此误判。
    """
    return re.sub(r"([。！？；])\s*((?:\[\d{1,3}\])+)", r"\2\1", text or "")


def citation_coverage_ok(answer: str, n_evidence: int) -> tuple[bool, dict]:
    """每个事实句都要有有效引用；编号必须在 1..n 之内。"""
    if not answer or not answer.strip():
        return False, {"reason": "empty_answer"}
    answer = normalize_citations(answer)
    cites = citations_of(answer)
    if not cites:
        return False, {"reason": "no_citation"}
    bad = [c for c in cites if c < 1 or c > n_evidence]
    if bad:
        return False, {"reason": "citation_out_of_range", "bad": bad[:5], "n": n_evidence}
    sentences = [s.strip() for s in SENT_SPLIT.split(answer) if s.strip()]
    missing = []
    for s in sentences:
        if len(s) <= 6 or any(k in s for k in SKIP_SENT):
            continue
        if not CITE.search(s):
            missing.append(s[:30])
    if missing:
        return False, {"reason": "sentence_without_citation", "missing": missing[:3]}
    return True, {"citations": sorted(set(cites)), "n": n_evidence}


# ---------------------------------------------------------------- 在线 API
def _client():
    from openai import OpenAI
    return OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY,
                  timeout=LLM_TIMEOUT, max_retries=LLM_RETRIES)


def _api_generate(question: str, hits: list) -> str:
    if not LLM_API_KEY:
        raise RuntimeError("LLM_API_KEY 未配置")
    blocks = redact("\n".join(
        f"[{i + 1}] {h.payload.get('source', '')} / {h.payload.get('section', '')}\n"
        f"{h.payload.get('text', '')}" for i, h in enumerate(hits)))
    resp = _client().chat.completions.create(
        model=LLM_MODEL, temperature=0.1, max_tokens=MAX_TOKENS,
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": f"【证据片段】\n{blocks}\n\n【问题】{redact(question)}"}])
    return (resp.choices[0].message.content or "").strip()


# ---------------------------------------------------------------- 抽取式兜底
def _keywords(question: str) -> list[str]:
    """从问句里抽关键词：去掉疑问词与虚词，保留 2 字以上片段 + 实体。"""
    q = re.sub(r"[？?。，,！!\s]", "", question or "")
    for w in ("什么", "怎么", "怎样", "如何", "哪些", "多少", "可以", "需要", "应该",
              "能不能", "是不是", "有没有", "请问", "一下", "时候", "情况"):
        q = q.replace(w, " ")
    parts = [p for p in re.split(r"\s+", q) if len(p) >= 2]
    if not parts:
        parts = [q] if q else []
    return parts


def _clean_block(text: str) -> str:
    """去掉 markdown 标题、问句前缀，只留可引用的正文。"""
    lines = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("问："):
            continue
        if line.startswith("答："):
            line = line[2:]
        lines.append(line)
    return "".join(lines)


def _norm_sent(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")


def _too_similar(sent: str, seen: list[str], ratio: float = 0.75) -> bool:
    """近似重复句判定：两条证据来自同名药品的不同剂型时常常整句重复。

    用 3-gram 交集占比近似 Jaccard，够快也够准（阈值 0.75）。
    """
    cur = _norm_sent(sent)
    if not cur:
        return True
    grams = {cur[i:i + 3] for i in range(max(0, len(cur) - 2))}
    for prev in seen:
        if not prev:
            continue
        pg = {prev[i:i + 3] for i in range(max(0, len(prev) - 2))}
        if grams and pg and len(grams & pg) / len(grams | pg) >= ratio:
            return True
    return False


def compose_extractive(question: str, hits: list, max_sent: int = 5) -> str:
    """抽取式成文：从证据里挑与问句最相关的句子，逐句标注引用编号。

    这个函数同时承担两个职责：
    - ``mock`` 后端的正文生成（无密钥 / 断网时仍能验证引用契约）；
    - ``api`` 后端引用校验失败后的兜底重写（保证不编造且句句有引用）。
    """
    kws = _keywords(question)
    lines: list[str] = []
    seen: list[str] = []
    for i, h in enumerate(hits, start=1):
        text = _clean_block(h.payload.get("text") or "")
        sents = [s.strip() for s in re.split(r"(?<=[。！？；])", text) if len(s.strip()) >= 8]
        # Generated corpus FAQs sometimes put the disease name in the department
        # slot (e.g. 建议到感冒就诊). Do not repeat that malformed sentence.
        title = (h.payload.get("doc_id") or "").split("__")[-1]
        sents = [s for s in sents if not (title and f"建议到{title}就诊" in s)]
        if not sents:
            continue
        scored = sorted(sents, key=lambda s: -sum(s.count(k) for k in kws))[:2]
        for sent in scored:
            if _too_similar(sent, seen):
                continue
            if not sent.endswith(("。", "！", "？", "；")):
                sent += "。"
            lines.append(f"{sent}[{i}]")
            seen.append(_norm_sent(sent))
        if len(lines) >= max_sent:
            break
    if not lines:
        return ""
    return "\n".join(lines[:max_sent])


def _mock_generate(question: str, hits: list) -> str:
    body = compose_extractive(question, hits)
    if not body:
        return ""
    return body + "\n\n" + SAFETY_NOTE


# ---------------------------------------------------------------- 对外接口
def backend() -> str:
    return LLM_BACKEND


def generate(question: str, hits: list) -> str:
    """返回答案正文。异常向上抛，由 pipeline 转成 ``status=api_error``。"""
    if LLM_BACKEND == "mock":
        return _mock_generate(question, hits)
    try:
        return _api_generate(question, hits)
    except Exception as exc:
        log_event("llm", "error", f"在线生成失败：{type(exc).__name__}")
        if LLM_BACKEND == "auto":
            return _mock_generate(question, hits)
        raise


def probe(timeout: int = 3) -> dict:
    """密钥是否配置、服务是否可达（不打印密钥本身）。"""
    info = {"backend": LLM_BACKEND, "base_url": LLM_BASE_URL, "model": LLM_MODEL,
            "configured": bool(LLM_API_KEY), "reachable": False, "reason": ""}
    if LLM_BACKEND == "mock":
        info["reachable"] = True
        info["reason"] = "抽取式兜底后端（未配置密钥时默认）"
        return info
    if not LLM_API_KEY:
        info["reason"] = "LLM_API_KEY 未配置"
        return info
    try:
        import urllib.request
        req = urllib.request.Request(LLM_BASE_URL.rstrip("/") + "/models",
                                     headers={"Authorization": f"Bearer {LLM_API_KEY}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            info["reachable"] = r.status == 200
    except Exception as exc:
        info["reason"] = f"{type(exc).__name__}"
    return info
