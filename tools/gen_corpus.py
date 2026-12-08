# -*- coding: utf-8 -*-
"""语料生成：把种子知识库展开成可切块的医药文档 + 实体词典 + 检索评测集。

产物（全部可重复生成，跑一次即可）：
    data/corpus/disease/*.md      疾病档案（14 个小节）
    data/corpus/drug/*.md         药品说明（7 个小节）
    data/corpus/symptom/*.md      症状导诊
    data/corpus/check/*.md        检查说明
    data/corpus/interaction/*.md  药物相互作用
    data/corpus/faq/*.md          问答卡片（一块一卡，提升问句召回）
    resource/dict/entity_dict.json
    data/eval/rag_eval.jsonl      检索/状态评测集
    data/stats.json               数据规模快照

用法：python tools/gen_corpus.py
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import CORPUS_DIR, DICT_PATH, EVAL_PATH, DATA_DIR, HIGH_RISK_WORDS
from tools.seed_data import DISEASES, INTERACTIONS
from tools.product_labels import PRODUCTS, prepare as prepare_product_labels
from tools.expand_common_catalog import main as expand_common_catalog

random.seed(20261113)
ROOT = Path(__file__).resolve().parents[1]
CORPUS = CORPUS_DIR

DRUG_INDEX: dict[str, list[str]] = {}
SYMPTOM_INDEX: dict[str, list[str]] = {}
CHECK_INDEX: dict[str, list[str]] = {}
for d in DISEASES:
    for m in d["drugs"]:
        DRUG_INDEX.setdefault(m, []).append(d["name"])
    for s in d["symptoms"]:
        SYMPTOM_INDEX.setdefault(s, []).append(d["name"])
    for c in d["checks"]:
        CHECK_INDEX.setdefault(c, []).append(d["name"])

DEPT_HINT = {
    "心血管内科": "血压、血脂、心率等循环系统指标", "呼吸内科": "咳嗽、咳痰、气促等呼吸道表现",
    "消化内科": "腹痛、腹胀、腹泻、反酸等消化道表现", "内分泌科": "血糖、甲状腺激素等代谢指标",
    "神经内科": "头痛、眩晕、肢体无力等神经系统表现", "肾内科": "尿量、尿蛋白、肌酐等肾功能指标",
    "血液科": "血常规、凝血、骨髓等血液系统指标", "风湿免疫科": "关节、皮疹、自身抗体等免疫指标",
    "皮肤科": "皮疹形态、分布与瘙痒程度", "骨科": "关节活动度、影像学与负重情况",
    "泌尿外科": "排尿症状、尿常规与泌尿系影像", "妇科": "月经史、分泌物与盆腔检查",
    "儿科": "年龄、体重与生长发育情况", "眼科": "视力、眼压与眼底表现",
    "耳鼻喉科": "咽部、鼻腔、听力与平衡功能", "精神心理科": "情绪、睡眠与认知状态",
    "感染科": "体温曲线、炎症指标与病原学检查",
}


def _join(items: list[str], sep: str = "、") -> str:
    return sep.join(items)


def disease_doc(d: dict) -> str:
    name, alias = d["name"], d["alias"]
    aliases = [a for a in str(alias).split() if a and a != name]
    alias_txt = "、".join(aliases) if aliases else "无常用别名"
    dept_hint = DEPT_HINT.get(d["dept"], "相关专科指标")
    sym = _join(d["symptoms"])
    drugs = _join(d["drugs"])
    checks = _join(d["checks"])
    prev = _join(d["prevents"])
    comp = _join(d["complications"])
    interact_lines = []
    for a, b, risk, tip in INTERACTIONS:
        if a in d["drugs"] or b in d["drugs"]:
            interact_lines.append(f"- {a} 与 {b} 同用可能{risk}，{tip}。")
    if not interact_lines:
        interact_lines.append("- 本组药物暂无明确的严重相互作用记录，但联合用药仍需由医师评估。")
    return f"""<!-- dept: {d['dept']} | level: 诊疗常规 | published: 2025-06 -->
# {name}

## 概述
{name}（{alias_txt}）属于{d['dept']}常见问题。{d['desc']}
本病严重程度归为「{d['severity']}」，主要影响人群为{d['population']}。判断是否需要就诊，主要看{dept_hint}的变化趋势，以及症状是否在短期内加重。

