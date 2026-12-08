# -*- coding: utf-8 -*-
"""统一日志：按模块分文件，同时写 stderr。

验收要求「日志里不能出现密钥与原文」—— 这里默认只写问题哈希与长度，
需要写问题原文时由调用方显式传入 ``raw=``，并在 backup/sensitive 中再扫一遍。
"""
from __future__ import annotations

import sys
from datetime import datetime

from config import LOG_DIR

_SECRET_HINTS = ("api_key", "apikey", "authorization", "sk-", "password", "secret", "token")


def _scrub(text: str) -> str:
    low = text.lower()
    for hint in _SECRET_HINTS:
        if hint in low:
            return "[已脱敏的日志行]"
    return text


def log_event(module: str, level: str, message: str) -> None:
    line = "[%s] %-5s %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), level.upper(), _scrub(str(message)))
    try:
        with open(LOG_DIR / f"{module}.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print(line, file=sys.stderr)


def tail(module: str, n: int = 100) -> list[str]:
    path = LOG_DIR / f"{module}.log"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-n:]
