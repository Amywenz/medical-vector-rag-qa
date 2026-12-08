"""Compile 100 genuinely new source-backed condition records and retrieval documents."""
import csv
import hashlib
import json

from config import ROOT, CORPUS_DIR, DATA_DIR, DICT_PATH
from rag.product_catalog import clean_name

EXCLUDED = {'咽鼓管功能障碍', '毛囊炎', '甲沟炎', '荨麻疹性血管性水肿', '跟腱断裂',
            '髌股疼痛综合征', '黏液囊肿', '轻度脱水', '膀胱过度活动症', '鞘膜积液',
            '老视', '体位性心动过速综合征', '结节性红斑', '乳糜泻', '胃轻瘫', '外阴痛', '丛集性头痛'}
RENAMES = {'花斑样玫瑰糠疹': '玫瑰糠疹', '维生素D缺乏相关骨软化症': '骨软化症'}


def main():
    rows = list(csv.DictReader((ROOT/'resource/additional_conditions.tsv').open(encoding='utf-8'), delimiter='\t'))
    source_dir = DATA_DIR/'condition_sources'
    results = json.loads((source_dir/'fetch-report.json').read_text(encoding='utf-8'))
    fetched = {r['name'] for r in results if r['ok']}
    baseline_file = ROOT/'evidence/common-conditions-baseline.json'
    if not baseline_file.exists():
        baseline = json.loads((ROOT/'resource/common_conditions.json').read_text(encoding='utf-8'))
        baseline_file.write_text(json.dumps(baseline,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    baseline = json.loads(baseline_file.read_text(encoding='utf-8'))
    known = {n for r in baseline for n in [r['name'], *r['aliases']]}
    dictionary = json.loads(DICT_PATH.read_text(encoding='utf-8'))
    known.update(n for group in dictionary.values() for n in group)
    records = []
    for row in rows:
        original = row['名称']
        if original in EXCLUDED or original not in fetched:
            continue
        name = clean_name(RENAMES.get(original, original))
        if name in known:
            raise ValueError('新增名称与原数据重复 '+name)
        aliases = sorted({clean_name(n) for n in row['别名'].split('|')} - {name})
        if any(a in known for a in aliases):
            raise ValueError('新增别名与原数据冲突 '+name)
        source = json.loads((source_dir/(original+'.json')).read_text(encoding='utf-8'))
        if not source['url'].startswith('https://www.nhs.uk/') or len(source['text']) < 200:
            raise ValueError('无效来源 '+name)
        record = dict(name=name, aliases=aliases, kind='symptom' if name in {'舌苔异常', '打嗝不止', '足部水疱'} else 'disease',
                      department=row['科室'], description=row['说明'], symptoms=row['症状'].split('|'),
                      guidance=row['处理'], source='additional_condition/'+name+'.md',
                      source_url=source['url'], source_title=source['title'], fetched_at=source['fetched_at'],
                      source_sha256=source['sha256'], archive='condition_sources/'+original+'.json',
                      label_ids=[], medication_status='pending_product_label_verification')
        records.append(record)
    assert len(records) == len({r['name'] for r in records}) == 100
    target = ROOT/'resource/additional_conditions.json'
    target.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    output = CORPUS_DIR/'additional_condition'
    output.mkdir(exist_ok=True)
    for r in records:
        lines = [f"<!-- kind: condition | dept: {r['department']} | evidence_level: 健康机构患者资料 -->",
                 '## 概述、症状、处理与用药资料状态',
                 '问：'+r['name']+'有哪些症状、如何处理和用药？',
                 '答：'+r['description']+'。别名包括'+'、'.join(r['aliases'])+'。',
                 '相关症状：'+'、'.join(r['symptoms'])+'。处理与就医：'+r['guidance']+'。',
                 '具体药名、品牌、生产企业和各年龄每日用量仍需核验对应产品说明书。',
                 '来源：'+r['source_title']+'，'+r['source_url']]
        (output/(r['name']+'.md')).write_text('\n'.join(lines)+'\n',encoding='utf-8')
    report = dict(baseline_count=len(baseline), added_count=len(records), total_count=len(baseline)+len(records),
                  added_names=[r['name'] for r in records], overlap_with_baseline=[],
                  catalog_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    (ROOT/'evidence/additional-conditions-manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='added_names'},ensure_ascii=False))


if __name__ == '__main__':
    main()
