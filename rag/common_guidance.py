"""Data-driven common questions with cited facts and explicit missing context."""
import json
from config import ROOT
from rag.terminology import clean_subject
from rag.question_parts import topic_of
from rag.condition_catalog import guidance_cards, dose_subject

CARDS = json.loads((ROOT / "resource/common_guidance.json").read_text(encoding="utf-8"))
CARDS.extend(guidance_cards())

def common_guidance(question, intent):
    topic = dose_subject(question) or clean_subject(topic_of(question))
    card = next((c for c in CARDS if topic in c["aliases"] or question.strip("？? 。") in c["aliases"]), None)
    if not card:
        return None
    key = intent if intent in card["sections"] else "治疗"
    sections = ["症状", "原因", "治疗", "用药"] if key == "治疗" else [key]
    lines = []
    for section in sections:
        for text, ref in card["sections"].get(section, []):
            lines.append(f"{text}[{ref}]。")
    evidence = [dict(e, doc_id=f"common:{card['name']}:{i}", section="常见问题与处理", score=None)
                for i, e in enumerate(card["sources"])]
    return "\n".join(lines), card["followup"], evidence, card["name"]
