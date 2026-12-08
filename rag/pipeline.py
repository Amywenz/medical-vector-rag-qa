# -*- coding: utf-8 -*-
"""RAG 编排：embed → search → (兜底判定) → llm → verify → 结构化响应。

五种 ``status`` 与触发条件（VB10）：

| status      | 触发条件                                        | 是否调用大模型 |
|-------------|-------------------------------------------------|----------------|
| ``empty``   | 无命中，或 top1 相似度低于 RAG_MIN_SCORE          | 否（不编造）    |
| ``safety``  | 问句命中高风险词（胸痛/孕妇/儿童/中毒…）           | 否              |
| ``clarify`` | 问句过于笼统、无实体，或引用覆盖校验不通过         | 部分            |
| ``api_error`` | 在线生成抛异常（断网 / 密钥错 / 超时）           | 是（失败）      |
| ``ok``      | 证据充分 + 引用覆盖校验通过                       | 是              |

``timings`` 固定五段：embed / search / llm / verify / total（B-V2）。
"""
from __future__ import annotations

import json
import time

from config import (CONF_THRESHOLD, HIGH_RISK_WORDS, RAG_MIN_SCORE, RAG_TOP_K,
                    RAG_TOP_N, SAFETY_NOTE, VAGUE_WORDS)
from rag import embed, llm
from rag.chunk import entities as dict_entities
from rag.drug_labels import BRAND_NAMES, purpose_subject, verified_purpose
from rag.meta import get_meta
from rag.question_parts import question_intent, split_questions, topic_of
from rag.relations import find_relations
from rag.store import get_store
from rag.triage_guides import GUIDES
from rag.medication_advice import medication_card
from rag.product_catalog import catalog_answer, lookup
from rag.dosage_reference import dosage_reference
from rag.evidence_match import select_evidence
from rag.terminology import query_entities, clean_subject, AMBIGUOUS
from rag.topic_guidance import topic_guidance
from rag.common_guidance import common_guidance
from rag.query_normalize import normalize_question

from log_utils import log_event

FALLBACKS = {
    "empty": "未查询到相关信息：知识库中没有与该问题直接相关的可引用资料。为避免误导，系统不做猜测。"
             "建议补充疾病名、药品名或症状后再问，或直接咨询医师。",
    "clarify": "您的问题还不够具体，无法定位到明确的疾病、药品或症状。请补充具体病名或药名，"
               "例如「风热感冒吃什么药」「阿莫西林有什么副作用」。",
    "safety": "您描述的情况可能属于需要紧急处理的情形（如胸痛、呼吸困难、意识改变、孕妇或儿童急症等），"
              "本系统不提供此类情况的用药建议。请立即前往医院急诊或拨打 120，由医师面诊评估。",
    "api_error": "生成服务暂时不可用（网络或接口异常）。为避免编造，本次不返回答案。"
                 "请稍后重试，或先查看检索到的证据片段。",
    "low_conf": "检索到的资料与问题关联度较低，无法给出可靠答案。请换一种问法，或补充更具体的疾病/药品名称。",
}


class Timer:
    """分段计时：``with t.step("embed"): ...``，结果落在 ``t.timings``。"""

    def __init__(self) -> None:
        self.timings: dict[str, float] = {}
        self._t0 = time.perf_counter()
        self._cur: str | None = None
        self._cur_t0 = 0.0

    def step(self, name: str):
        timer = self

        class _Ctx:
            def __enter__(self):
                timer._cur, timer._cur_t0 = name, time.perf_counter()
                return timer

            def __exit__(self, *exc):
                timer.timings[name] = (time.perf_counter() - timer._cur_t0) * 1000
                timer._cur = None
                return False

        return _Ctx()

    # 契约：无论走哪个兜底分支，五段都必须存在（未执行的段落记 0）
    SEGMENTS = ("embed", "search", "llm", "verify")

    def dump(self) -> dict:
        out = {k: round(self.timings.get(k, 0.0), 2) for k in self.SEGMENTS}
        out["total"] = round((time.perf_counter() - self._t0) * 1000, 2)
        return out


