"""Canonical names from the existing corpus aliases; no fuzzy diagnosis mapping."""
import re
from tools.seed_data import DISEASES

NAMES = {row["name"] for row in DISEASES}
ALIAS_CANDIDATES = {}
for row in DISEASES:
    for alias in row.get("alias", "").split():
        ALIAS_CANDIDATES.setdefault(alias, set()).add(row["name"])
AMBIGUOUS = {a: sorted(names) for a, names in ALIAS_CANDIDATES.items() if len(names) > 1 and a not in NAMES}
ALIASES = {a: next(iter(names)) for a, names in ALIAS_CANDIDATES.items() if len(names) == 1}
ALIASES["肾亏"] = "肾虚"

def canonical(name):
    return name if name in NAMES else ALIASES.get(name, name)

def query_entities(question):
    return list(dict.fromkeys(canonical(alias) for alias in sorted(ALIASES, key=len, reverse=True) if alias in question))

def clean_subject(subject):
    subject = re.sub(r"^(?:请问[，, ]*|我|最近|总是|反复|老是|一直|这两天|有些|比较|得了|患了|患有|有点|有|\d+岁)+", "", subject)
    subject = re.sub(r"(?:的时候|以后|之后|了|后)$", "", subject)
    return canonical(subject)
