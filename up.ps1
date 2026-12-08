# 医药向量 RAG 问答系统 · 方案 B —— 一键起环境（Windows PowerShell）
# 用法： .\up.ps1            起容器（含拉取 0.6B 嵌入模型）+ 首次全量入库
#        .\up.ps1 -Reindex  强制重建向量库
#        .\up.ps1 -Reset    删除数据卷重来（会二次确认）
#        .\up.ps1 -Local    不用 Docker，在宿主上用离线后端起服务
param(
    [switch]$Reindex,
    [switch]$Reset,
    [switch]$Local
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$apiPort = if ($env:MEDQA_B_API_PORT) { $env:MEDQA_B_API_PORT } else { 8000 }

# ---------------------------------------------------------------- 离线模式
if ($Local) {
    Write-Host "== 离线模式：宿主 Python + 本地哈希向量 + JSON 元数据 =="
    $env:EMBED_BACKEND = "local"
    $env:STORE_BACKEND = "local"
    $env:STORE_META_BACKEND = "json"
    $vec = "data\store_b\medqa_chunks.vectors.npz"
    if ((-not (Test-Path $vec)) -or $Reindex) {
        Write-Host "-- 全量入库 --"
        python -m rag.ingest
        if ($LASTEXITCODE -ne 0) { throw "入库失败，请先 pip install -r requirements.txt" }
    }
    Write-Host "启动服务： http://localhost:${apiPort}"
    python -m uvicorn GUI:app --host 0.0.0.0 --port $apiPort
    exit 0
}

Write-Host "== 1/5 检查 Docker =="
docker --version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "未找到 docker，请先安装 Docker Desktop" }
docker compose version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "未找到 docker compose v2" }
docker info | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Docker 守护进程未启动，请先启动 Docker Desktop" }

if (-not (Test-Path ".env")) {
    Write-Host "-- 未找到 .env，从 .env.example 复制（无在线密钥时为抽取式演示，备份默认为 DRY_RUN）--"
    Copy-Item ".env.example" ".env"
}

Write-Host "== 2/5 校验 compose 语法 =="
docker compose config -q
if ($LASTEXITCODE -ne 0) { throw "compose 配置语法错误" }

if ($Reset) {
    $ans = Read-Host "将删除 qdrant/mongo/ollama 数据卷与全部向量数据，输入 yes 确认"
    if ($ans -eq "yes") { docker compose down -v }
}

Write-Host "== 3/5 启动容器（ollama / qdrant / mongo / api / backup）=="
Write-Host "   首次会拉取 qwen3-embedding:0.6b（约 600MB），耐心等待…"
docker compose up -d --wait --wait-timeout 540
if ($LASTEXITCODE -ne 0) { throw "容器启动失败，请查看 docker compose logs" }
docker compose ps

Write-Host "== 4/5 等待 API 就绪 =="
$ready = $false
for ($i = 0; $i -lt 90; $i++) {
    try {
        Invoke-RestMethod -Uri "http://localhost:${apiPort}/health" -TimeoutSec 3 | Out-Null
        $ready = $true
        break
    } catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) {
    Write-Host "API 启动超时，请查看： docker compose logs api"
    Write-Host "常见原因：1) 镜像 tag 拉不到 → 在 .env 里把 QDRANT_TAG/OLLAMA_TAG 改成 latest"
    Write-Host "          2) 模型未拉完   → docker compose logs ollama-pull"
    throw "API 未就绪"
}
Invoke-RestMethod -Uri "http://localhost:${apiPort}/health" | ConvertTo-Json -Depth 3

Write-Host "== 5/5 同步向量库 =="
$ingestArgs = @()
if ($Reindex) { $ingestArgs += '--reindex' }
docker compose exec -T api python -m rag.ingest @ingestArgs
if ($LASTEXITCODE -ne 0) { throw "向量入库失败，可重新运行启动脚本继续入库" }

Write-Host ""
$h = Invoke-RestMethod -Uri "http://localhost:${apiPort}/health" -TimeoutSec 30
if ($h.mongo.backend -ne 'mongo' -or -not $h.mongo.ok -or $h.vector.backend -ne 'qdrant' -or -not $h.vector.ok -or $h.vector.count -le 0 -or $h.embedding.backend -ne 'ollama' -or -not $h.embedding.reachable) {
    throw "数据库或嵌入服务未就绪，或数据尚未入库。请检查 /health 和容器日志。"
}

Write-Host "启动完成："
Write-Host "  网页演示   http://localhost:${apiPort}"
Write-Host "  移动端壳   http://localhost:${apiPort}/mobile"
Write-Host "  Qdrant     http://localhost:6333/dashboard"
Write-Host "  Ollama     http://localhost:11434"
Write-Host "  一键验收   .\verify.ps1"