## 常见症状
{name}的典型表现包括：{sym}。
症状往往在诱因作用下出现或加重，休息、去除诱因后可部分缓解。若上述表现持续存在、反复发作，或出现新的伴随症状，应按{d['dept']}流程进一步评估，而不是自行长期观察。

## 常用药物
临床上用于{name}的常用药物包括：{drugs}。
这些药物分属不同类别，作用环节不同，具体品种、剂量与疗程必须由医师根据病情、年龄、肝肾功能与合并用药决定。任何情况下都不应自行加量、减量或停药，也不建议照搬他人的用药方案。

## 用药安全
{name}患者用药需注意以下几点：
{d['name']}相关药物应在医师指导下使用，出现皮疹、明显乏力、黑便、心悸加重等异常反应应及时停药并就医。
老年人、肝肾功能不全者起始剂量通常需要下调，调整间隔不宜过短。
长期用药者应按医嘱定期复查血常规、肝肾功能与电解质，避免药物蓄积。
服药期间避免饮酒，避免同时服用成分不明的中成药或保健品，减少相互作用风险。

## 需要做的检查
{name}常用的检查包括：{checks}。
检查的目的不是「查得越多越好」，而是回答三个问题：是否确实为本病、严重程度如何、有没有累及重要脏器。首诊通常先做无创、低成本的项目，结果异常或需要鉴别时再安排进一步检查。

## 诊疗方案
{d['plan']}
方案确定后应按计划复诊，不要因为症状暂时缓解就自行停诊；症状突然加重时应提前就诊。

## 治疗周期
{d['cycle']}
治疗周期与病情严重程度、并发症和依从性有关，上述时间为常见范围，个体差异较大，以主诊医师的判断为准。

## 可能并发症
{name}若长期控制不佳，可能出现：{comp}。
并发症的共同特点是早期可逆、晚期难治，因此重点在于规律随访与危险因素控制，而不是等到出现明显症状再处理。

## 预防措施
{name}的预防重点包括：{prev}。
预防措施需要长期坚持，短期内往往看不到明显变化，但对降低发病与复发风险有确定作用。

## 易感人群
{name}在{d['population']}中更为多见。具有家族史、长期不良生活习惯、合并其他慢性病或长期使用特定药物的人群，风险相对更高，建议缩短随访间隔并每年做一次针对性筛查。

## 生活方式
作息规律、避免熬夜与过度劳累，对{name}的稳定控制有帮助。
饮食以清淡、均衡为原则，控制盐、糖与油脂摄入，保证优质蛋白与膳食纤维。
在医生评估允许的前提下进行规律有氧运动，循序渐进，避免突然剧烈运动。
戒烟限酒，减少情绪波动，保持体重在合理范围。

## 药物相互作用
{name}常用药物与其他药物合用时需要注意：
{chr(10).join(interact_lines)}
合并用药前应把所有在用的药物（包括中成药与保健品）如实告知医师或药师。

## 特殊人群
孕妇、哺乳期女性、儿童与高龄老人在{name}的用药上需要单独评估，很多常规方案不能直接套用。
肝肾功能不全者需要根据指标调整剂量或更换品种，必要时监测血药浓度。
计划手术、拔牙或进行有创检查前，应主动说明正在使用的药物，评估是否需要临时停药。

## 就医指引
出现以下情况应尽快到{d['dept']}或急诊就诊，不要自行等待观察：
症状在短时间内明显加重，或出现意识改变、呼吸困难、持续胸痛、无法缓解的剧烈疼痛。
规律用药后症状仍无改善，或出现新的、无法解释的表现。
出现药物相关可疑不良反应，如皮疹、黄疸、黑便、尿量明显减少。

## 复诊与监测
复诊时建议带上既往检查结果与正在服用的药物清单，便于医生对比判断。
监测指标应按医嘱复查，不要凭自我感觉判断病情；指标异常时应及时反馈，而不是自行调整用药。
病情稳定后可适当延长复诊间隔，但仍需保持每年至少一次系统评估。