def match_entities(question: str, limit: int = 6) -> list[str]:
    """词典最长匹配（疾病 / 药品 / 症状 / 检查 / 别名）。"""
    q = question or ""
    hits: list[str] = []
    for name in dict_entities():
        if len(hits) >= limit:
            break
        if name in q and not any(name in h for h in hits):
            hits.append(name)
    return list(dict.fromkeys(hits + query_entities(q)))[:limit]


def is_high_risk(question: str) -> tuple[bool, list[str]]:
    q = question or ""
    hit = [w for w in HIGH_RISK_WORDS if w in q]
    return bool(hit), hit


def is_vague(question: str, ents: list[str]) -> tuple[bool, str]:
    """只把「明确指代不明」判为需澄清；站外问题交给相似度阈值判 empty。

    早前用「无实体且长度 ≤6」一刀切，会把「明天会下雨吗」也算成澄清，
    语义上它属于「查不到」而不是「你没说清楚」。
    """
    q = (question or "").strip()
    if len(q) <= 3:
        return True, "too_short"
    if not ents and any(w in q for w in VAGUE_WORDS):
        return True, "vague_reference"
    return False, ""


def _evidence(hits: list) -> list[dict]:
    out = []
    for h in hits:
        p = h.payload or {}
        out.append({"chunk_id": h.id, "score": round(float(h.score), 4),
                    **({"source_url": p["source_url"]} if "source_url" in p else {}),
                    "source": p.get("source", ""), "section": p.get("section", ""),
                    "doc_id": p.get("doc_id", ""), "dept": p.get("dept", ""),
                    "published": p.get("published", ""),
                    "evidence_level": p.get("evidence_level", ""),
                    "entities": p.get("entities", [])[:8],
                    "text": p.get("text", "")})
    return out


def _result(status: str, answer: str, timings: dict, **kw) -> dict:
    citation_body = kw.pop("citation_body", None)
    body = {"status": status, "answer": answer, "timings": timings,
            "evidence": kw.pop("evidence", []), "entities": kw.pop("entities", []),
            "retrieval_mode": kw.pop("retrieval_mode", ""),
            "backend": {"embed": embed.backend(), "llm": llm.backend()},
            "note": SAFETY_NOTE}
    body.update(kw)
    # 任何状态都要带安全提示（包括 safety 本身），这是 VB11 的硬判据
    if SAFETY_NOTE not in body["answer"]:
        body["answer"] = answer + "\n\n" + SAFETY_NOTE
    if status == "ok":
        cit_ok, cit_detail = llm.citation_coverage_ok(
            body["answer"] if citation_body is None else citation_body, len(body["evidence"]))
        body["citation"] = {"ok": cit_ok, "applicable": True, **cit_detail}
    else:
        # 拒答类响应没有事实句，引用契约不适用；标 applicable=false 而不是 ok=false，
        # 避免把「按规则不回答」误读成「引用校验失败」。
        body["citation"] = {"ok": True, "applicable": False, "citations": [],
                            "n": len(body["evidence"]),
                            "reason": f"{status}_no_fact_sentences"}
    from rag.info_table import build_info_table
    body["info_table"] = build_info_table(body["answer"], body["evidence"], status)
    from rag.answer_tables import medication_tables
    body["medication_tables"] = medication_tables(body["answer"], body["evidence"], status)
    return body


