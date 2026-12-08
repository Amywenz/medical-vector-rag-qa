"""Specification-bound OTC reference cards; no extrapolated pediatric doses."""
import re
from rag.drug_labels import verified_purpose

LABEL = {
 "doc_id":"label:fenbid:400mg", "source":"芬必得0.4克说明书（丁香园药品资料收录）",
 "source_url":"https://drugs.dxy.cn/baidu/aspirin/find_drugs.htm?drugId=157458",
 "section":"规格、年龄、用法用量和注意事项", "score":None,
 "text":"芬必得布洛芬缓释胶囊，中美天津史克制药有限公司，每粒0.4克。口服，成人及12岁以上儿童一次1粒，每日两次（早晚各一次）。整粒吞服。止痛不超过5天，解热不超过3天。"
}

def medication_card(question, intent):
    if intent != "用药" or not re.search(r"头痛|牙痛|痛经|肌肉痛|关节痛|发热|发烧|退烧|退热", question):
        return None
    # Missing age and diagnosis are stated rather than treated as confirmation.
    answer, evidence = verified_purpose("芬必得")
    evidence.append(dict(LABEL))
    n = len(evidence)
    age_match = re.search(r"(\d{1,3})\s*岁", question)
    age = int(age_match[1]) if age_match else None
    if age is not None and age < 18:
        text = ("已识别为未成年人用药问题。需要结合年龄、体重、具体剂型及病因核对，不能把成人缓释胶囊方案直接套用。"
                "请补充体重、症状持续时间、体温、过敏史和包装上的药名及规格。")
        return "clarify", text, [], []
    intro = (f"以下是缓解疼痛或发热的单个候选产品资料，适应症依据为对应产品说明书，不能仅凭症状确定病因或认定你适合服用[{n}]。\n")
    # Older adults need individual review; don't advertise the ordinary dose as theirs.
    if age is not None and age >= 65:
        dosing = f"高龄用药：有基础疾病或正在使用其他药物时，应先由医生或药师评估，该说明书未给出可直接套用的老年人专属日剂量[{n}]。"
    else:
        dosing = (f"成人用量参考（仅此0.4克规格）：口服，一次1粒，每日2次，早晚各一次，即每日2粒（0.8克，由规格与次数换算），不得据此换算其他规格[{n}]。")
    tail = (f"\n规格限定：芬必得布洛芬缓释胶囊，每粒0.4克，确认实际包装一致后才能参考本卡用量[{n}]。\n"
            + dosing + "\n"
            f"年龄说明：所引说明书载明成人及12岁以上儿童的用法，未满18岁者需先核对年龄、体重和具体产品，本卡不生成儿童个体化日剂量[{n}]。\n"
            f"服法：整粒吞服，不得咀嚼或吮吸缓释胶囊，最好在餐中或餐后服用[{n}]。")
    return "ok", intro + answer + tail, evidence, ["芬必得", "布洛芬"]
