# 医药向量 RAG 问答系统 · 方案 B —— 一键验收（Windows PowerShell）
# 串联静态检查 S1–S4、容器健康 V1、服务端判据 V2 / V7 / VB1–VB12 / VD1。
# 日志写入 logs\verify-<时间戳>.log，与 verify.sh 逐项对齐（两平台判据一致）。
$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot

$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$log = "logs\verify-$stamp.log"
New-Item -ItemType Directory -Force -Path "logs" | Out-Null
$script:fail = 0

function Write-Line([string]$text) {
    Write-Host $text
    Add-Content -Path $log -Value $text -Encoding utf8
}

function Check([string]$name, [scriptblock]$block) {
    try {
        & $block | Out-Null
        if ($LASTEXITCODE -eq 0 -or $null -eq $LASTEXITCODE) { Write-Line "PASS $name" }
        else { Write-Line "FAIL $name"; $script:fail = 1 }
    } catch {
        Write-Line "FAIL $name"
        $script:fail = 1
    }
}

Write-Line "=== 方案 B 全量验收 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ==="

if ((-not (Test-Path ".env")) -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Line "（未找到 .env，已从 .env.example 复制；请勿把 .env 提交到仓库）"
}

Write-Line "--- 静态检查（S1–S4）---"
Check "S1 Compose 语法" { docker compose config -q }
Check "S2 Python 可编译" { docker compose exec -T api python -m compileall -q /app }
$required = @(
    "docker-compose.yml", "Dockerfile", "requirements.txt", ".env.example", "GUI.py",
    "web\index.html", "web\manifest.json", "web\sw.js", "web\icon.png",
    "rag\embed.py", "rag\store.py", "rag\chunk.py", "rag\ingest.py",
    "rag\llm.py", "rag\meta.py", "rag\pipeline.py",
    "kb\auto_add.py", "backup\backup.py", "backup\scheduler.py",
    "mobile\app.html", "mobile\main.dart"
)
$missing = $required | Where-Object { -not (Test-Path $_) }
if ($missing.Count -eq 0) { Write-Line "PASS S3 关键文件齐备" }
else { Write-Line "FAIL S3 缺少：$($missing -join ', ')"; $script:fail = 1 }

$scripts = @("up.sh", "verify.sh", "up.ps1", "verify.ps1") | Where-Object { -not (Test-Path $_) }
if ($scripts.Count -eq 0) { Write-Line "PASS S4 双平台脚本齐备" }
else { Write-Line "FAIL S4 缺少：$($scripts -join ', ')"; $script:fail = 1 }

Write-Line "--- 容器健康（V1）---"
$states = docker compose ps --status running --format '{{.Service}} {{.Health}}'
foreach ($service in 'api', 'backup', 'mongo', 'ollama', 'qdrant') {
    if ($states -contains "$service healthy") { Write-Line "PASS V1 $service healthy" }
    else { Write-Line "FAIL V1 $service 未通过健康检查"; $script:fail = 1 }
}
docker compose ps --format "table {{.Name}}\t{{.Status}}" | ForEach-Object { Write-Line $_ }

Write-Line "--- 备份依赖（VB8 容器侧）---"
Check "VB8b backup 容器内 git / openssh-client 可用" {
    docker compose exec -T backup sh -c 'git --version >/dev/null && ssh -V 2>&1 | grep -q OpenSSH'
}

Write-Line "--- 服务端验收（V2 / V7 / VB1–VB12 / VD1）---"
docker compose exec -T -e VERIFY_DOCKER=1 -e VERIFY_BASE=http://127.0.0.1:8000 api python tools/verify_api.py 2>&1 |
    ForEach-Object { Write-Line "$_" }
if ($LASTEXITCODE -ne 0) { $script:fail = 1 }

if ($env:VERIFY_EVAL -eq "1") {
    docker compose exec -T api python tools/eval_rag.py --limit 300 2>&1 |
        ForEach-Object { Write-Line "$_" }
    if ($LASTEXITCODE -ne 0) { $script:fail = 1 }
}

Write-Host ""
if ($script:fail -eq 0) { Write-Host "验收结果：全部 PASS　日志：$log" }
else { Write-Host "验收结果：存在 FAIL，请查看 $log" }
exit $script:fail