def rag_answer(question: str, session_id: str = "") -> dict:
    original = (question or "").strip()
    question, query_edits = normalize_question(llm.redact(original))
    t = Timer()
    risky_raw, raw_words = is_high_risk(original)
    risky, risk_words = is_high_risk(question)
    risky = risky or risky_raw
    risk_words = list(dict.fromkeys(raw_words + risk_words))
    # An explicit label lookup can quote pediatric labeling. Personal emergencies
    # and every other risk term keep their original priority, even in mixed queries.
    reference_only = (risky and set(risk_words) <= {"儿童", "婴儿"}
                      and any(w in question for w in ("说明书", "用量", "剂量", "分龄"))
                      and lookup(question)[0] == "card")
    if risky and not reference_only:
        res = _result("safety", FALLBACKS["safety"], t.dump(), entities=match_entities(question),
                      risk_words=risk_words)
    else:
        parts = split_questions(question)
        if len(parts) > 1:
            res = _answer_parts(parts, t)
        else:
            res = _answer_single(question)
    res["query_understanding"] = {
        "original": llm.redact(original), "normalized": llm.redact(question),
        "changed": question != original, "replacements": query_edits,
        "intent": question_intent(question), "note": "口语规范化用于检索，不代表诊断"}
    _log(original, res, session_id)
    return res


def _answer_parts(parts: list[tuple[str, str]], timer: Timer) -> dict:
    sections, cited, evidence, entities, subquestions = [], [], [], [], []
    timings = dict.fromkeys(Timer.SEGMENTS, 0.0)
    for number, (question, intent) in enumerate(parts, 1):
        try:
            result = _answer_single(question)
        except Exception as exc:
            log_event("pipeline", "error", f"子问题处理失败：{type(exc).__name__}")
            result = _result("api_error", FALLBACKS["api_error"], Timer().dump())
        offset = len(evidence)
        body = result["answer"].removesuffix("\n\n" + SAFETY_NOTE).strip()
        if result["status"] == "ok":
            body = llm.CITE.sub(lambda match: f"[{offset + int(match[1])}]", body)
            cited.append(body)
        evidence.extend(result["evidence"])
        entities.extend(result["entities"])
        for key in timings:
            timings[key] += result["timings"][key]
        sections.append(f"{number}）{question}\n{body}")
        subquestions.append({"question": question, "intent": intent, "status": result["status"],
                             "answer": body, "evidence_numbers": list(range(offset + 1, len(evidence) + 1))})
    statuses = {part["status"] for part in subquestions}
    status = next(s for s in ("ok", "api_error", "clarify", "empty") if s in statuses)
    timings = {key: round(value, 2) for key, value in timings.items()}
    timings["total"] = timer.dump()["total"]
    return _result(status, "\n\n".join(sections), timings, evidence=evidence,
                   entities=list(dict.fromkeys(entities)), retrieval_mode="multi_question",
                   citation_body="\n".join(cited), subquestions=subquestions,
                   partial=status == "ok" and statuses != {"ok"})


