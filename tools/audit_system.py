"""Reproducible structural audit; clinical correctness requires source review."""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from config import ROOT
from tools.seed_data import DISEASES
from rag.relations import _index

def audit():
    names, adjacency = _index()
    edges = {json.dumps(e,ensure_ascii=False,sort_keys=True) for rows in adjacency.values() for e in rows}
    unique = [json.loads(e) for e in edges]
    allowed = {"has_symptom":("disease","symptom"), "has_drug":("disease","drug"),
               "has_check":("disease","check"), "has_complication":("disease","disease"),
               "has_department":("disease","department"), "interacts_with":("drug","drug")}
    wrong = [e for e in unique if (e["head"]["type"],e["tail"]["type"]) != allowed[e["relation"]]]
    missing = [{"name":r["name"], "field":key} for r in DISEASES for key in ("name","dept","symptoms","drugs","checks") if not r.get(key)]
    aliases = defaultdict(set)
    for r in DISEASES:
        for alias in r["alias"].split(): aliases[alias].add(r["name"])
    conflicts = {alias:sorted(values) for alias,values in aliases.items() if len(values)>1 or (alias in {r["name"] for r in DISEASES} and values != {alias})}
    corrupt, malformed, total = [], [], 0
    for p in (ROOT/"data/corpus").rglob("*.md"):
        total += 1
        text = p.read_text(encoding="utf-8",errors="strict")
        if "\ufffd" in text or re.search(r"[\x00-\x08]",text): corrupt.append(str(p.relative_to(ROOT)))
        if re.search(r"建议到(?:"+"|".join(re.escape(r["name"]) for r in DISEASES)+r")就诊",text): malformed.append(str(p.relative_to(ROOT)))
    duplicates = {k:v for k,v in Counter(r["name"] for r in DISEASES).items() if v>1}
    return {"architecture":"B uses vector RAG. relations.py is an auxiliary in-memory graph, not the main answer engine.",
      "diseases":len(DISEASES), "typed_nodes":len(adjacency),"unique_edges":len(unique),
      "duplicate_disease_names":duplicates, "isolated_graph_nodes":[list(n) for n,rows in adjacency.items() if not rows],
      "wrong_typed_edge_directions":wrong, "missing_required_seed_fields":missing,
      "source_alias_conflicts":conflicts, "alias_resolution":"Exact standard names take precedence; ambiguous aliases are retained for review.",
      "corpus_files":total,"corrupt_encoding_files":corrupt,"legacy_bad_department_faq_files":malformed,
      "limits":["Edge direction is checked against the declared relation schema, not a universal symptom-to-drug direction.","No orphan graph nodes does not mean every possible medical question has coverage.","Clinical validity, duplicate aliases across languages, and live vector consistency require additional review."]}

if __name__ == "__main__":
    report = audit()
    (ROOT/"evidence/system-structure-audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k not in ("source_alias_conflicts","legacy_bad_department_faq_files")},ensure_ascii=False,indent=2))
    print("legacy_bad_department_faq_files",len(report["legacy_bad_department_faq_files"]))
    print("source_alias_conflicts",len(report["source_alias_conflicts"]))
