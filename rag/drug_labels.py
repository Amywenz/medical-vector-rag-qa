"""Verified references for direct drug-purpose questions."""
import re

PURPOSE_QUESTION = re.compile(
    r"^(?:请问\s*[，,：:]?\s*)?(?P<name>.+?)\s*"
    r"(?:有(?:什么|哪些)(?:作用|功效|用途)|主要(?:有什么)?作用(?:是什么)?|"
    r"(?:的)?(?:作用|功效|用途|适应症)是什么|是(?:用来)?(?:干嘛|干什么|治什么)的|治什么(?:病)?|是什么药|是什么品牌|(?:是)?(?:什么|哪家|哪个)(?:公司|厂家|品牌)(?:的)?|疗程(?:是多久)?|(?:要|能|可以)?吃(?:几天|多久)|(?:的)?(?:生产企业|厂家)是什么)"
    r"[？?。！!\s]*$"
)

IBUPROFEN_LABEL = {
    "doc_id": "label:ibuprofen-sustained-release-capsule",
    "source": "布洛芬缓释胶囊说明书（南方科技大学医院公开）",
    "source_url": "https://www.sustech-hospital.cn/UploadFiles/jyzn/2025/3/"
                  "%E5%B8%83%E6%B4%9B%E8%8A%AC%E7%BC%93%E9%87%8A%E8%83%B6%E5%9B%8A"
                  "%E8%AF%B4%E6%98%8E%E4%B9%A6.pdf",
    "section": "适应症与自我用药时限",
    "evidence_level": "药品说明书",
    "score": None,
    "entities": ["布洛芬"],
    "text": "布洛芬缓释胶囊用于缓解轻度至中度疼痛，也可用于普通感冒或流感引起的发热。本品为对症治疗药，自我用药时不宜长期或大量使用，止痛不得超过5天，解热不得超过3天，症状不缓解应咨询医师或药师。",
}
BRAND_REFERENCE = {
    "doc_id": "manufacturer:fenbid-ibuprofen-sustained-release-capsule",
    "source": "赫力昂公开的芬必得布洛芬缓释胶囊产品资料",
    "source_url": "https://www.haleon.com.cn/content/dam/cf-consumer-healthcare/"
                  "bp-haleon/zh_CN/documents/info_2.pdf",
    "section": "品牌、企业与产品名称",
    "score": None,
    "entities": ["芬必得", "布洛芬"],
    "text": "中美天津史克制药有限公司公开的产品资料载明产品为芬必得布洛芬缓释胶囊0.4克（F400）。本条品牌、企业、通用名和剂型的对应关系以该产品为范围。",
}
BRAND_NAMES = {"芬必得", "芬必得布洛芬缓释胶囊", "芬必得缓释胶囊"}
LABEL_NAMES = BRAND_NAMES | {"布洛芬", "布洛芬缓释胶囊"}


def purpose_subject(question: str) -> str | None:
    # Symptom-to-treatment questions must not be parsed as product identities.
    if re.search(r"(?:吃|服用|用)(?:是)?(?:什么|哪种|哪些|啥)药", question):
        return None
    normalized = re.sub(r"[？?。！!\s]", "", question)
    if normalized in LABEL_NAMES:
        return normalized
    match = PURPOSE_QUESTION.fullmatch(question)
    return re.sub(r"\s+", "", match["name"]) if match else None


def verified_purpose(name: str) -> tuple[str, list[dict]] | None:
    if name not in LABEL_NAMES:
        return None
    details = dict(IBUPROFEN_LABEL,
                   doc_id="nhs:ibuprofen-adults", source="NHS：成人布洛芬用药资料",
                   source_url="https://www.nhs.uk/medicines/ibuprofen-for-adults/",
                   section="用途、使用原则与注意事项",
                   text="布洛芬属于非甾体抗炎药，可用于头痛、牙痛、关节和肌肉疼痛以及发热。应按包装或医嘱使用，并采用所需的最小剂量和最短时间。胃溃疡、肾脏疾病、相关药物过敏等情况可能不适合使用。不要与阿司匹林、萘普生等其他非甾体抗炎药同时服用。")
    # Keep the source number stable for branded and generic medicine questions.
    number = 3 if name in BRAND_NAMES else 2
    effects = ("主要用途：布洛芬缓释胶囊可缓解轻度至中度疼痛，也可用于普通感冒或流感引起的发热[1]。\n"
               f"常见疼痛场景：布洛芬可用于头痛、牙痛、关节和肌肉疼痛等[{number}]。\n"
               f"作用类别：布洛芬属于非甾体抗炎药，具有止痛、抗炎和退热作用[{number}]。\n"
               f"使用原则：按实际产品包装或医嘱使用，采用所需的最小剂量和最短时间，具体用法取决于剂型和含量[{number}]。\n"
               f"注意事项：有胃溃疡、肾脏疾病或相关药物过敏史时，先请医生或药师确认是否适合[{number}]。\n"
               f"合用提醒：不要与阿司匹林、萘普生等其他非甾体抗炎药同时服用[{number}]。")
    course = ("疗程与使用时长：该药用于对症治疗，按说明书自我用药时，止痛不得超过5天，退热不得超过3天，症状不缓解应咨询医师或药师[1]。\n")
    if name in BRAND_NAMES:
        answer = ("以下介绍对应已核验的芬必得布洛芬缓释胶囊产品，品牌与产品对应关系以实际包装为准[2]。\n"
                  "品牌名称：芬必得[2]。\n"
                  "生产企业：中美天津史克制药有限公司[2]。\n"
                  "药品通用名：布洛芬缓释胶囊[2]。\n"
                  "剂型：缓释胶囊[2]。\n"
                  "主要成分：布洛芬[1]。\n" + effects + "\n" + course)
        return answer, [dict(IBUPROFEN_LABEL), dict(BRAND_REFERENCE), details]
    return effects + "\n" + course, [dict(IBUPROFEN_LABEL), details]
