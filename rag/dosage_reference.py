"""Direct, cited label dose lookup kept separate from symptom prescribing."""
import re

DOSE_QUERY = re.compile(r"用法用量|剂量|用量|一次吃多少|每天吃多少|一日几次|一天几次")
SOURCE = {
 "doc_id":"manufacturer:neptunus:amoxicillin-capsule", "source":"海王福药产品资料：阿莫西林胶囊",
 "source_url":"https://hwswbik.neptunus.com/static/file/%E6%B5%B7%E7%8E%8B%E7%A6%8F%E8%8D%AF%E4%BA%A7%E5%93%81%E6%83%85%E5%86%B5%E4%BB%8B%E7%BB%8D20241107.pdf",
 "section":"常规成人用法用量", "score":None,
 "text":"阿莫西林胶囊：成人一次0.5g，每6～8小时1次，一日剂量不超过4g。适用于敏感菌所致感染。"
}

def dosage_reference(question):
    if not DOSE_QUERY.search(question):
        return None
    if not re.search(r"阿莫西林(?:胶囊)?", question) or re.search(r"克拉维|舒巴坦|分散|颗粒|混悬|注射", question):
        return None
    age = re.search(r"(\d+)\s*岁", question)
    if any(w in question for w in ("肾功能", "肾病", "透析", "过敏", "老年", "高龄")) or (age and (int(age[1]) < 18 or int(age[1]) >= 65)):
        return "clarify", "这不是可直接套用常规成人剂量的情况。请提供具体年龄、肾功能、过敏史及胶囊规格，并让开方医生或药师核对处方。", []
    answer = ("你问的是阿莫西林胶囊的常规成人说明书用量，以下为资料参考，不是针对个人开具处方。\n"
              "成人用量参考：口服，每次0.5克（500毫克），每6～8小时1次[1]。\n"
              "每日用量：按上述次数换算通常为每日3～4次，即每日1.5～2克，说明书记载的一日剂量上限为4克，上限不是建议服用量[1]。\n"
              "规格换算：若实际包装为0.25克/粒，每次0.5克对应2粒，若为0.5克/粒则对应1粒，务必按实际包装和处方核对[1]。\n"
              "适用范围：本资料针对单方阿莫西林胶囊，不套用于阿莫西林克拉维酸等复方药，也不用于推算儿童或肾功能异常者的剂量。\n"
              "疗程：需根据感染部位、病原和治疗反应由开方医生确定，本条资料没有支持统一疗程，不自动填入固定天数。")
    return "ok", answer, [dict(SOURCE)]
