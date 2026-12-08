#!/usr/bin/env bash
# 医药向量 RAG 问答系统 · 方案 B —— 一键起环境
# 用法： ./up.sh           起容器（含拉取 0.6B 嵌入模型）+ 首次全量入库
#        ./up.sh --reindex 强制重建向量库（换 embedding 模型后必须执行）
#        ./up.sh --reset   删除数据卷重来（会二次确认）
#        ./up.sh --local   不用 Docker，在宿主上用离线后端起服务（自检/演示兜底）
set -euo pipefail
cd "$(dirname "$0")"

REINDEX=0
RESET=0
LOCAL=0
API_PORT="${MEDQA_B_API_PORT:-8000}"
for arg in "$@"; do
  case "$arg" in
    --reindex) REINDEX=1 ;;
    --reset) RESET=1 ;;
    --local) LOCAL=1 ;;
    *) echo "未知参数：$arg"; exit 2 ;;
  esac
done

# ---------------------------------------------------------------- 离线模式
if [ "$LOCAL" = "1" ]; then
  echo "== 离线模式：宿主 Python + 本地哈希向量 + JSON 元数据 =="
  python -c "import fastapi, numpy" 2>/dev/null || {
    echo "缺少依赖，请先执行： python -m pip install -r requirements.txt"; exit 1; }
  if [ ! -f data/store_b/medqa_chunks.vectors.npz ] || [ "$REINDEX" = "1" ]; then
    echo "-- 全量入库 --"
    EMBED_BACKEND=local STORE_BACKEND=local STORE_META_BACKEND=json python -m rag.ingest
  fi
  echo "启动服务： http://localhost:${API_PORT}"
  EMBED_BACKEND=local STORE_BACKEND=local STORE_META_BACKEND=json \
    python -m uvicorn GUI:app --host 0.0.0.0 --port "${API_PORT}"
  exit 0
fi

# ---------------------------------------------------------------- Docker 模式
echo "== 1/5 检查 Docker =="
docker --version >/dev/null 2>&1 || { echo "未找到 docker，请先安装 Docker Desktop"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "未找到 docker compose v2"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker 守护进程未启动，请先启动 Docker Desktop"; exit 1; }

if [ ! -f .env ]; then
  echo "-- 未找到 .env，从 .env.example 复制（无在线密钥时为抽取式演示，备份默认为 DRY_RUN）--"
  cp .env.example .env
fi

echo "== 2/5 校验 compose 语法 =="
docker compose config -q

if [ "$RESET" = "1" ]; then
  read -rp "将删除 qdrant/mongo/ollama 数据卷与全部向量数据，确认？(yes/no) " ans
  if [ "$ans" = "yes" ]; then docker compose down -v; fi
fi

echo "== 3/5 启动容器（ollama / qdrant / mongo / api / backup）=="
echo "   首次会拉取 qwen3-embedding:0.6b（约 600MB），耐心等待…"
docker compose up -d --wait --wait-timeout 540
docker compose ps --format "table {{.Name}}\t{{.Status}}"

echo "== 4/5 等待 API 就绪 =="
for i in $(seq 1 90); do
  if curl -fsS --noproxy '*' "http://localhost:${API_PORT}/health" >/dev/null 2>&1; then break; fi
  sleep 2
  if [ "$i" = "90" ]; then
    echo "API 启动超时，请查看： docker compose logs api"
    echo "常见原因：1) 镜像 tag 拉不到 → 在 .env 里把 QDRANT_TAG/OLLAMA_TAG 改成 latest"
    echo "          2) 模型未拉完   → docker compose logs ollama-pull"
    exit 1
  fi
done
curl -fsS --noproxy '*' "http://localhost:${API_PORT}/health" ; echo

echo "== 5/5 同步向量库 =="
if [ "$REINDEX" = "1" ]; then
  docker compose exec -T api python -m rag.ingest --reindex
else
  docker compose exec -T api python -m rag.ingest
fi

echo
curl -fsS --noproxy '*' "http://localhost:${API_PORT}/health" | docker compose exec -T api python -c "import json,sys; h=json.load(sys.stdin); sys.exit(0 if h['mongo']['backend']=='mongo' and h['mongo']['ok'] and h['vector']['backend']=='qdrant' and h['vector']['ok'] and h['vector']['count']>0 and h['embedding']['backend']=='ollama' and h['embedding']['reachable'] else '数据库或嵌入服务未就绪，或数据尚未入库')"
echo "启动完成："
echo "  网页演示   http://localhost:${API_PORT}"
echo "  移动端壳   http://localhost:${API_PORT}/mobile"
echo "  Qdrant     http://localhost:6333/dashboard"
echo "  Ollama     http://localhost:11434"
echo "  一键验收   ./verify.sh"