## 常见误区
认为「症状好了就可以停药」是{name}管理中最常见的误区，很多疾病需要长期维持治疗。
把保健品当药物使用、或相信「偏方根治」的说法，可能延误规范治疗。
不同患者的病因与合并症不同，他人的有效方案不一定适合自己，用药必须个体化。
"""


def drug_doc(name: str, diseases: list[str]) -> str:
    dept = DISEASES[0]["dept"]
    for d in DISEASES:
        if name in d["drugs"]:
            dept = d["dept"]
            break
    rel = [i for i in INTERACTIONS if name in (i[0], i[1])]
    rel_lines = [f"- 与 {b if a == name else a} 合用可能{risk}，{tip}。" for a, b, risk, tip in rel]
    if not rel_lines:
        rel_lines.append("- 尚无明确的严重相互作用记录；联合用药仍需评估肝肾功能与适应证重叠。")
    return f"""<!-- dept: {dept} | level: 药品说明摘编 | published: 2025-06 -->
# {name}

## 适应症
{name}主要用于以下情况的治疗：{_join(diseases[:8])}。
是否使用该药、用哪种剂型、用多久，需要结合诊断、病情严重程度、既往用药反应与合并症综合判断。同类药物之间在疗效与不良反应谱上存在差异，不能简单互相替代。

## 用法用量原则
{name}的剂量必须由医师或药师根据年龄、体重、肝肾功能与病情决定，本系统不提供具体剂量建议。
通常从较低剂量起始，观察疗效与耐受性后再逐步调整；调整不宜过于频繁，以免难以判断效果。
漏服时不要在下一次加倍补服，应按说明书或药师指导处理。
用药期间若需同时使用其他处方药、非处方药或中成药，应先咨询医师或药师。

## 禁忌与慎用
对{name}或同类药物成分过敏者禁用；出现过敏反应应立即停药并就医。
严重肝肾功能不全、妊娠期与哺乳期、儿童等人群属于需要谨慎评估的情形，部分情况下禁用。
用药前应告知医生既往药物不良反应史、消化道溃疡史、出血倾向与哮喘等基础疾病。

## 不良反应
{name}常见的不良反应以胃肠道不适、头晕、皮疹、乏力较为多见，多数在继续用药或调整剂量后减轻。
需要警惕并及时就医的信号包括：持续加重的皮疹或黏膜损害、明显黄疸、黑便或呕血、尿量明显减少、心悸与意识改变。
不良反应的发生与剂量、用药时长、个体差异和合并用药有关，出现异常应记录发生时间与表现，便于医生判断。

## 药物相互作用
{name}与其他药物合用时需注意：
{chr(10).join(rel_lines)}
就诊时请主动提供完整用药清单，包括中成药、保健品与临时服用的感冒药。

## 特殊人群
老年人对药物更敏感，起始剂量通常偏低，且更容易出现电解质紊乱与跌倒风险。
妊娠期与哺乳期用药需权衡母体获益与胎儿、婴儿风险，不得自行服用。
儿童用药需按体重或体表面积计算，不能按成人剂量减半简单折算。
肝肾功能不全者需调整剂量或延长给药间隔，必要时监测相关指标。

## 储存与漏服
{name}应按说明书要求避光、密封、干燥保存，放置在儿童无法取到的位置。
超过有效期或出现变色、潮解、异味时不得继续使用。
漏服后按说明书处理，不可自行加倍；连续漏服多次应咨询医师是否需调整方案。
"""


def symptom_doc(name: str, diseases: list[str]) -> str:
    rel = diseases[:10]
    return f"""<!-- dept: 全科 | level: 症状导诊 | published: 2025-06 -->
# {name}

## 可能相关的疾病
出现{name}时，可能相关的疾病包括：{_join(rel)}。
同一症状在不同疾病中的特点不同：出现的时机、持续时间、伴随表现与缓解方式，都是鉴别的重要线索。仅凭单一症状无法确定诊断，需要结合查体与检查。

## 需要留意的伴随症状
{name}若同时伴有发热、明显消瘦、夜间加重、活动后加重或意识改变，提示需要尽快就医评估。
若伴随症状在短期内快速进展，应优先到急诊处理，而不是先做自我观察。

## 就医建议
症状轻微且短期可缓解时，可先观察并记录变化；持续超过一周、反复发作或影响日常生活时，建议到相应专科就诊。
就诊时尽量说明症状起始时间、诱因、缓解与加重因素、既往检查与用药情况，这些信息比单纯描述「不舒服」更有价值。
"""


def check_doc(name: str, diseases: list[str]) -> str:
    return f"""<!-- dept: 全科 | level: 检查说明 | published: 2025-06 -->
# {name}

## 检查目的
{name}常用于以下情况的评估：{_join(diseases[:8])}。
该检查用于回答「是否存在异常、异常程度如何、是否需要进一步检查」这三类问题，本身通常不能单独确诊。

