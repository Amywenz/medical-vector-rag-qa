"""生成课程验收提交 ZIP，保留可直接运行的根目录入口与 src 源码清单。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backup.sensitive import scan_files

ROOT_FILES = (
    ".dockerignore", ".env.example", ".gitattributes", ".gitignore", "Dockerfile",
    "docker-compose.yml", "compose.gpu.yml", "README.md", "NOTES.md", "requirements.txt",
    "requirements.lock.txt", "submission.json", "up.sh", "up.ps1", "verify.sh", "verify.ps1",
    "data/stats.json",
)
CODE_FILES = ("config.py", "GUI.py", "log_utils.py")
CODE_DIRS = ("rag", "kb", "backup", "web", "mobile", "tests", "tools")
ASSET_DIRS = ("docs", "evidence", "resource", "data/corpus", "data/eval",
              "data/condition_sources", "data/label_sources")
EXCLUDED_PARTS = {"__pycache__", ".git", ".pytest_cache", ".dart_tool", "build", "store_b"}
EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".npz", ".npy", ".bin", ".pt", ".pth", ".onnx", ".safetensors",
    ".db", ".sqlite", ".sqlite3", ".bson", ".zip", ".gz", ".tar", ".7z",
}
EXCLUDED_FILES = {"department-vector-backup.json"}


def paths(directory: str):
    for path in (ROOT / directory).rglob("*"):
        if path.is_file() and not path.is_symlink() and not EXCLUDED_PARTS.intersection(
            path.relative_to(ROOT).parts
        ) and path.suffix.lower() not in EXCLUDED_SUFFIXES and path.name not in EXCLUDED_FILES and not path.name.startswith(".env"):
            yield path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--preview", action="store_true", help="用明确标记的预验目录检查打包")
    parser.add_argument("--id", help="本次提交编号")
    parser.add_argument("--name", help="本次提交姓名")
    parser.add_argument("--repo-url", help="仓库地址或私有仓库邀请说明")
    args = parser.parse_args()
    metadata = json.loads((ROOT / "submission.json").read_text(encoding="utf-8-sig"))
    for key in ("id", "name", "repo_url"):
        if getattr(args, key):
            metadata[key] = getattr(args, key)
    if args.preview:
        metadata.update(id="PREVIEW", name="本地预验", repo_url="本地预验包")
    metadata["submitted_at"] = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    required = ("id", "name", "scheme", "submitted_at", "repo_url", "notes")
    if any(not str(metadata.get(key, "")).strip() for key in required) or metadata["scheme"] != "B":
        parser.error("submission.json 必填六字段，方案为 B")
    student_id = str(metadata["id"]).strip()
    name = str(metadata["name"]).strip()
    if not re.fullmatch(r"[A-Za-z0-9-]+", student_id) or not re.fullmatch(r"[\w·-]+", name) or "_" in name:
        parser.error("编号或姓名包含不能用于提交目录的字符")
    folder = f"{student_id}_{name}_B"
    code = {ROOT / name for name in CODE_FILES}
    code.update(path for directory in CODE_DIRS for path in paths(directory))
    files = code | {ROOT / name for name in ROOT_FILES}
    files.update(path for directory in ASSET_DIRS for path in paths(directory))
    report = scan_files(sorted(files), ROOT)
    if report.hits:
        for hit in report.hits[:20]:
            print(f"{hit['file']} (line {hit['line']}, {hit['kind']})", file=sys.stderr)
        parser.error(f"发现 {len(report.hits)} 个敏感扫描命中，未生成提交包")

    args.output.mkdir(parents=True, exist_ok=True)
    final = args.output / f"{folder}.zip"
    temporary = final.with_suffix(f".{uuid4().hex}.partial")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            digests = {}
            for path in sorted(files):
                relpath = path.relative_to(ROOT).as_posix()
                if relpath == "submission.json":
                    continue
                content = path.read_bytes()
                if path.suffix == ".sh":
                    content = content.replace(b"\r\n", b"\n")
                    info = zipfile.ZipInfo(f"{folder}/{relpath}")
                    info.create_system = 3
                    info.external_attr = 0o100755 << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, content)
                else:
                    archive.writestr(f"{folder}/{relpath}", content)
                digest = hashlib.sha256(content).hexdigest()
                digests[relpath] = digest
                if path in code:
                    archive.writestr(f"{folder}/src/{relpath}", content)
                    digests[f"src/{relpath}"] = digest
            manifest = hashlib.sha256()
            for name, digest in sorted(digests.items()):
                manifest.update(f"{name}\t{digest}\n".encode("utf-8"))
            metadata["integrity_hash"] = f"sha256:{manifest.hexdigest()}"
            archive.writestr(f"{folder}/submission.json",
                             json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
        temporary.replace(final)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"提交包已生成，共 {len(files)} 个文件（另附 src 源码副本）")
    print(final)
    return 0


if __name__ == "__main__":
    sys.exit(main())
