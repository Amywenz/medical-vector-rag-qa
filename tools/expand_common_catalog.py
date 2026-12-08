"""Build the common-condition directory from existing canonical records."""
import json
from config import ROOT, CORPUS_DIR
from tools.seed_data import DISEASES
from rag.product_catalog import PRODUCTS
from rag.condition_catalog import CONDITIONS


def main():
    covered = {d: p['id'] for p in PRODUCTS for d in p['diseases']}
    rows = [dict(name=d['name'], aliases=d['alias'].split(), kind='disease',
                 department=d['dept'], source='disease/' + d['name'] + '.md',
                 label_ids=[covered[d['name']]] if d['name'] in covered else []) for d in DISEASES]
    for p in PRODUCTS:
        for name, aliases in p['diseases'].items():
            if name not in {r['name'] for r in rows}:
                rows.append(dict(name=name, aliases=aliases, kind='disease', department=p['dept'],
                                 source='product_label/'+p['id']+'.md', label_ids=[p['id']]))
    for name, aliases, dept, diseases in [
        ('腹泻', ['拉肚子', '拉稀'], '消化内科', ['急性胃肠炎', '肠易激综合征', '小儿腹泻']),
        ('小腿抽筋', ['腿抽筋', '小腿痉挛', '夜间腿抽筋'], '全科', ['周围神经病']),
    ]:
        rows.append(dict(name=name, aliases=aliases, kind='symptom', department=dept,
                         source='common_condition/'+name+'.md', label_ids=[], related_diseases=diseases))
    baseline_names = {r['name'] for r in rows}
    assert len(CONDITIONS) == 100 and not baseline_names.intersection(r['name'] for r in CONDITIONS)
    rows.extend(dict(name=r['name'], aliases=r['aliases'], kind=r['kind'],
                     department=r['department'], source=r['source'], label_ids=r['label_ids']) for r in CONDITIONS)
    assert len({r['name'] for r in rows}) == len(rows)
    (ROOT/'resource/common_conditions.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    lines=['# 常见疾病与症状清单', '', f'共 {len(rows)} 项。在原有 {len(rows)-len(CONDITIONS)} 项基础上新增 {len(CONDITIONS)} 项，腹泻与小腿抽筋继续保留。', '',
           '说明书产品已核验的条目可查看具体规格与分龄用量。其余条目保留原有知识库资料，品牌、厂家和数值日量仍需对应产品说明书核验。', '',
           '| 名称 | 批次 | 类型 | 就诊科室 | 对应说明书状态 |', '| --- | --- | --- | --- | --- |']
    added_names = {r['name'] for r in CONDITIONS}
    lines.extend('| '+ ' | '.join([r['name'], '本批新增' if r['name'] in added_names else '原有条目',
                                  '症状' if r['kind']=='symptom' else '疾病',r['department'],
                                  '已关联产品说明书' if r['label_ids'] else '待补充产品说明书'])+' |' for r in rows)
    (ROOT/'docs/常见疾病与症状清单.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('directory entries',len(rows))


if __name__ == '__main__':
    main()
