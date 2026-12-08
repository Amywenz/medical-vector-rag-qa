# -*- coding: utf-8 -*-
"""备份安全：推送前的敏感信息扫描。

命中即拦截，不推送。四类规则与验收项 D5-7 对齐：
    密钥      sk- 开头的 API Key、私钥头、常见 token 前缀
    手机号    中国大陆 11 位手机号
    证件号    18 位身份证号
    凭据文件  .env / id_rsa / *.pem 等文件名本身即高危
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

PATTERNS = {
    "api_key": re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "phone": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "id_card": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    "token": re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|xoxb-[A-Za-z0-9-]{10,})"),
}
HIGH_RISK_NAMES = {".env", "id_rsa", "id_ed25519", ".env.local", "credentials.json"}
HIGH_RISK_SUFFIX = {".pem", ".key", ".p12", ".pfx"}
_SHA256_FIELD = re.compile(
    r'("(?:(?:source_|points_)?sha256|integrity_hash)"\s*:\s*")(?:sha256:)?[a-fA-F0-9]{64}(?=")'
)

TEXT_SUFFIX = {".py", ".md", ".txt", ".json", ".jsonl", ".log", ".yml", ".yaml",
               ".sh", ".ps1", ".html", ".js", ".css", ".dart", ".env.example",
               ".gitignore", ".toml", ".ini", ""}


@dataclass
class Report:
    hits: list[dict] = field(default_factory=list)
    scanned: int = 0

    def add(self, path: str, kind: str, line_no: int, sample: str) -> None:
        masked = sample.strip()
        for pat in PATTERNS.values():
            masked = pat.sub("[已脱敏]", masked)
        self.hits.append({"file": path, "kind": kind, "line": line_no,
                          "sample": masked[:80]})

    @property
    def ok(self) -> bool:
        return not self.hits

    def to_dict(self) -> dict:
        return {"scanned": self.scanned, "hits": len(self.hits), "blocked": not self.ok,
                "details": self.hits[:50]}


def scan_text(text: str, name: str = "<memory>") -> list[dict]:
    found = []
    text = _SHA256_FIELD.sub(r"\1[SHA256]", text or "")
    for kind, pat in PATTERNS.items():
        for m in pat.finditer(text or ""):
            line_no = (text[:m.start()].count("\n") + 1)
            found.append({"file": name, "kind": kind, "line": line_no,
                          "sample": "[已脱敏]"})
    return found


def scan_files(paths: list[Path], root: Path | None = None) -> Report:
    report = Report()
    for path in paths:
        rel = str(path.relative_to(root)) if root and path.is_relative_to(root) else str(path)
        if path.name in HIGH_RISK_NAMES or path.suffix.lower() in HIGH_RISK_SUFFIX:
            report.add(rel, "credential_file", 0, path.name)
            continue
        if path.suffix.lower() not in TEXT_SUFFIX and path.suffix.lower() != "":
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            report.add(rel, "unreadable_text", 0, "[无法读取待扫描文件]")
            continue
        report.scanned += 1
        report.hits.extend(scan_text(text, rel))
    return report
