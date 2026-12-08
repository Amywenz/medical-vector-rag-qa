"""Extract an ephemeral fact table from the actual cited answer, not all retrieved text."""
import re
from config import SAFETY_NOTE
from rag.llm import normalize_citations

CATEGORIES = (
    ("规格限定", r"^规格限定："),
    ("成人用量", r"^成人(?:用量参考|：)"),
    ("高龄用药", r"^老年人："),
    ("分龄用量", r"^[^：]{0,24}(?:岁|儿童|青少年|婴幼儿)[^：]{0,18}："),
    ("适用范围", r"^适用范围："),
    ("说明书版本", r"^说明书版本："),
    ("年龄说明", r"^年龄说明："),
    ("高龄用药", r"^高龄用药："),
    ("服法", r"^服法："),
    ("品牌名称", r"^品牌名称："),
    ("生产企业", r"^生产企业："),
    ("药品通用名", r"^药品通用名："),
    ("剂型", r"^剂型："),
    ("疗程与使用时长", r"^疗程与使用时长："),
    ("注意事项", r"注意事项|过敏|胃溃疡|肾脏疾病|禁忌|禁用|慎用"),
    ("合用提醒", r"合用|同时服用|相互作用"),
    ("使用原则", r"使用原则|剂量|用法|剂型|医嘱使用"),
    ("药品成分", r"成分"),
    ("作用类别", r"作用类别|属于"),
    ("主要用途", r"用途|用于|缓解|退热"),
)

def build_info_table(answer, evidence, status):
    result = {"temporary": True, "title": "关键信息临时表", "rows": []}
    if status != "ok":
        return result
    body = normalize_citations(answer.replace(SAFETY_NOTE, ""))
    seen = set()
    for sentence in re.split(r"(?<=[。！？；])|\n", body):
        refs = sorted({int(n) for n in re.findall(r"\[(\d+)\]", sentence) if 1 <= int(n) <= len(evidence)})
        fact = re.sub(r"\[\d+\]", "", sentence).strip()
        if not refs or not fact or fact in seen:
            continue
        seen.add(fact)
        label = next((name for name, pattern in CATEGORIES if re.search(pattern, fact)), "关键信息")
        result["rows"].append({"field": label, "value": fact, "evidence_numbers": refs,
                               "sources": [evidence[n-1].get("source", "") for n in refs]})
        if len(result["rows"]) >= 24:
            break
    return result
