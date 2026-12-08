# -*- coding: utf-8 -*-
"""方案 B 唯一配置入口。

所有模块只从这里取配置，禁止在业务代码里读 os.environ —— 便于验收时一眼看清
「哪些变量会影响行为」。带默认值的项保证在完全没有 .env 的机器上也能起服务。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _env(key: str, default: str = "") -> str:
    v = os.environ.get(key)
    return default if v is None or v.strip() == "" else v.strip()


def _env_int(key: str, default: int) -> int:
    try:
        return int(_env(key, str(default)))
    except ValueError:
        return default


def _env_float(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)))
    except ValueError:
        return default


def _env_bool(key: str, default: bool) -> bool:
    v = _env(key, "true" if default else "false").lower()
    return v in ("1", "true", "yes", "on", "y")


# ---------------- 在线生成（只做答案生成） ----------------
LLM_BASE_URL = _env("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
LLM_API_KEY = _env("LLM_API_KEY", "")
LLM_MODEL = _env("LLM_MODEL", "qwen-plus")
# api = 走在线大模型；mock = 抽取式兜底（无密钥/断网自检用，绝不编造）
LLM_BACKEND = _env("LLM_BACKEND", "api" if LLM_API_KEY else "mock").lower()
MAX_TOKENS = _env_int("MAX_TOKENS", 400)
LLM_TIMEOUT = _env_int("LLM_TIMEOUT", 30)
LLM_RETRIES = _env_int("LLM_RETRIES", 2)

# ---------------- 本地 0.6B 数据处理 ----------------
OLLAMA_BASE_URL = _env("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_API_KEY = _env("OLLAMA_API_KEY", "ollama")
EMBED_MODEL = _env("EMBED_MODEL", "qwen3-embedding:0.6b")
EMBED_DIM = _env_int("EMBED_DIM", 1024)
EMBED_BATCH = _env_int("EMBED_BATCH", 8)
EMBED_WORKERS = _env_int("EMBED_WORKERS", 2)
# ollama = qwen3-embedding:0.6b；local = 本地哈希向量（无 Docker/无网络时自检用）
EMBED_BACKEND = _env("EMBED_BACKEND", "ollama").lower()
EMBED_TIMEOUT = _env_int("EMBED_TIMEOUT", 120)

# 文档侧不加前缀，查询侧必须加，混用会让相似度静默失真
QUERY_INSTRUCT = _env(
    "QUERY_INSTRUCT",
    "Retrieve relevant medical evidence.",
)
ENCODE_QUERY_PREFIX = _env_bool("ENCODE_QUERY_PREFIX", True)

# ---------------- 存储 ----------------
QDRANT_URL = _env("QDRANT_URL", "http://localhost:6333")
QDRANT_API_KEY = _env("QDRANT_API_KEY", "")
QDRANT_PREFER_GRPC = _env_bool("QDRANT_PREFER_GRPC", False)
COLLECTION = _env("COLLECTION", "medqa_chunks")
MONGO_URI = _env("MONGO_URI", "mongodb://medical:medical_dev_pwd@localhost:27017/medical?authSource=admin")
MONGO_DB = _env("MONGO_DB", "medical")
# qdrant / local
STORE_BACKEND = _env("STORE_BACKEND", "qdrant").lower()
# mongo / json
STORE_META_BACKEND = _env("STORE_META_BACKEND", "mongo").lower()

# ---------------- 检索与生成 ----------------
RAG_TOP_K = _env_int("RAG_TOP_K", 10)
RAG_TOP_N = _env_int("RAG_TOP_N", 4)
RAG_MIN_SCORE = _env_float("RAG_MIN_SCORE", 0.18)
CONF_THRESHOLD = _env_float("CONF_THRESHOLD", 0.30)

# ---------------- 切块 ----------------
CHUNK_SIZE = _env_int("CHUNK_SIZE", 512)
CHUNK_OVERLAP = _env_int("CHUNK_OVERLAP", 64)

# ---------------- 自动化 ----------------
DICT_PATH = ROOT / _env("DICT_PATH", "./resource/dict/entity_dict.json")
CORPUS_DIR = ROOT / _env("CORPUS_DIR", "./data/corpus")
INBOX_DIR = ROOT / _env("INBOX_DIR", "./data/inbox")
EVAL_PATH = ROOT / _env("EVAL_PATH", "./data/eval/rag_eval.jsonl")
DATA_DIR = ROOT / "data"
RUNTIME_DIR = ROOT / _env("MEDQA_RUNTIME_DIR", ".")
STORE_DIR = RUNTIME_DIR / "data" / "store_b"
LOG_DIR = RUNTIME_DIR / "logs"
BACKUP_DIR = RUNTIME_DIR / "backups"
EVIDENCE_DIR = ROOT / "evidence"
WEB_DIR = ROOT / "web"
MOBILE_DIR = ROOT / "mobile"

KB_SYNC_INTERVAL_MIN = _env_int("KB_SYNC_INTERVAL_MIN", 10)
KB_REQUIRE_REVIEW = _env_bool("KB_REQUIRE_REVIEW", False)
KB_WATCHDOG = _env_bool("KB_WATCHDOG", True)

BACKUP_CRON_HOUR = _env_int("BACKUP_CRON_HOUR", 2)
BACKUP_DRY_RUN = _env_bool("BACKUP_DRY_RUN", True)
BACKUP_REPO = _env("BACKUP_REPO")
BACKUP_SSH_KEY = _env("BACKUP_SSH_KEY", "")
BACKUP_KEEP = _env_int("BACKUP_KEEP", 30)
BACKUP_REPO_DIR = Path(_env("BACKUP_REPO_DIR", str(BACKUP_DIR / "repo")))

# ---------------- 文案与安全 ----------------
SAFETY_NOTE = "以上仅供参考，不能替代专业诊断，用药需遵医嘱，如症状加重或持续不缓解请及时就医。"
HIGH_RISK_WORDS = (
    "胸痛", "胸闷", "呼吸困难", "气短", "晕厥", "昏迷", "抽搐", "大出血",
    "意识", "休克", "窒息", "剧烈头痛", "持续高热", "孕妇", "怀孕", "哺乳",
    "婴儿", "新生儿", "儿童", "自杀", "中毒", "服毒", "过量",
)
VAGUE_WORDS = ("那个", "这个", "它", "这东西", "那东西", "某药", "某种药")

for _d in (LOG_DIR, BACKUP_DIR, DATA_DIR, STORE_DIR, INBOX_DIR, EVIDENCE_DIR):
    _d.mkdir(parents=True, exist_ok=True)
