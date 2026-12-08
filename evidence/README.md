# 证据清单（方案 B）

## 2026-12-08 Windows 容器复测

新一轮 Windows Docker 证据保存在 [windows-20261208](windows-20261208/)。其中包括真实 Ollama、Qdrant 和 MongoDB 的接口检查、独立测试项目重启前后计数，以及 Edge 桌面、移动视口和移动网页壳画面。各验证结果以对应日志为准。更早的离线记录见下文。

本目录每一项都能被独立打开核对，命名对应打分表编号。
采集环境：Windows + Python 3.13，离线后端
（`EMBED_BACKEND=local STORE_BACKEND=local STORE_META_BACKEND=json LLM_BACKEND=mock`）；
有 Docker 的机器上按 `README.md` 执行 `./up.sh && ./verify.sh` 可得到同结构证据。

| 文件 | 内容 | 对应验收项 |
|---|---|---|
| `verify-20261113-1618.log` | 15 项判据逐条输出（V2 / V7 / VB1–VB12 / VD1） | V4 |
| `verify-summary.json` | 同上，结构化版本（id / name / ok / detail） | V4、V8 |
| `health.json` | `/health` 全量响应：向量库、嵌入、生成、元数据、备份 | V2 |
| `api-samples.json` | 6 条演示问句的完整响应（status / timings / 引用 / 证据） | VB5、VB10、V7 |
| `kb-stats.json` | 知识库规模：12,103 块 / 2,218 文档 / 4,774 FAQ / 412 评测集 | 数据量要求 |
| `eval-report.json` | 412 条评测：命中率、状态准确率、引用覆盖率、编码+检索耗时 | VB6、质量口径 |
| `regression.json` | 7 条演示用例 status 逐条比对（含 ok/empty/clarify/safety） | VB10 |
| `backup-status.json` | 上次备份：DRY_RUN、包名、体积、敏感扫描命中数 | VB8 |
| `backup-report.txt` | 备份执行报告（人类可读，含资产摘要与扫描结论） | VB8 |
| `demo-web.png` | 网页全貌：状态灯 / 答案 / 证据 / 耗时 / 知识库 / 备份 六区块 | VD1、V7 |
| `demo-mobile.png` | PWA 视口（390×844）下的同一页面 | V7、PWA |
| `demo-app.png` | `/mobile` 移动端壳，含证据与分段耗时 | V7、三接口壳 |
| `demo-empty.png` | `量子纠缠怎么影响股票` → `status=empty`，无证据不编造 | VB10 |
| `demo-clarify.png` | `那个东西能不能吃` → `status=clarify` | VB10 |
| `demo-safety.png` | `孕妇胸闷气短怎么办` → `status=safety`，给就医提示不给用药 | VB10、VB11 |

## 关键读数

```
可检索数据      12,103 块（2,218 文档 / 4,774 FAQ 卡片）
检索命中率      100.00%（412 条评测集，hit@4）
状态判定准确率  100.00%
引用覆盖率      100.00%
编码+检索耗时   30.77 ms（阈值 150 ms）
备份敏感扫描    0 命中（命中即拦截打包）
验收            15/15 PASS
```

## 未在本机采集的证据（需 Docker 守护进程）

| 项 | 采集方式 | 预期 |
|---|---|---|
| V1 容器健康 | `docker compose ps` | 五服务 Up (healthy) |
| VB1 容器内 0.6B | `docker compose exec ollama ollama list` | 只有 `qwen3-embedding:0.6b` |
| VB8 备份容器依赖 | `docker compose exec backup sh -c 'git --version && ssh -V'` | 均可用 |
| S1–S4 静态检查 | `./verify.sh` | 全 PASS |

`verify.sh` / `verify.ps1` 已把上述四项写进脚本，有 Docker 的机器上执行一次即可补齐。