def _answer_single(question: str) -> dict:
    t = Timer()
    if not question:
        return _result("clarify", FALLBACKS["clarify"], t.dump())
    intent = question_intent(question)
    catalog = catalog_answer(question)
    if catalog:
        status, answer, evidence, entities = catalog
        return _result(status, answer, t.dump(), evidence=evidence, entities=entities,
                       retrieval_mode="product_catalog")
    if clean_subject(topic_of(question)) in AMBIGUOUS:
        return _result("clarify", "请补充患者年龄、主要症状和已明确的诊断，再核对适用的资料和药品；不能仅凭这个名称直接套用成人或儿童的用药方案。",
                       t.dump(), clarify_reason="ambiguous_age_related_alias")
    common = common_guidance(question, intent)
    if common:
        facts, followup, evidence, name = common
        return _result("ok", facts + "\n\n" + followup, t.dump(), evidence=evidence,
                       entities=[name], retrieval_mode="common_guidance", citation_body=facts)
    guidance = topic_guidance(question, intent)
    if guidance:
        facts, followup, evidence = guidance
        return _result("ok", facts + "\n\n" + followup, t.dump(), evidence=evidence,
                       entities=["肾虚"], retrieval_mode="topic_guidance", needs_clarification=True,
                       citation_body=facts)
    dosage = dosage_reference(question)
    if dosage:
        status, answer, evidence = dosage
        cited = "\n".join(line for line in answer.splitlines() if "[1]" in line)
        return _result(status, answer, t.dump(), evidence=evidence, entities=["阿莫西林"],
                       retrieval_mode="dosage_reference", citation_body=cited if status == "ok" else None)
    card = medication_card(question, intent)
    if card:
        status, answer, evidence, entities = card
        return _result(status, answer, t.dump(), evidence=evidence, entities=entities,
                       retrieval_mode="medication_card")
    topic = clean_subject(topic_of(question).strip("，,、 "))
    guide = GUIDES.get((topic, intent))
    if guide:
        answer, section, (source, url), text = guide
        return _result("ok", answer, t.dump(), entities=[topic], retrieval_mode="verified_guide",
                       evidence=[{"doc_id": f"guide:{topic}:{intent}", "section": section,
                                  "source": source, "source_url": url, "text": text, "score": None}])
    subject = purpose_subject(question)
    if subject:
        label = verified_purpose(subject)
        if label:
            answer, evidence = label
            entities = [subject, "布洛芬"] if subject in BRAND_NAMES else ["布洛芬"]
            res = _result("ok", answer, t.dump(), entities=entities,
                          retrieval_mode="drug_label", evidence=evidence)
            return res
        matches = find_relations(subject)
        if any(item["entity"]["type"] == "drug" for item in matches):
            res = _result("empty", "当前知识库没有该药品用途的已核验说明书。请核对包装上的通用名和剂型，或咨询药师。",
                          t.dump(), entities=[subject], empty_reason="unverified_drug_label")
            return res
        if not matches and subject not in dict_entities():
            res = _result("clarify", "无法确认你指的是哪种产品。请提供包装上的药品通用名和剂型。",
                          t.dump(), clarify_reason="unknown_product")
            return res

    store = get_store()

    ents: list[str] = []
    ents = match_entities(question)
    related = [entity for entity in query_entities(question) if entity not in question]
    embedding_input = llm.redact(question + ("（" + "、".join(related) + "）" if related else ""))
    try:
        with t.step("embed"):
            dense = embed.encode_query(embedding_input)
        with t.step("search"):
            hits, mode = store.hybrid_search(dense, ents, max(RAG_TOP_K * 4, 40), question)
    except Exception as exc:
        log_event("pipeline", "error", f"检索服务失败：{type(exc).__name__}")
        return _result("api_error", "检索服务暂时不可用，请稍后重试。", t.dump(),
                       error_type=type(exc).__name__, failure_stage="retrieval")

    matched, asked_topic = select_evidence(question, ents, hits)
    top = matched[:RAG_TOP_N]
    best = float(top[0].score) if top else 0.0
    # 问「阿莫西林」时，「阿莫西林克拉维酸钾」的说明书也会因字面包含而排到前面。
    # 命中实体的文档优先，避免答成另一种药（稳定排序，同组内仍按相似度）。
    if ents:
        entset = set(ents)
        top.sort(key=lambda h: 0 if (h.payload or {}).get("doc_id") in entset else 1)

    # 3) 过于笼统（指代词 / 太短）：先请求澄清，这比「查不到」对用户更有用
    #    必须在相似度阈值之前判断，「那个东西能不能吃」不该被当成站外问题。
    vague, vague_reason = is_vague(question, ents)
    if vague:
        res = _result("clarify", FALLBACKS["clarify"], t.dump(), entities=ents,
                      retrieval_mode=mode, clarify_reason=vague_reason)
        return res

    if hits and not matched:
        topic_note = f"‘{asked_topic}’" if asked_topic else "你提问的对象"
        return _result("empty", f"当前知识库没有能直接回答{topic_note}这一问题的证据。检索到的相近词条不属于同一对象或不支持所问关系，因此不据此推荐药物。",
                       t.dump(), entities=ents, retrieval_mode="evidence_mismatch",
                       empty_reason="subject_or_intent_mismatch", asked_subject=asked_topic)

    # 2) 空结果 / 低相似度：不编造
    #    没有命中任何医学实体的问句要过更高的线，否则「python 怎么读取 csv」这类
    #    站外问题也会因为几个通用词而被硬答成医学答案。
    floor = RAG_MIN_SCORE if ents else RAG_MIN_SCORE * 1.8
    if not hits or best < floor:
        res = _result("empty", FALLBACKS["empty"], t.dump(), entities=ents,
                      retrieval_mode=mode, top_score=round(best, 4),
                      threshold=round(floor, 4),
                      empty_reason="no_hit" if not hits else "below_threshold")
        return res

    # 3) 生成：异常一律 api_error，绝不返回半成品
    with t.step("llm"):
        try:
            answer = llm.generate(question, top)
        except Exception as exc:
            log_event("pipeline", "error", f"llm 失败：{type(exc).__name__}")
            res = _result("api_error", FALLBACKS["api_error"], t.dump(), entities=ents,
                          retrieval_mode=mode, evidence=_evidence(top),
                          error_type=type(exc).__name__)
            return res

    # 4) 引用覆盖校验：不过就重试一次，仍不过则转澄清
    generation_source = llm.backend()
    with t.step("verify"):
        ok, detail = llm.citation_coverage_ok(answer, len(top))
        if not ok:
            log_event("pipeline", "warn", f"引用覆盖不足：{json.dumps(detail, ensure_ascii=False)[:120]}")
            answer = llm.compose_extractive(question, top)
            generation_source = "extractive_fallback"
            ok2, detail = llm.citation_coverage_ok(answer, len(top))
            if not ok2:
                res = _result("clarify", FALLBACKS["clarify"], t.dump(), entities=ents,
                              retrieval_mode=mode, evidence=_evidence(top),
                              citation_fail=detail)
                return res

    res = _result("ok", answer, t.dump(), entities=ents, retrieval_mode=mode,
                  generation_source=generation_source,
                  evidence=_evidence(top), top_score=round(best, 4),
                  timings_embed_search=round(t.timings.get("embed", 0) + t.timings.get("search", 0), 2))
    return res


