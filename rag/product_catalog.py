"""Product identities and reviewed Chinese label excerpts used by QA and ingestion."""
import json
import re
import unicodedata
from datetime import date

from config import ROOT


def clean_name(value):
    if not isinstance(value, str):
        raise ValueError("实体名称必须为文字")
    value = unicodedata.normalize("NFC", value).strip()
    if not value or re.search(r"[\x00-\x1f\x7f\ufffd*?？]|锟斤拷|^(?:null|none|nan)$", value, re.I):
        raise ValueError(f"无效实体名称 {value!r}")
    return value


def load_catalog():
    rows = json.loads((ROOT / "resource/product_labels.json").read_text(encoding="utf-8"))
    ids, owners = set(), {}
    for row in rows:
        for field in ("id", "brand", "drug", "ingredient", "manufacturer", "spec", "indication", "precaution", "dept"):
            row[field] = clean_name(row[field])
        if row["id"] in ids or not re.fullmatch(r"HJ?\d{8}", row["id"]):
            raise ValueError(f"重复或无效的批准文号 {row['id']}")
        ids.add(row["id"])
        date.fromisoformat(row["date"])
        if not row["url"].startswith("https://") or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
            raise ValueError(f"缺少说明书来源 {row['id']}")
        if not row["diseases"] or not row["doses"]:
            raise ValueError(f"缺少适应证或用量 {row['id']}")
        cleaned = {}
        for raw, aliases in row["diseases"].items():
            disease = clean_name(raw)
            group = cleaned.setdefault(disease, [])
            for name in [disease, *map(clean_name, aliases)]:
                if owners.setdefault(name, disease) != disease:
                    raise ValueError(f"疾病别名冲突 {name}")
                if name != disease and name not in group:
                    group.append(name)
        row["diseases"] = cleaned
        for band in row["doses"]:
            band["group"] = clean_name(band["group"])
            band["text"] = clean_name(band["text"])
            if band["min_years"] < 0 or (band["max_years"] is not None and band["max_years"] < band["min_years"]):
                raise ValueError(f"年龄范围无效 {row['id']}")
    return rows


PRODUCTS = load_catalog()


def facts(row, bands=None):
    bands = row["doses"] if bands is None else bands
    return [
        ("药品通用名", row["drug"]), ("品牌名称", row["brand"]),
        ("生产企业", row["manufacturer"]), ("规格限定", row["spec"]),
        ("适用范围", row["indication"]), *((b["group"], b["text"]) for b in bands),
        ("注意事项", row["precaution"]), ("说明书版本", row["date"] + "，国药准字" + row["id"]),
    ]


def product_evidence(row):
    evidence = [{"source": f"{row['brand']} · {row['drug']}说明书（{row['date']}）",
                 "source_url": row["url"], "doc_id": row["id"], "published": row["date"],
                 "section": "适应症、用法用量、注意事项及生产企业", "score": None,
                 "evidence_level": "药品说明书",
                 "text": "\n".join(f"{key}：{value}" for key, value in facts(row))}]
    if "brand_url" in row:
        evidence.append({"source": row["brand"] + "企业产品页", "source_url": row["brand_url"],
                         "doc_id": "brand:" + row["id"], "section": "品牌与药品名称", "score": None,
                         "text": row["brand"] + " · " + row["drug"]})
    return evidence


def requested_bands(row, question):
    bands = row["doses"]
    groups = GROUP.findall(question)
    if not groups or re.search(r"各年龄|不同年龄|分龄", question):
        return bands
    # “5岁儿童” denotes one age. The general word 儿童 must not add the
    # doses for older children back into a result narrowed to five years.
    ages = [group for group in groups if group[0].isdigit()]
    if ages:
        groups = ages
    selected = []
    weights = WEIGHT.findall(question)
    weight = float(weights[0]) if len(weights) == 1 else None
    for group in groups:
        if group[0].isdigit():
            age = int(re.match(r"\d+", group)[0])
            if "月" in group:
                age //= 12
            low = high = age
        elif group in {"老年", "老年人", "老人"}:
            low = high = 65
        elif group in {"成人", "成年", "成年人"}:
            low = high = 18
        elif group in {"婴幼儿", "婴儿"}:
            low, high = 0, 2 if group == "婴幼儿" else 0
        else:
            low, high = (12, 17) if group == "青少年" else (0, 17)
        for band in bands:
            if band["senior"] != (low >= 65):
                continue
            if weight is not None and not (band.get("over_kg", 0) < weight <= band.get("max_kg", float("inf"))):
                continue
            end = band["max_years"]
            if band["min_years"] <= high and (end is None or end >= low) and band not in selected:
                selected.append(band)
    return selected


def label_answer(row, question):
    evidence = product_evidence(row)
    lines = []
    for key, value in facts(row, requested_bands(row, question)):
        ref = 2 if key == "品牌名称" and "brand_url" in row else 1
        lines.append(f"{key}：{value}[{ref}]。")
    return "\n".join(lines), evidence


# Only a complete subject plus a label question can select a dose. Extra medicine
# names, concentrations, diagnoses, negation and concomitant drugs stay meaningful.
REQUEST = re.compile(
    r"(?:的|请|查(?:看|询)?|介绍|列出|说明书|分别|推荐|常用|可以|应该|要|需要|适合|"
    r"有(?:哪些|什么)|是什么|是多少|多少|是|哪个|哪家|什么|哪些|哪种|"
    r"用法用量|用药|药品|药物|药名|药|剂量|用量|日量|次数|频次|疗程|规格|"
    r"商品名(?:称)?|品牌(?:名称)?|通用名(?:称)?|生产企业|生产厂家|厂家|生产|"
    r"不同年龄(?:阶段|段)?|各年龄(?:阶段|段)?|分龄|年龄段|人群|每天|每日|一天|一日|一次|"
    r"几次|几片|几天|怎么|如何|服用|口服|吃|用|涂|治疗|作用|功效|用途|日用量|"
    r"和|及|、|，|,|患者|人|[？?。！!\s])+")
