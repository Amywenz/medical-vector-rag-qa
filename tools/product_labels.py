"""Prepare the reviewed product corpus; --fetch retrieves the pinned original PDFs."""
import argparse
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from config import CORPUS_DIR, DATA_DIR
from rag.product_catalog import PRODUCTS, facts

ARCHIVE = DATA_DIR / "label_sources"
CORPUS = CORPUS_DIR / "product_label"


def verify_pdf(row, content):
    if not content.startswith(b"%PDF-") or hashlib.sha256(content).hexdigest() != row["sha256"]:
        raise ValueError(f"{row['brand']}原件与已核对版本不符，请核对来源和版本")


def prepare(fetch=False):
    ARCHIVE.mkdir(exist_ok=True)
    CORPUS.mkdir(parents=True, exist_ok=True)
    for row in PRODUCTS:
        path = ARCHIVE / (row["id"] + ".pdf")
        if fetch:
            with urlopen(row["url"], timeout=45) as response:
                content = response.read()
            verify_pdf(row, content)
            if not path.exists() or path.read_bytes() != content:
                with NamedTemporaryFile(dir=ARCHIVE, delete=False) as tmp:
                    tmp.write(content)
                Path(tmp.name).replace(path)
        verify_pdf(row, path.read_bytes())
        lines = [f"<!-- kind: label | dept: {row['dept']} | evidence_level: 药品说明书 | published: {row['date']} -->",
                 "## 适应证与分龄用法用量",
                 f"问：{row['brand']}{row['drug']}用于哪些情况，各年龄段如何使用？",
                 "答：" + "、".join(row["diseases"])]
        lines.extend(f"{key}：{value}。" for key, value in facts(row))
        lines.append("说明书原文：" + row["url"])
        if "brand_url" in row:
            lines.append("品牌资料：" + row["brand_url"])
        doc = CORPUS / (row["id"] + ".md")
        text = "\n".join(lines) + "\n"
        if not doc.exists() or doc.read_text(encoding="utf-8") != text:
            doc.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    prepare(parser.parse_args().fetch)
