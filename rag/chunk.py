# -*- coding: utf-8 -*-
"""切块 + 实体标注。切块规则是检索质量的第一道闸门。

三条硬约束：
1. **剂量与禁忌不切断** —— 含剂量/禁忌语义的句子必须整句留在同一个 chunk，
   「每日不超过」「禁用于」被切开会让引用变成危险信息。
2. **512 字 / overlap 64**，按句边界回退，不硬切汉字中间。
3. **FAQ 卡片一块一卡** —— 「问：…／答：…」是原子检索单元，合并会稀释相似度。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from config import CHUNK_OVERLAP, CHUNK_SIZE, DICT_PATH
from rag.product_catalog import PRODUCTS
from rag.condition_catalog import CONDITIONS

SENT_END = "。！？；\n"
# 这些语义必须整句保留
KEEP_WHOLE = re.compile(r"(剂量|用法|每日|每次|每小时|不得超过|不超过|禁忌|禁用|慎用|慎服|"
                        r"不良反应|孕妇|哺乳|儿童|肝肾功能|停药|过量|中毒|过敏)")
DOSE_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|g|ml|mL|片|粒|袋|支|喷|滴|IU|单位|次|小时|天|周|日)")
FAQ_HEAD = re.compile(r"^问[：:]")


# ---------------------------------------------------------------- 词典
def load_entities(path: Path | str = DICT_PATH) -> list[str]:
    p = Path(path)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    if isinstance(data, dict):
        names: list[str] = []
        for v in data.values():
            if isinstance(v, list):
                names.extend(str(x) for x in v)
            elif isinstance(v, str):
                names.append(v)
        data = names
    names = {str(x) for x in data if len(str(x)) >= 2}
    if p == Path(DICT_PATH):
        for row in CONDITIONS:
            names.update((row["name"], *row["aliases"]))
        for row in PRODUCTS:
            names.update((row["brand"], row["drug"], row["ingredient"]))
            for disease, aliases in row["diseases"].items():
                names.update((disease, *aliases))
    return sorted(names, key=lambda name: (-len(name), name))


_ENTITIES: list[str] | None = None


def entities() -> list[str]:
    global _ENTITIES
    if _ENTITIES is None:
        _ENTITIES = load_entities()
    return _ENTITIES


def refresh_entities() -> int:
    global _ENTITIES
    _ENTITIES = load_entities()
    return len(_ENTITIES)


def tag_entities(text: str, limit: int = 16) -> list[str]:
    """最长匹配打标，命中即可（不做重叠消解，payload 过滤只需要「含」）。"""
    hits: list[str] = []
    for name in entities():
        if len(hits) >= limit:
            break
        if name in text and name not in hits:
            hits.append(name)
    return hits


# ---------------------------------------------------------------- 切分
def _sentences(text: str) -> list[str]:
    out, buf = [], ""
    for ch in text:
        buf += ch
        if ch in SENT_END:
            if buf.strip():
                out.append(buf)
            buf = ""
    if buf.strip():
        out.append(buf)
    return out


def _safe_cut(text: str, size: int) -> tuple[str, str]:
    """在 size 附近找一个安全切点：优先句末，其次不在「数字+单位」中间。"""
    if len(text) <= size:
        return text, ""
    window = text[:size]
    for i in range(len(window) - 1, max(0, size - 160), -1):
        if window[i] in "。！？；":
            return text[:i + 1], text[i + 1:]
    for i in range(len(window) - 1, max(0, size - 80), -1):
        if not DOSE_UNIT.match(text[i - 1:i + 4] or ""):
            return text[:i], text[i:]
    return window, text[size:]


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    blocks: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if FAQ_HEAD.match(para) or len(para) <= size // 2:
            blocks.append(para)                      # FAQ / 短段：独立成块
            continue
        buf = ""
        for sent in _sentences(para):
            if len(buf) + len(sent) <= size:
                buf += sent
                continue
            if KEEP_WHOLE.search(sent) and len(buf) + len(sent) <= size + 120:
                buf += sent                          # 剂量/禁忌句：宽容纳入，不切断
                blocks.append(buf.strip())
                buf = sent[-overlap:] if overlap else ""
                continue
            if buf:
                blocks.append(buf.strip())
                buf = (buf[-overlap:] if overlap else "") + sent
            else:
                head, rest = _safe_cut(sent, size)
                blocks.append(head.strip())
                buf = (head[-overlap:] if overlap else "") + rest
            while len(buf) > size:
                head, buf = _safe_cut(buf, size)
                blocks.append(head.strip())
        if buf.strip():
            blocks.append(buf.strip())
    return [b for b in blocks if len(b.strip()) >= 8 and _meaningful(b)]


def _meaningful(block: str) -> bool:
    """去掉 markdown 标记与空白后仍要有实质内容。

    「# 维生素B12」这类纯标题块检索价值为零，还会和同名文件撞 chunk_id。
    """
    return len(re.sub(r"[#\s>\-*]+", "", block)) >= 8


def chunk_id_of(doc_id: str, index: int, text: str, source: str = "") -> int:
    """内容哈希。带上 source 是为了区分不同目录下的同名文件（drug/ vs check/）。"""
    h = hashlib.sha256(f"{source}:{doc_id}:{index}:{text}".encode("utf-8")).hexdigest()[:16]
    return int(h, 16)


def split_and_tag(path: Path | str, size: int = CHUNK_SIZE,
                  overlap: int = CHUNK_OVERLAP) -> list[dict]:
    p = Path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    meta = {"source": p.name, "doc_id": p.stem, "dept": "", "published": "",
            "evidence_level": "指南", "kind": "doc"}
    # 文件头元信息：<!-- dept: 心血管内科 | level: 指南 | published: 2025-03 -->
    head = re.match(r"<!--(.*?)-->", text, re.S)
    if head:
        for part in head.group(1).split("|"):
            if ":" in part:
                k, v = part.split(":", 1)
                k, v = k.strip(), v.strip()
                if k in meta:
                    meta[k] = v
        text = text[head.end():]
    section = ""
    label = next((row for row in PRODUCTS if row["id"] == p.stem), None) if meta["kind"] == "label" else None
    condition = next((row for row in CONDITIONS if row["name"] == p.stem), None) if meta["kind"] == "condition" else None
    chunks: list[dict] = []
    # 按 ## 小节切，保证 section 字段可追溯
    for block in re.split(r"(?m)^(##\s+.*)$", text):
        if not block.strip():
            continue
        if block.startswith("##"):
            section = block.lstrip("# ").strip()
            continue
        for i, body in enumerate(split_text(block, size, overlap)):
            cid = chunk_id_of(meta["doc_id"], len(chunks), body, meta["source"])
            chunks.append({
                "chunk_id": cid, "doc_id": meta["doc_id"], "source": meta["source"],
                "section": section[:60] or meta["doc_id"],
                "published": meta["published"], "evidence_level": meta["evidence_level"],
                "dept": meta["dept"], "kind": "label" if label else "condition" if condition else "faq" if FAQ_HEAD.match(body) else meta["kind"],
                "text": body, "entities": tag_entities(body),
            })
            if label:
                chunks[-1].update(source_url=label["url"], entities=[
                    label["brand"], label["drug"], label["ingredient"], *label["diseases"],
                    *(a for aliases in label["diseases"].values() for a in aliases)])
            if condition:
                chunks[-1].update(source_url=condition["source_url"],
                                  entities=[condition["name"], *condition["aliases"], *condition["symptoms"]])
    return chunks
