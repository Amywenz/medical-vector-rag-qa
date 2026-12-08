"""Inspect the queryable graph and the corpus built from reviewed product labels."""
from collections import Counter
import json

from config import DICT_PATH
from rag.chunk import split_and_tag
from rag.product_catalog import PRODUCTS, clean_name
from rag.relations import DISEASE_SYNONYMS, EDGE_TYPES, _index, find_relations
from tools.product_labels import ARCHIVE, CORPUS, verify_pdf


def audit():
    names, adjacency = _index()
    nodes = {node for group in names.values() for node in group}
    issues = []
    keys = Counter()
    for node in nodes:
        clean_name(node[1])
        if not adjacency.get(node):
            issues.append(f"孤立节点 {node}")
        for edge in adjacency.get(node, []):
            head, tail, rel = edge["head"], edge["tail"], edge["relation"]
            if node != (head["type"], head["name"]):
                continue
            keys[head["id"], rel, tail["id"]] += 1
            if EDGE_TYPES.get(rel) != (head["type"], tail["type"]):
                issues.append(f"方向错误 {edge}")
    issues.extend(f"重复边 {key}" for key, count in keys.items() if count > 1)
    for alias, disease in DISEASE_SYNONYMS.items():
        if ("disease", alias) in nodes or ("disease", disease) not in names.get(alias, set()):
            issues.append(f"同义疾病未归并 {alias}")
    for symptom in json.loads(DICT_PATH.read_text(encoding="utf-8"))["symptom"]:
        if not any(e["relation"] == "has_symptom" for e in adjacency.get(("symptom", symptom), [])):
            issues.append(f"未连接症状 {symptom}")
    covered = set()
    for row in PRODUCTS:
        verify_pdf(row, (ARCHIVE / (row["id"] + ".pdf")).read_bytes())
        chunks = split_and_tag(CORPUS / (row["id"] + ".md"))
        if len(chunks) != 1 or chunks[0].get("source_url") != row["url"]:
            issues.append(f"说明书证据不完整 {row['id']}")
        for disease, aliases in row["diseases"].items():
            covered.add(disease)
            for term in [disease, *aliases]:
                matches = find_relations(term)
                if not any(e["relation"] == "has_labeled_product" and e["head"]["name"] == disease
                           and e["tail"]["name"] == row["id"] for m in matches for e in m["relations"]):
                    issues.append(f"缺少说明书关系 {term} {row['id']}")
    return {"nodes": len(nodes), "edges": len(keys), "covered_diseases": len(covered),
            "product_labels": len(PRODUCTS), "issues": issues}


if __name__ == "__main__":
    result = audit()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(bool(result["issues"]))