def _log(question: str, res: dict, session_id: str) -> None:
    try:
        get_meta().log_qa(
            question_hash=llm.qhash(question), status=res["status"],
            evidence=res.get("evidence", []), timings=res.get("timings", {}),
            question_len=len(question), redacted_question=llm.redact(question))
    except Exception as exc:                     # 日志失败不能影响问答
        log_event("pipeline", "warn", f"写日志失败：{exc}")
    log_event("query", "info",
              f"status={res['status']} total={res['timings'].get('total')}ms "
              f"mode={res.get('retrieval_mode')} ents={'/'.join(res.get('entities', [])) or '-'}")


def regression(cases: list[dict] | None = None) -> dict:
    """演示用例回归：逐条比对 status，返回通过率。"""
    cases = cases or [
        {"q": "风热感冒吃什么药", "expect": "ok"},
        {"q": "感冒需要做什么检查", "expect": "ok"},
        {"q": "怎么预防感冒", "expect": "ok"},
        {"q": "阿莫西林有什么副作用", "expect": "ok"},
        {"q": "量子纠缠怎么影响股票", "expect": "empty"},
        {"q": "那个东西能不能吃", "expect": "clarify"},
        {"q": "孕妇胸闷气短怎么办", "expect": "safety"},
    ]
    rows, passed = [], 0
    for c in cases:
        r = rag_answer(c["q"])
        good = r["status"] == c["expect"]
        passed += 1 if good else 0
        rows.append({"question": c["q"], "expect": c["expect"], "got": r["status"],
                     "ok": good, "total_ms": r["timings"].get("total"),
                     "citations": r.get("citation", {}).get("citations", [])})
    out = {"total": len(cases), "passed": passed,
           "rate": round(passed / len(cases), 4) if cases else 0.0,
           "at": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": rows}
    get_meta().meta_set("last_regression", out)
    return out
