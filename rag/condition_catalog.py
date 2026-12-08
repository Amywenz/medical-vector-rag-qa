"""Source-backed additions shared by retrieval, answers, and graph relations."""
import json
import re

from config import ROOT
from rag.product_catalog import clean_name


def load_conditions():
    rows = json.loads((ROOT/'resource/additional_conditions.json').read_text(encoding='utf-8'))
    seen = set()
    for row in rows:
        for name in [row['name'], *row['aliases']]:
            clean_name(name)
            if name in seen:
                raise ValueError('新增名称或别名重复 '+name)
            seen.add(name)
        if not row['symptoms'] or not row['source_url'].startswith('https://www.nhs.uk/'):
            raise ValueError('新增条目缺少症状或有效来源 '+row['name'])
    return rows


CONDITIONS = load_conditions()


def guidance_cards():
    cards = []
    for row in CONDITIONS:
        cards.append(dict(name=row['name'], aliases=[row['name'], *row['aliases']],
                          sources=[dict(source='NHS：'+row['source_title'], source_url=row['source_url'],
                                        text=row['description']+'。'+row['guidance'])],
                          sections={'症状': [('可出现的症状包括'+'、'.join(row['symptoms']), 1)],
                                    '原因': [(row['description'], 1)],
                                    '治疗': [(row['description'], 1), (row['guidance'], 1)],
                                    '用药': [(row['guidance'], 1)]},
                          followup='请补充年龄、症状持续时间和正在使用的药物。本条具体药名、品牌、生产企业及各年龄阶段的每日用量需核验对应产品说明书。'))
    return cards


def dose_subject(question):
    """Recognize a whole condition plus a dose question without changing its scope."""
    q = re.sub(r'^(?:请问|我|得了|患有|\d+岁)+', '', question).strip()
    for row in CONDITIONS:
        for name in sorted([row['name'], *row['aliases']], key=len, reverse=True):
            if re.fullmatch(re.escape(name) + r'(?:的)?(?:用法用量|每日用量|每天用量|药名|品牌|生产企业|剂量|用量)(?:是什么|是多少)?[？?。]*', q):
                return row['name']
    return ''
