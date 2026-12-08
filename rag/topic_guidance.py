"""Evidence-backed explanations for broad terms requiring syndrome clarification."""
import re

def topic_guidance(question, intent):
    if intent != "用药" or not re.search(r"肾亏|肾虚|肾阴虚|肾阳虚", question):
        return None
    facts = ("‘肾亏’通常指中医所说的‘肾虚’，包含肾阴虚、肾阳虚等不同证型，用药应先辨证，不能仅凭这两个字选同一种补药[1]。\n"
             "用药方向：肾阴虚和肾阳虚的调治方向不同，应在中医师指导下选择，不能互相套用[2]。\n"
             "药物举例：医师辨证为肾阴虚时可能考虑六味地黄丸等滋阴药，辨证为肾阳虚时可能考虑金匮肾气丸、右归丸等温补药，这些是分型后的示例，不是让你自行选用[1]。\n"
             "辨证线索：怕热、口干咽燥与畏寒肢冷等表现可供医师辨证参考，不能单凭一项症状确定证型[2]。")
    followup = ("为了继续回答‘你适合哪种药’，请补充：年龄，主要不舒服是什么、持续多久，有没有怕冷或怕热、口干、夜尿等表现，以及是否已经由中医师明确诊断。"
                "厂家、品牌、具体剂量和疗程需在明确证型与具体产品后再核对，当前不填入未经核验的数据。")
    evidence = [
        {"source":"中国医药信息查询平台：补肾虚吃什么药（北京中医药大学东方医院医师科普）", "source_url":"https://m.dayi.org.cn/qa/24078",
         "text":"肾虚亦称肾亏，分为肾阳虚、肾阴虚、肾气虚、肾精不足。需医师指导辨证用药。肾阴虚常用六味地黄丸等，肾阳虚常用金匮肾气丸、右归丸等。"},
        {"source":"中华医学会：补肾要因人而异", "source_url":"https://www.cma.org.cn/art/2022/8/22/art_4584_47148.html",
         "text":"补肾先分清肾阴虚、肾阳虚并根据自身情况调补。怕热口干等与畏寒肢冷等可作为辨证线索，用药须在中医师指导下进行，不可盲目补肾。"}
    ]
    for i, e in enumerate(evidence):
        e.update(doc_id=f"guidance:kidney-deficiency:{i}", section="术语、辨证与用药方向", score=None)
    return facts, followup, evidence
