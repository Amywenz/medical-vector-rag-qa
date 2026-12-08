# -*- coding: utf-8 -*-
"""GitHub 定时备份：打包 → 敏感扫描 → （可选）git push。

安全约束（D5 / VB7）：

1. 打包范围：compose、代码、词典、语料清单、collection 元数据与 payload 导出、
   演示用例、脱敏后的 qa_logs 摘要；
2. 排除项：``.env``、模型卷、数据库卷、原始问答日志、密钥文件，一个都不能进包；
3. 推送前强制敏感扫描，命中即中止并写 ``logs/backup-alert.log``；
4. 凭据只从环境变量注入（Deploy Key），不落镜像、不落仓库；
5. ``BACKUP_DRY_RUN=true``（默认）时只生成本地包与扫描报告，不推送。
"""
from __future__ import annotations

import json
import os
import shlex
import tarfile
import tempfile
from uuid import uuid4
import time
from pathlib import Path

import config
from backup.sensitive import scan_files
from log_utils import log_event

# 打包白名单（相对项目根）
INCLUDE_DIRS = ("rag", "kb", "backup", "web", "mobile", "resource", "docs", "tools", "evidence")
INCLUDE_FILES = ("docker-compose.yml", "compose.gpu.yml", "Dockerfile", "requirements.txt", "requirements.lock.txt",
                 "config.py", "GUI.py", "log_utils.py", "up.sh", "up.ps1", "verify.sh",
                 "verify.ps1", "NOTES.md", "README.md", "submission.json", ".env.example",
                 ".gitignore", ".gitattributes")
INCLUDE_GLOBS = ("data/corpus/**/*.md", "data/inbox/**/*", "data/eval/*.jsonl", "data/stats.json",
                 "resource/dict/*.json", "logs/verify-*.log", "evidence/*.json",
                 "evidence/verify-*.log", "evidence/*.md")
# 明确排除：密钥、卷、原始日志、模型权重、历史备份
EXCLUDE_PARTS = {".env", "backups", "__pycache__", ".git", "data/store_b",
                 "logs/qa_logs.json", ".env.local"}
EXCLUDE_SUFFIX = {".pt", ".safetensors", ".bin", ".npy", ".npz", ".pyc"}


def _iter_files() -> list[Path]:
    root = config.ROOT
    files: list[Path] = []
    for name in INCLUDE_FILES:
        p = root / name
        if p.exists():
            files.append(p)
    for d in INCLUDE_DIRS:
        base = root / d
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                files.append(p)
    for pattern in INCLUDE_GLOBS:
        files.extend(p for p in root.glob(pattern) if p.is_file())

    seen, out = set(), []
    for p in files:
        rel = p.relative_to(root).as_posix()
        local_env = p.name.startswith(".env") and p.name != ".env.example"
        if local_env or any(part in p.relative_to(root).parts or rel.startswith(part + "/") or part == rel
                            for part in EXCLUDE_PARTS) or rel in seen:
            continue
        if rel == "evidence/department-vector-backup.json":
            continue
        if p.suffix.lower() in EXCLUDE_SUFFIX:
            continue
        seen.add(rel)
        out.append(p)
    return sorted(out)


def export_assets(destination: Path) -> dict:
    """导出向量库元数据、集合 payload 摘要与脱敏问答日志。"""
    from rag.meta import get_meta
    from rag.store import get_store

    tmp = destination
    store = get_store()
    info = store.info()

    expected = int(info["count"])
    payloads = store.all_payloads(limit=expected)
    if info.get("error") or len(payloads) != expected:
        raise RuntimeError("无法核实集合备份条数")
    with (tmp / "collection_payloads.jsonl").open("w", encoding="utf-8") as output:
        for payload in payloads:
            output.write(json.dumps(payload, ensure_ascii=False) + "\n")
    by_kind: dict[str, int] = {}
    by_dept: dict[str, int] = {}
    for p in payloads:
        by_kind[p.get("kind", "doc")] = by_kind.get(p.get("kind", "doc"), 0) + 1
        by_dept[p.get("dept", "")] = by_dept.get(p.get("dept", ""), 0) + 1

    (tmp / "collection_info.json").write_text(json.dumps(
        {"info": info, "by_kind": by_kind, "by_dept": by_dept,
         "sample_sections": [{"doc_id": p.get("doc_id"), "section": p.get("section"),
                              "source": p.get("source")} for p in payloads[:30]]},
        ensure_ascii=False, indent=1), encoding="utf-8")

    # 问答日志只留脱敏摘要：不存原始问句
    meta = get_meta()
    summary = []
    for row in meta.qa_logs.recent(200):
        summary.append({"ts": row.get("ts"), "status": row.get("status"),
                        "q_hash": row.get("q_hash"), "q_len": row.get("q_len"),
                        "evidence": len(row.get("evidence_ids") or []),
                        "total_ms": (row.get("timings") or {}).get("total")})
    (tmp / "qa_logs_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"chunks": info.get("count"), "payloads": len(payloads),
            "qa_summary": len(summary), "files": sorted(p.name for p in tmp.iterdir())}


