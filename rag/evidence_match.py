"""Require evidence about the asked subject, not merely a close embedding."""
import re
from rag.question_parts import topic_of, question_intent
from rag.terminology import canonical, clean_subject

SECTION_HINTS = {
    "治疗": ("治疗", "就医", "处理", "护理", "建议"),
    "用药": ("用药", "药物", "治疗"),
    "检查": ("检查", "诊断", "确诊"),
    "预防": ("预防",),
    "症状": ("症状", "表现"),
    "原因": ("原因", "病因", "诱因"),
}

def asked_subject(question):
    topic = topic_of(question)
    if not topic:
        match = re.match(r"^(?:请问[，, ]*)?(.+?)(?:可不可以|能不能|是否可以|可以|能否|可否|能)(?:入药|当药|吃|喝|服用|用)", question)
        topic = match[1] if match else ""
    return topic.removeprefix("我").strip("，,、？? ")

def title_of(payload):
    # Corpus FAQ file names have a category prefix, e.g. 疾病__感冒.
    return (payload.get("doc_id") or "").split("__")[-1]

def select_evidence(question, entities, hits):
    subject = clean_subject(asked_subject(question))
    entities = list(dict.fromkeys(canonical(e) for e in entities))
    intent = question_intent(question)
    relation = bool(re.search(r"入药|当药|一起|同服|合用|相互作用", question))
    selected = []
    for hit in hits:
        p = hit.payload or {}
        title = canonical(title_of(p))
        # A known alias may occur in a FAQ's original question, but an arbitrary
        # occurrence in body text doesn't establish this document's subject.
        faq_question = p.get("text", "").split("答：", 1)[0] if "问：" in p.get("text", "") else ""
        if subject:
            same = title == subject
            if not same and subject in entities:
                same = title == subject
        else:
            same = bool(entities) and title in entities
        if not same:
            continue
        if relation:
            # Descriptions of one medicine cannot establish a relation or indication.
            if not faq_question or not any(w in faq_question for w in ("入药", "当药", "一起", "合用", "同服", "相互作用")):
                continue
            if len(entities) > 1 and not all(e in faq_question for e in entities):
                continue
        hints = SECTION_HINTS.get(intent)
        section = p.get("section", "")
        if hints and not any(w in section or w in faq_question for w in hints):
            continue
        selected.append(hit)
    direct = [h for h in selected if (h.payload or {}).get("doc_id") == subject]
    return direct or selected, subject
