#!/usr/bin/env bash
# 医药向量 RAG 问答系统 · 方案 B —— 一键验收
# 串联静态检查 S1–S4、容器健康 V1、服务端判据 V2 / V7 / VB1–VB12 / VD1。
# 任一项 FAIL 即整体不通过；日志写入 logs/verify-<时间戳>.log（可归档为 evidence）。
set -uo pipefail
cd "$(dirname "$0")"

STAMP=$(date +%Y%m%d-%H%M)
LOG="logs/verify-${STAMP}.log"
mkdir -p logs
fail=0

check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "PASS ${name}"; else echo "FAIL ${name}"; fail=1; fi
}

run_checks() {
  echo "=== 方案 B 全量验收 $(date '+%Y-%m-%d %H:%M:%S') ==="

  if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env
    echo "（未找到 .env，已从 .env.example 复制；请勿把 .env 提交到仓库）"
  fi

  echo "--- 静态检查（S1–S4）---"
  check "S1 Compose 语法" docker compose config -q
  check "S2 Python 可编译" docker compose exec -T api python -m compileall -q /app
  check "S3 关键文件齐备" bash -c \
    'test -f docker-compose.yml -a -f Dockerfile -a -f requirements.txt -a -f .env.example \
     -a -f GUI.py -a -f web/index.html -a -f web/manifest.json -a -f web/sw.js -a -f web/icon.png \
     -a -f rag/embed.py -a -f rag/store.py -a -f rag/chunk.py -a -f rag/ingest.py \
     -a -f rag/llm.py -a -f rag/meta.py -a -f rag/pipeline.py \
     -a -f kb/auto_add.py -a -f backup/backup.py -a -f backup/scheduler.py \
     -a -f mobile/app.html -a -f mobile/main.dart'
  check "S4 双平台脚本齐备" bash -c 'test -x up.sh -a -f verify.sh -a -f up.ps1 -a -f verify.ps1'

  echo "--- 容器健康（V1）---"
  states=$(docker compose ps --status running --format '{{.Service}} {{.Health}}')
  for service in api backup mongo ollama qdrant; do
    if grep -Fxq "$service healthy" <<< "$states"; then
      echo "PASS V1 $service healthy"
    else
      echo "FAIL V1 $service 未通过健康检查"; fail=1
    fi
  done
  docker compose ps --format 'table {{.Name}}\t{{.Status}}'

  echo "--- 备份依赖（VB8 容器侧）---"
  if docker compose exec -T backup sh -c 'git --version >/dev/null && ssh -V 2>&1 | grep -q OpenSSH'; then
    echo "PASS VB8b backup 容器内 git / openssh-client 可用"
  else
    echo "FAIL VB8b backup 容器缺少 git 或 openssh-client"; fail=1
  fi

  echo "--- 服务端验收（V2 / V7 / VB1–VB12 / VD1）---"
  if ! docker compose exec -T -e VERIFY_DOCKER=1 -e VERIFY_BASE=http://127.0.0.1:8000 api python tools/verify_api.py; then fail=1; fi

  if [ "${VERIFY_EVAL:-0}" = "1" ]; then
    docker compose exec -T api python tools/eval_rag.py --limit 300 || fail=1
  fi
  return "$fail"
}

if run_checks 2>&1 | tee "$LOG"; then fail=0; else fail=1; fi
echo
if [ "$fail" = "0" ]; then
  echo "验收结果：全部 PASS　日志：$LOG"
else
  echo "验收结果：存在 FAIL，请查看 $LOG"
fi
exit "$fail"