def make_tar(files: list[Path], extra_dir: Path | None = None) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
    out = config.BACKUP_DIR / f"backup-{stamp}.tar.gz"
    root = config.ROOT
    partial = out.with_suffix(".partial")
    try:
        with tarfile.open(partial, "w:gz") as tar:
            for p in files:
                tar.add(p, arcname=p.relative_to(root).as_posix())
            if extra_dir:
                for p in sorted(extra_dir.iterdir()):
                    tar.add(p, arcname=f"_export/{p.name}")
        partial.replace(out)
    finally:
        partial.unlink(missing_ok=True)
    for old in sorted(config.BACKUP_DIR.glob("backup-*.tar.gz"))[:-config.BACKUP_KEEP]:
        old.unlink(missing_ok=True)
    return out


def ssh_environment(directory: Path) -> dict[str, str]:
    """为单次推送配置临时 Deploy Key。"""
    key = (config.BACKUP_SSH_KEY or "").replace("\\n", "\n").strip()
    if not key:
        return {}
    key_path = directory / "deploy_key"
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(key + "\n")
    command = "ssh -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    return {"GIT_SSH_COMMAND": f"{command} -i {shlex.quote(key_path.as_posix())}"}


def git_push(package: Path) -> dict:
    """把备份包推送到私有仓库；未配置或未授权时安全返回 skipped。"""
    if not config.BACKUP_REPO:
        return {"status": "skipped", "reason": "BACKUP_REPO 未配置"}
    try:
        from git import Actor, Repo
    except ImportError:
        return {"status": "skipped", "reason": "GitPython 未安装"}

    work = config.BACKUP_REPO_DIR
    try:
        with tempfile.TemporaryDirectory(prefix="medqa-ssh-") as temporary:
            env = ssh_environment(Path(temporary))
            existing = (work / ".git").exists()
            if existing:
                repo = Repo(work)
                if repo.remotes.origin.url != config.BACKUP_REPO:
                    return {"status": "push_failed", "reason": "已配置的远端与备份仓库不同"}
            else:
                work.parent.mkdir(parents=True, exist_ok=True)
                repo = Repo.clone_from(config.BACKUP_REPO, work, env=env)
            with repo.git.custom_environment(**env):
                if existing and repo.head.is_valid():
                    repo.git.pull("--ff-only")
                (work / package.name).write_bytes(package.read_bytes())
                repo.index.add([package.name])
                actor = Actor("MedQA Backup", "backup@medqa.invalid")
                commit = repo.index.commit(f"backup: {time.strftime('%Y-%m-%d %H:%M:%S')}",
                                           author=actor, committer=actor)
                branch = repo.active_branch.name
                repo.remotes.origin.push(f"HEAD:refs/heads/{branch}",
                                         set_upstream=True).raise_if_error()
            return {"status": "pushed", "commit": commit.hexsha, "ssh_key": bool(env)}
    except Exception as exc:
        return {"status": "push_failed", "reason": type(exc).__name__}


def run_backup(reason: str = "manual", force_dry_run: bool = False) -> dict:
    t0 = time.perf_counter()
    files = _iter_files()
    report = scan_files(files, config.ROOT)
    dry_run = config.BACKUP_DRY_RUN or force_dry_run
    result = {"reason": reason, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "files": len(files), "dry_run": dry_run}
    with tempfile.TemporaryDirectory(prefix="export-", dir=config.BACKUP_DIR) as temporary:
        export_dir = Path(temporary)
        if report.ok:
            exported = export_assets(export_dir)
            export_report = scan_files(list(export_dir.iterdir()), export_dir)
            report.hits.extend(export_report.hits)
            report.scanned += export_report.scanned
            if report.ok:
                package = make_tar(files, export_dir)
    result["scan"] = report.to_dict()

    if not report.ok:
        alert = config.LOG_DIR / "backup-alert.log"
        with open(alert, "a", encoding="utf-8") as f:
            f.write(f"[{result['at']}] blocked hits={len(report.hits)}\n")
            for h in report.hits[:20]:
                f.write(json.dumps(h, ensure_ascii=False) + "\n")
        result.update({"status": "blocked", "hits": len(report.hits)})
        _save_status(result)
        log_event("backup", "error", f"敏感扫描命中 {len(report.hits)} 处，已拦截")
        return result

    result.update({"asset": exported, "package": package.name,
                   "size_kb": round(package.stat().st_size / 1024, 1)})
    if not dry_run:
        result.update(git_push(package))
    else:
        result["status"] = "dry_run"
    result["duration_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    _save_status(result)
    log_event("backup", "info", json.dumps({k: result[k] for k in
                                            ("status", "package", "files", "dry_run")},
                                           ensure_ascii=False))
    return result


def _save_status(result: dict) -> None:
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    temporary = config.BACKUP_DIR / f".status-{uuid4().hex}.json"
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(config.BACKUP_DIR / "last_status.json")
    finally:
        temporary.unlink(missing_ok=True)


def last_status() -> dict:
    p = config.BACKUP_DIR / "last_status.json"
    if not p.exists():
        return {"status": "never", "dry_run": config.BACKUP_DRY_RUN,
                "cron_hour": config.BACKUP_CRON_HOUR, "repo": bool(config.BACKUP_REPO)}
    data = json.loads(p.read_text(encoding="utf-8"))
    data["cron_hour"] = config.BACKUP_CRON_HOUR
    data["repo"] = bool(config.BACKUP_REPO)
    data["keep"] = config.BACKUP_KEEP
    return data
