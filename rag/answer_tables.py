"""Structure only product facts explicitly present in the cited answer."""
import re


def medication_tables(answer, evidence, status):
    if status != 'ok':
        return []
    tables = []
    # Compound answers already contain globally adjusted citation numbers.
    for part in re.split(r'(?m)^\d+）', answer):
        fields = {}
        field_evidence = {}
        doses = []
        refs = set()
        for line in part.splitlines():
            if '：' not in line:
                continue
            key, value = line.split('：', 1)
            key = key.strip()
            numbers = {int(n) for n in re.findall(r'\[(\d+)\]', value)
                       if 1 <= int(n) <= len(evidence)}
            if not numbers:
                continue
            value = re.sub(r'\[\d+\]', '', value).strip().rstrip('。')
            if key in {'药品通用名', '品牌名称', '生产企业', '规格限定', '剂型', '注意事项', '适用范围', '说明书版本'}:
                fields[key] = value
                field_evidence[key] = sorted(numbers)
                refs.update(numbers)
            elif key in {'成人用量参考（仅此0.4克规格）', '成人', '老年人', '高龄用药', '年龄说明', '服法'} or re.search(r'岁|儿童|青少年|婴幼儿', key):
                doses.append(dict(group=key, text=value, evidence_numbers=sorted(numbers)))
                refs.update(numbers)
        if not fields.get('药品通用名'):
            continue
        tables.append(dict(drug=fields['药品通用名'], brand=fields.get('品牌名称', '资料未载明'),
                           manufacturer=fields.get('生产企业', '资料未载明'),
                           specification=fields.get('规格限定', fields.get('剂型', '资料未载明')),
                           doses=doses, indication=fields.get('适用范围', ''),
                           precautions=fields.get('注意事项', ''), version=fields.get('说明书版本', ''),
                           evidence_numbers=sorted(refs), field_evidence=field_evidence))
    return tables
