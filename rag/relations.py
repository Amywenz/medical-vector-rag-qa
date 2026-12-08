"""Queryable relations from the same seed records used to generate the RAG corpus."""
from collections import defaultdict
from functools import cache

from tools.seed_data import DISEASES, INTERACTIONS
from rag.product_catalog import PRODUCTS, clean_name
from rag.condition_catalog import CONDITIONS

Node = tuple[str, str]
FIELDS = (
    ("symptoms", "has_symptom", "symptom", "常见症状"),
    ("drugs", "has_drug", "drug", "常用药物"),
    ("checks", "has_check", "check", "需要做的检查"),
    ("complications", "has_complication", "disease", "可能并发症"),
)

# Only confirmed synonyms are merged. A broad diagnosis (e.g. 贫血) can
# coexist with a more specific seed (缺铁性贫血).
DISEASE_SYNONYMS = {"甲亢": "甲状腺功能亢进", "泌尿系感染": "尿路感染", "盆腔炎": "盆腔炎性疾病"}
DISEASE_SYNONYMS["低血糖"] = "低血糖症"
EDGE_TYPES = {
    **{rel: ("disease", kind) for _, rel, kind, _ in FIELDS},
    "has_department": ("disease", "department"), "interacts_with": ("drug", "drug"),
    "has_labeled_product": ("disease", "product"), "contains_ingredient": ("product", "drug"),
    "manufactured_by": ("product", "manufacturer"),
    "symptom_related_to": ("symptom", "symptom"),
    "symptom_department": ("symptom", "department"),
}


def _entity(node: Node) -> dict:
    kind, name = node
    return {"id": f"{kind}:{name}", "type": kind, "name": name}


@cache
def _index():
    names: dict[str, set[Node]] = defaultdict(set)
    edges: dict[Node, list[dict]] = defaultdict(list)
    seen: set[tuple] = set()

    def link(head: Node, relation: str, tail: Node, source: str, section: str):
        if (head[0], tail[0]) != EDGE_TYPES[relation]:
            raise ValueError(f"关系方向或类型错误 {head} {relation} {tail}")
        head = head[0], clean_name(head[1])
        tail = tail[0], clean_name(tail[1])
        if tail[0] == "disease":
            tail = "disease", DISEASE_SYNONYMS.get(tail[1], tail[1])
        key = (head, relation, tail)
        if key in seen:
            return
        seen.add(key)
        edge = {"head": _entity(head), "relation": relation, "tail": _entity(tail),
                "source": source, "section": section}
        for node in {head, tail}:
            names[node[1]].add(node)
            edges[node].append(edge)

    disease_names = {d["name"] for d in DISEASES}
    disease_names.update(d for row in DISEASES for d in row["complications"] if d not in DISEASE_SYNONYMS)
    for row in DISEASES:
        name = row["name"]
        node = ("disease", name)
        names[name].add(node)
        for alias in row["alias"].split():
            if alias not in disease_names or alias == name:
                names[alias].add(node)
        if row.get("dept"):
            link(node, "has_department", ("department", row["dept"]), f"disease/{name}.md", "就诊科室")
        for field, relation, kind, section in FIELDS:
            for target in row[field]:
                link(node, relation, (kind, target), f"disease/{name}.md", section)

    for row in PRODUCTS:
        product = ("product", row["id"])
        for name in (row["brand"], row["drug"], row["brand"] + row["drug"]):
            names[name].add(product)
        for disease, aliases in row["diseases"].items():
            node = ("disease", disease)
            for alias in aliases:
                names[alias].add(node)
            link(node, "has_labeled_product", product, row["url"], "适应症")
        link(product, "contains_ingredient", ("drug", row["ingredient"]), row["url"], "成份")
        link(product, "manufactured_by", ("manufacturer", row["manufacturer"]), row["url"], "生产企业")

    for first, second, _, _ in INTERACTIONS:
        head, tail = sorted((("drug", first), ("drug", second)))
        link(head, "interacts_with", tail, f"interaction/{first}与{second}.md", "相互作用")
    for row in CONDITIONS:
        node = (row["kind"], row["name"])
        names[row["name"]].add(node)
        for alias in row["aliases"]:
            names[alias].add(node)
        relation = "has_department" if row["kind"] == "disease" else "symptom_department"
        link(node, relation, ("department", row["department"]), row["source_url"], "建议就诊科室")
        relation = "has_symptom" if row["kind"] == "disease" else "symptom_related_to"
        for symptom in row["symptoms"]:
            link(node, relation, ("symptom", symptom), row["source_url"], "相关表现")
    import json
    from config import ROOT
    for row in json.loads((ROOT / 'resource/common_conditions.json').read_text(encoding='utf-8')):
        if row['kind'] != 'symptom':
            continue
        node = ('symptom', row['name'])
        for alias in row['aliases']:
            names[alias].add(node)
        for disease in row.get('related_diseases', []):
            link(('disease', disease), 'has_symptom', node, row['source'], '症状关联，需鉴别病因')
    for alias, canonical_name in DISEASE_SYNONYMS.items():
        node = ("disease", canonical_name)
        if node in edges:
            names[alias].add(node)
    return names, edges


def find_relations(name: str) -> list[dict]:
    names, edges = _index()
    return [{"entity": _entity(node), "relations": edges.get(node, [])}
            for node in sorted(names.get(name.strip(), ()))]
