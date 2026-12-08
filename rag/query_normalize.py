"""Conservative colloquial normalization; preserves numbers, negation and severity."""
import json
import re
import unicodedata
from config import ROOT

PHRASES = json.loads((ROOT / "resource/colloquial_phrases.json").read_text(encoding="utf-8"))["phrases"]
PATTERN = re.compile("|".join(re.escape(x) for x in sorted(PHRASES, key=len, reverse=True)))
LEADING = re.compile(r"^(?:(?:医生)?(?:你好|您好)|麻烦问一下|我想问一下|想问一下|请问一下|请问)[，,、!！\s]*")

def normalize_question(question):
    text = unicodedata.normalize("NFKC", (question or "").strip())
    edits = []
    def replace(match):
        before, after = match[0], PHRASES[match[0]]
        if before != after:
            edits.append({"from": before, "to": after})
        return after
    text = PATTERN.sub(replace, text)
    text = LEADING.sub("", text)
    text = re.sub(r"(比较|有点|最近)(?:\1)+", r"\1", text)
    text = re.sub(r"[啊呀呗呢]+(?=[?？!！。]*$)", "", text)
    # Only collapse spaces between Chinese characters, keeping dose/unit formatting.
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text).strip()
    return text, edits
