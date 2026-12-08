"""Fetch public NHS patient pages for review and retain source provenance."""
import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from urllib.request import Request, urlopen

from config import ROOT, DATA_DIR


def main():
    from bs4 import BeautifulSoup
    rows = list(csv.DictReader((ROOT / 'resource/additional_conditions.tsv').open(encoding='utf-8'), delimiter='\t'))
    target = DATA_DIR / 'condition_sources'
    target.mkdir(exist_ok=True)

    def fetch(row):
        url = 'https://www.nhs.uk/' + row['来源路径']
        try:
            req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (educational medical knowledge base)'})
            with urlopen(req, timeout=25) as response:
                content, final_url = response.read(), response.url
            soup = BeautifulSoup(content, 'html.parser')
            main = soup.find('main')
            heading = main.find('h1') if main else None
            if not heading or len(main.get_text(' ', strip=True)) < 200:
                raise ValueError('缺少正文或标题')
            for tag in main.select('script, style, nav, form'):
                tag.decompose()
            text = main.get_text('\n', strip=True)
            digest = hashlib.sha256(content).hexdigest()
            result = dict(name=row['名称'], url=final_url, title=heading.get_text(' ',strip=True),
                          fetched_at=datetime.now(timezone.utc).isoformat(), sha256=digest, text=text)
            (target/(row['名称']+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            return dict(name=row['名称'],ok=True,url=final_url,title=result['title'])
        except Exception as exc:
            return dict(name=row['名称'],ok=False,url=url,error=str(exc))

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(fetch, rows))
    (target/'fetch-report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(success=sum(r['ok'] for r in results), failures=[r for r in results if not r['ok']]),ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