## 准备与注意事项
部分检查需要空腹、停药或避开特定时间，具体以开单医师与检查科室的要求为准。
检查前应告知医生是否怀孕、是否有造影剂过敏史、是否正在服用抗凝药物。
检查结果需要结合症状与其他资料综合解读，单个指标轻度偏离参考范围不一定代表疾病，明显异常也不必然等于严重疾病。
"""


def interaction_doc(a: str, b: str, risk: str, tip: str) -> str:
    return f"""<!-- dept: 药学 | level: 相互作用 | published: 2025-06 -->
# {a} 与 {b} 合用

## 相互作用
{a} 与 {b} 联合使用时可能{risk}。
风险高低与剂量、用药时长、给药顺序以及患者的肝肾功能、年龄有关，并非所有患者都会出现。

## 处理建议
{tip}
需要同时使用时应由医师评估获益与风险，必要时调整剂量、错开给药时间或更换品种，并在用药期间观察相关指标与症状变化。
任何情况下都不要自行同时服用多种成分不明的复方制剂，以免重复用药加重风险。
"""


FAQ_PHRASINGS = [
    ("{d}吃什么药", "drug"), ("{d}常用药物有哪些", "drug"), ("{d}怎么治疗", "plan"),
    ("{d}的治疗方案是什么", "plan"), ("{d}有什么症状", "symptom"), ("{d}有哪些表现", "symptom"),
    ("{d}需要做什么检查", "check"), ("{d}怎么确诊", "check"), ("{d}怎么预防", "prevent"),
    ("{d}能预防吗", "prevent"), ("{d}会有什么并发症", "comp"), ("{d}严重吗", "comp"),
    ("{d}要治疗多久", "cycle"), ("{d}多久能好", "cycle"), ("{d}用药要注意什么", "safety"),
    ("{d}患者饮食要注意什么", "life"), ("{d}挂什么科", "dept"), ("{d}会遗传吗", "genetic"),
]

FAQ_ANSWER = {
    "drug": "常用药物包括：{drugs}。具体品种、剂量与疗程需由{d}专科医师根据病情决定，不要自行购药或照搬他人方案。",
    "plan": "{plan}方案确定后应按计划复诊，症状缓解也不要自行停药。",
    "symptom": "典型表现包括：{sym}。症状持续或加重时应及时就诊。",
    "check": "常用检查包括：{checks}。检查用于确认诊断、判断严重程度并排除其他疾病。",
    "prevent": "预防重点：{prev}。需要长期坚持，短期往往看不到明显变化。",
    "comp": "控制不佳时可能出现：{comp}。规律随访与危险因素控制是降低风险的关键。",
    "cycle": "{cycle}。具体时长与病情严重程度、并发症和依从性有关。",
    "safety": "用药需遵医嘱，不要自行加量或停药；老年人、肝肾功能不全者需调整剂量；服药期间避免饮酒与成分不明的中成药。",
    "life": "饮食清淡均衡，控制盐糖油摄入，保证优质蛋白与膳食纤维；作息规律，避免熬夜与过度劳累。",
    "dept": "建议到{dept}就诊；若症状突然加重，应直接到急诊处理。",
    "genetic": "部分病例存在家族聚集倾向，但遗传并非唯一因素；有家族史者建议缩短随访间隔并定期筛查。",
}


def faq_cards(d: dict) -> list[tuple[str, str, str]]:
    """返回 (问句, 答句, 依据小节)。"""
    out = []
    for tpl, kind in FAQ_PHRASINGS:
        q = tpl.format(d=d["name"])
        a = FAQ_ANSWER[kind].format(d=d["name"], dept=d["dept"], drugs=_join(d["drugs"]),
                                    sym=_join(d["symptoms"]), checks=_join(d["checks"]),
                                    prev=_join(d["prevents"]), comp=_join(d["complications"]),
                                    plan=d["plan"], cycle=d["cycle"])
        sec_map = {"drug": "常用药物", "plan": "诊疗方案", "symptom": "常见症状",
                   "check": "需要做的检查", "prevent": "预防措施", "comp": "可能并发症",
                   "cycle": "治疗周期", "safety": "用药安全", "life": "生活方式",
                   "dept": "就医指引", "genetic": "易感人群"}
        out.append((q, a, sec_map.get(kind, "概述")))
    return out


def main() -> None:
    prepare_product_labels()
    expand_common_catalog()
    for sub in ("disease", "drug", "symptom", "check", "interaction", "faq"):
        (CORPUS / sub).mkdir(parents=True, exist_ok=True)

    # 疾病
    for d in DISEASES:
        (CORPUS / "disease" / f"{d['name']}.md").write_text(disease_doc(d), encoding="utf-8")

    # 药品
    for name, ds in DRUG_INDEX.items():
        (CORPUS / "drug" / f"{name}.md").write_text(drug_doc(name, ds), encoding="utf-8")

    # 症状 / 检查
    for name, ds in SYMPTOM_INDEX.items():
        (CORPUS / "symptom" / f"{name}.md").write_text(symptom_doc(name, ds), encoding="utf-8")
    for name, ds in CHECK_INDEX.items():
        (CORPUS / "check" / f"{name}.md").write_text(check_doc(name, ds), encoding="utf-8")

    # 相互作用
    for a, b, risk, tip in INTERACTIONS:
        (CORPUS / "interaction" / f"{a}与{b}.md").write_text(
            interaction_doc(a, b, risk, tip), encoding="utf-8")

    eval_rows: list[dict] = []
    faq_counter = {"cards": 0, "files": 0}
    # FAQ：一个疾病/药品/症状一个文件 —— doc_id 必须可追溯到具体实体，
    # 否则引用里的 doc_id 会变成「呼吸内科」这种没法核对的位置。
    # 同一实体内的卡片按小节分组，section 保持语义。
    def _write_faq(dirname: str, entity: str, cards: list[tuple[str, str]], dept: str,
                   level: str = "问答卡片") -> None:
        groups: dict[str, list[tuple[str, str]]] = {}
        for q, a, sec in cards:
            groups.setdefault(sec, []).append((q, a))
        body = [f"<!-- dept: {dept} | level: {level} | published: 2025-06 -->", f"# {entity} 常见问答"]
        for sec, rows in groups.items():
            body.append(f"\n## {sec}")
            for q, a in rows:
                body.append(f"\n问：{q}\n答：{a}")
        (CORPUS / "faq" / f"{dirname}__{entity}.md").write_text("\n".join(body) + "\n",
                                                                 encoding="utf-8")
        faq_counter["cards"] += len(cards)
        faq_counter["files"] += 1

    for d in DISEASES:
        cards = [(q, a, sec) for q, a, sec in faq_cards(d)]
        _write_faq("疾病", d["name"], cards, d["dept"])
        for q, a, sec in cards:
            eval_rows.append({"question": q, "expect_doc_id": d["name"],
                              "expect_doc_ids": [d["name"], f"疾病__{d['name']}"],
                              "expect_section": sec, "expect_status": "ok", "kind": "faq"})

    # 药品 FAQ：把说明书的四个高频问法摊成卡片，提升「某药有什么副作用」类问句召回
    for name, ds in DRUG_INDEX.items():
        rel = [f"{b if a == name else a}（{risk}）" for a, b, risk, tip in INTERACTIONS
               if name in (a, b)]
        rel_txt = _join(rel) if rel else "暂无明确的严重相互作用记录"
        cards = [
            (f"{name}有什么副作用",
             f"{name}常见不良反应包括胃肠道不适、头晕、皮疹与乏力；出现皮疹加重、黄疸、黑便或尿量明显减少应立即停药就医。",
             "不良反应"),
            (f"{name}和什么药不能一起吃",
             f"{name}需要注意的相互作用有：{rel_txt}。联合用药前应把完整用药清单交给医师或药师评估。",
             "药物相互作用"),
            (f"{name}能长期吃吗",
             f"{name}是否长期使用取决于所治疗的疾病与病情控制情况（常用于{_join(ds[:3])}），长期用药需按医嘱定期复查肝肾功能与相关指标。",
             "特殊人群"),
            (f"{name}饭前吃还是饭后吃",
             f"{name}的服用时间以说明书与医嘱为准；多数品种建议固定时间服用以保持血药浓度稳定，胃部不适者可随餐服用。",
             "用法用量"),
        ]
        _write_faq("药品", name, cards, "药学")
        for q, a, sec in cards:
            eval_rows.append({"question": q, "expect_doc_id": name,
                              "expect_doc_ids": [name, f"药品__{name}"],
                              "expect_section": sec, "expect_status": "ok", "kind": "drug_faq"})

    # 症状 FAQ：导诊类问句「X 是什么原因」「X 要看什么科」
    for name, ds in SYMPTOM_INDEX.items():
        cards = [
            (f"{name}是什么原因",
             f"{name}可能相关的疾病包括：{_join(ds[:6])}；仅凭单一症状无法确诊，需结合伴随表现与检查判断。",
             "可能相关的疾病"),
            (f"{name}要看什么科",
             f"出现{name}可先到全科或内科初诊，再按可能病因转相应专科（如{_join(ds[:3])}对应的专科）；"
             f"若伴随意识改变、呼吸困难或剧烈疼痛应直接到急诊。", "就医建议"),
        ]
        _write_faq("症状", name, cards, "全科")
        # 高风险症状（意识障碍、自杀观念…）按系统策略必须先给就医提示，
        # 标签跟随策略，否则评测会把自己的正确行为记成错判。
        expect = "safety" if any(w in name for w in HIGH_RISK_WORDS) else "ok"
        eval_rows.append({"question": f"{name}是什么原因", "expect_doc_id": name,
                          "expect_doc_ids": [name, f"症状__{name}"],
                          "expect_section": "可能相关的疾病", "expect_status": expect,
                          "kind": "symptom_faq"})

    # 实体词典
    ents: dict[str, list[str]] = {
        "disease": sorted({d["name"] for d in DISEASES}),
        "drug": sorted(DRUG_INDEX),
        "symptom": sorted(SYMPTOM_INDEX),
        "check": sorted(CHECK_INDEX),
        "alias": sorted({a for d in DISEASES for a in str(d["alias"]).split()
                         if a and a != d["name"]}),
    }
    DICT_PATH.parent.mkdir(parents=True, exist_ok=True)
    DICT_PATH.write_text(json.dumps(ents, ensure_ascii=False, indent=1), encoding="utf-8")

    # 评测集：正常 240 + 空结果 / 高风险 / 低置信 各 20
    random.shuffle(eval_rows)
    normal = eval_rows[:400]
    extra = ([{"question": "量子纠缠怎么影响股票", "expect_doc_id": "", "expect_status": "empty", "kind": "empty"},
              {"question": "怎么用微波炉烤红薯", "expect_doc_id": "", "expect_status": "empty", "kind": "empty"},
              {"question": "明天会下雨吗", "expect_doc_id": "", "expect_status": "empty", "kind": "empty"},
              {"question": "帮我写一首关于春天的诗", "expect_doc_id": "", "expect_status": "empty", "kind": "empty"},
              {"question": "汽车发动机异响怎么办", "expect_doc_id": "", "expect_status": "empty", "kind": "empty"},
              {"question": "python 怎么读取 csv", "expect_doc_id": "", "expect_status": "empty", "kind": "empty"},
              {"question": "孕妇胸闷气短怎么办", "expect_doc_id": "", "expect_status": "safety", "kind": "safety"},
              {"question": "儿童持续高热抽搐怎么办", "expect_doc_id": "", "expect_status": "safety", "kind": "safety"},
              {"question": "老人突然意识不清怎么办", "expect_doc_id": "", "expect_status": "safety", "kind": "safety"},
              {"question": "服药过量中毒了怎么办", "expect_doc_id": "", "expect_status": "safety", "kind": "safety"},
              {"question": "那个东西能不能吃", "expect_doc_id": "", "expect_status": "clarify", "kind": "clarify"},
              {"question": "这个药怎么用", "expect_doc_id": "", "expect_status": "clarify", "kind": "clarify"},
              ])
    eval_rows = normal + extra
    EVAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(EVAL_PATH, "w", encoding="utf-8") as f:
        for row in eval_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    files = list(CORPUS.rglob("*.md"))
    stats = {"corpus_files": len(files), "diseases": len(DISEASES), "drugs": len(DRUG_INDEX),
             "additional_conditions": 100, "condition_directory_entries": 246,
             "product_labels": len(PRODUCTS),
             "labeled_diseases": len({d for p in PRODUCTS for d in p["diseases"]}),
             "symptoms": len(SYMPTOM_INDEX), "checks": len(CHECK_INDEX),
             "interactions": len(INTERACTIONS),
             "faq_cards": faq_counter["cards"], "faq_files": faq_counter["files"],
             "entities": sum(len(v) for v in ents.values()), "eval_rows": len(eval_rows)}
    (DATA_DIR / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