GROUP = re.compile(r"成年人?|成人|老年人?|老人|青少年|儿童|婴幼儿|婴儿|孩子|小孩|\d+(?:周岁|岁|个月)")
WEIGHT = re.compile(r"(?:体重)?\s*(\d+(?:\.\d+)?)\s*(?:公斤|千克|kg)", re.I)
LIST_QUESTIONS = {"常见疾病清单", "常见病清单", "常见病有哪些", "常见疾病有哪些", "有哪些常见病", "已收录的常见疾病"}
DOSE_INTENT = re.compile(r"药|服用|说明书|用量|剂量|日量|多少|几片|几次|品牌|厂家|生产企业|怎么吃|怎么涂")


def lookup(question):
    q = question.strip(" ？?。").lower()
    if q in LIST_QUESTIONS:
        return "list", None
    untyped = re.fullmatch(r"(?:我|患有|得了|确诊|患了|成人|老年人|儿童|\d+岁)*糖尿病(.*)", q)
    if untyped and REQUEST.fullmatch(untyped[1]) and DOSE_INTENT.search(untyped[1]):
        return "diabetes_type", None
    # Only identify simple, whole-subject catalogue questions. Never silently
    # reinterpret an unknown formulation, strength or brand as the reviewed one.
    matches = []
    mentioned_product = False
    for row in PRODUCTS:
        product_names = (row["brand"] + row["drug"], row["drug"], row["brand"], row["ingredient"])
        disease_terms = {n for d, aliases in row["diseases"].items() for n in (d, *aliases)}
        # A general question can display an explicitly scoped label example.
        # Keep the broader term out of the graph's synonym table.
        if "功能性便秘" in disease_terms:
            disease_terms.add("便秘")
        if "慢性荨麻疹" in disease_terms:
            disease_terms.add("荨麻疹")
        names = sorted({unicodedata.normalize("NFKC", name).lower()
                        for name in set(product_names) | disease_terms}, key=len, reverse=True)
        for name in names:
            if name not in q:
                continue
            is_product = name in product_names
            mentioned_product |= is_product
            before, after = q.split(name, 1)
            if is_product:
                for term in sorted(product_names + tuple(disease_terms), key=len, reverse=True):
                    before, after = before.replace(term, ""), after.replace(term, "")
                # Parse complete numeric strengths so 15mg cannot match 5mg.
                for strength in row["strength_terms"]:
                    pattern = r"(?<![\d.])" + re.escape(strength) + r"(?![\da-z/%])"
                    before, after = re.sub(pattern, "", before), re.sub(pattern, "", after)
            elif name in {"感冒", "普通感冒", "流感", "流行性感冒"}:
                after = after.removeprefix("发热")
            rest = GROUP.sub("", before + " " + after)
            if GROUP.search(q):
                rest = WEIGHT.sub("", rest)
            rest = re.sub(r"^(?:我|患有|得了|确诊|患了|请问|的|\s)+", "", rest).strip()
            if rest and not REQUEST.fullmatch(rest):
                continue
            if not is_product and rest and not DOSE_INTENT.search(rest):
                continue
            matches.append(row)
            break
    if len(matches) == 1:
        return "card", matches[0]
    if matches or (mentioned_product and DOSE_INTENT.search(q)):
        return "clarify", None
    return "", None


def catalog_answer(question):
    mode, row = lookup(question)
    if mode == "card":
        answer, evidence = label_answer(row, question)
        return "ok", answer, evidence, [row["brand"], row["drug"]]
    if mode == "list":
        from collections import defaultdict
        rows = json.loads((ROOT / 'resource/common_conditions.json').read_text(encoding='utf-8'))
        groups = defaultdict(list)
        for condition in rows:
            groups[condition['department']].append(condition['name'])
        evidence = [{'source': '常见疾病与症状目录', 'doc_id': 'common_conditions',
                     'section': '规范名称与来源索引', 'score': None,
                     'text': f"本批新增100项，目录共{len(rows)}项。已核验产品说明书覆盖14种疾病，其余具体产品资料待核验。" + '、'.join(r['name'] for r in rows)}]
        lines = [f"当前清单共{len(rows)}项，包含疾病与症状[1]。"]
        lines.append("本批在已有146项目录基础上新增100项，腹泻与小腿抽筋继续保留[1]。")
        lines.extend(f"{dept}：{'、'.join(names)}[1]。" for dept, names in groups.items())
        lines.append('已核验产品说明书的覆盖范围为14种疾病，其余条目的品牌、生产企业和数值用量待对应产品核验[1]。')
        return 'ok', '\n'.join(lines), evidence, []
    if mode == "clarify":
        return "clarify", "请核对包装上的完整药名、品牌、剂型和规格，并说明想查的适应证。涉及合用药、基础疾病或个人调量时，请由医生或药师核对。", [], []
    if mode == "diabetes_type":
        return "clarify", "请先说明已确诊的糖尿病分型（如1型、2型或妊娠期糖尿病），以及想查哪种药品的说明书。各分型的用药方案不同。", [], ["糖尿病"]
    return None
