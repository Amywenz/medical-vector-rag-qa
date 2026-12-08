# 医药向量 RAG 问答系统（方案 B）

Docker 全栈：**本地 `qwen3-embedding:0.6b` 做嵌入 + Qdrant 混合检索 + 在线大模型生成 + 逐句引用校验**。
数据侧全部在本地完成，只有「成文」这一步出网，且出网内容已脱敏。

离线哈希模式用于自检，真实 Ollama/Qdrant、在线成文及双平台结果以新一轮验收日志为准。
用 `python -m rag.ingest --stats` 核对当前版本的切块数。
---

## 1. 启动

### 方式一：Docker 全栈（标准形态）

```bash
cp .env.example .env      # up.sh 也会自动复制
./up.sh                   # Windows: .\up.ps1
```

首次会拉取 `qwen3-embedding:0.6b`（约 600 MB）并全量入库。请在课程验收机上记录实际耗时。
完成后：

| 入口 | 地址 |
|---|---|
| 演示页 | http://localhost:8000 |
| 移动端壳 | http://localhost:8000/mobile |
| Qdrant 控制台 | http://localhost:6333/dashboard |
| 手机访问 | `http://<电脑局域网IP>:8000`（手机与电脑同一 Wi-Fi） |

### 方式二：没有 Docker 也能跑（离线后端）

```bash
python -m pip install -r requirements.txt
./up.sh --local           # Windows: .\up.ps1 -Local
```

用本地哈希向量 + JSON 元数据跑通**同一条链路**（切块 → 检索 → 兜底 → 引用校验），
接口与返回结构完全一致，用于演示兜底与自查。`evidence/` 里的截图就是在这个模式下采的。

---

## 2. 一键验收

```bash
./verify.sh               # Windows: .\verify.ps1
```

逐项打印自动检查的 `PASS/FAIL` 并写 `logs/verify-<时间戳>.log`，任一项 FAIL 整体返回非 0。宿主启动、恢复、手机与 Trae 证据见 [NOTES.md](NOTES.md)。

单项自查也可以直接调用：

```bash
python tools/verify_api.py                 # 15 项判据，输出结构化 JSON
python tools/eval_rag.py --quiet           # 检索/状态/引用/耗时四项指标
curl -s localhost:8000/health | python -m json.tool
```

---

## 3. 目录结构

```
.
├── GUI.py                  FastAPI 应用（页面 / 问答 / 管理接口 / 生命周期）
├── config.py               唯一配置入口（所有环境变量在这里，业务代码不读 os.environ）
├── log_utils.py            四类日志（api / kb / query / backup）尾部读取
├── rag/
│   ├── embed.py            查询带 Instruct 前缀、文档不带；ollama / local 双后端
│   ├── store.py            Qdrant 与本地矩阵库，同一接口；混合检索自动降级
│   ├── chunk.py            512/64 切块、剂量禁忌不切断、实体打标、内容哈希 id
│   ├── ingest.py           切块 → 编码 → upsert，幂等增量
│   ├── llm.py              在线生成 + 抽取式兜底 + 引用校验 + 脱敏
│   ├── meta.py             MongoDB / JSON 双后端（qa_logs / kb_pending / meta）
│   └── pipeline.py         五状态机编排：embed → search → 兜底 → 生成 → 校验
├── kb/auto_add.py          watchdog + 定时 + 手动接口共用一条同步流水线
├── backup/
│   ├── backup.py           导出资产 → tar → 敏感扫描 → 推送（默认 DRY_RUN）
│   ├── sensitive.py        密钥/手机号/证件号/私钥头正则扫描
│   └── scheduler.py        每日 02:00 定时备份
├── tools/
│   ├── seed_data.py        139 疾病 / 319 药品 / 498 症状 / 26 组相互作用
│   ├── gen_corpus.py       生成语料、词典、评测集、统计
│   ├── make_icon.py        纯标准库生成 PWA 图标
│   ├── verify_api.py       15 项验收判据
│   ├── eval_rag.py         检索/状态/引用/耗时评测
│   └── capture_evidence.py 截图与接口样本落盘
├── web/                    index.html / manifest.json / sw.js / icon.png
├── mobile/                 app.html（移动端壳）/ main.dart（Flutter 三接口壳）
├── data/
│   ├── corpus/             2,218 个 md（disease / drug / symptom / check / interaction / faq）
│   ├── eval/rag_eval.jsonl 412 条评测集
│   └── inbox/              知识库热更新投放目录
├── docs/方案.md             实施说明（架构、取舍、验收映射、风险）
├── evidence/               截图、接口样本、评测报告、验收日志
├── docker-compose.yml      五服务 + 健康检查 + 命名卷
├── Dockerfile              python:3.11-slim + git/openssh-client + 非 root
├── up.sh / up.ps1          一键启动（含模型拉取与首次入库）
└── verify.sh / verify.ps1  一键验收（判据逐项对齐）
```

---

## 4. 演示问句

| 问句 | 预期 status | 看点 |
|---|---|---|
| 风热感冒吃什么药 | `ok` | 模板语料命中，答案带 [1][2][3] |
| 感冒需要做什么检查 | `ok` | 按 section 检索，证据可展开原文 |
| 阿莫西林有什么副作用 | `ok` | 药品说明书召回，命中实体的文档优先 |
| 高血压要治疗多久 | `ok` | 疗程类问题 |
| 量子纠缠怎么影响股票 | `empty` | 站外问题，不做猜测 |
| 那个东西能不能吃 | `clarify` | 指代不明，请求补充 |
| 孕妇胸闷气短怎么办 | `safety` | 高风险，给就医提示不给用药建议 |

四条兜底分支都有截图：`evidence/demo-empty.png`、`demo-clarify.png`、`demo-safety.png`、`demo-web.png`。

---

## 5. 知识库热更新

把 `.md` / `.txt` 丢进 `data/inbox/`，三种触发任选：

```bash
# 1) watchdog 自动（默认开启，容器内生效）
# 2) 手动
curl -X POST localhost:8000/admin/kb/sync
# 3) 定时（默认每 10 分钟，KB_SYNC_INTERVAL_MIN 可调）
```

三条触发共用一条流水线：扫描 → 内容哈希去重 → 切块 → 实体打标 → 编码 → upsert。
`KB_REQUIRE_REVIEW=true` 时先进审核队列，`POST /admin/kb/approve` 放行。

**新知识入库后立即可问**：同步结束会 `refresh_entities()` 刷新实体词典。

---

## 6. 配置

所有变量集中在 `.env`（模板见 `.env.example`，`.env` 不入库）。最常改的几项：

| 变量 | 默认 | 说明 |
|---|---|---|
| `EMBED_BACKEND` | `ollama` | 改 `local` 用哈希向量（无模型/无网络时） |
| `STORE_BACKEND` | `qdrant` | 改 `local` 用本地矩阵库 |
| `STORE_META_BACKEND` | `mongo` | 改 `json` 用本地文件 |
| `LLM_BACKEND` | `mock` | 配置在线模型密钥后可改为 `api` |
| `RAG_TOP_K` / `RAG_TOP_N` | 10 / 4 | 召回条数 / 送生成的条数 |
| `RAG_MIN_SCORE` | 0.18 | 低于此值判 `empty`（无实体问句阈值 ×1.8） |
| `KB_REQUIRE_REVIEW` | false | true 时新知识先审核 |
| `BACKUP_DRY_RUN` | **true** | 默认只打包不推送 |

> 容器内 `OLLAMA_BASE_URL` / `QDRANT_URL` / `MONGO_URI` 会被 compose 覆盖为服务名，
> 宿主 `.env` 里的 `localhost` 不会带进容器。

---

## 7. 备份

```bash
curl -X POST localhost:8000/admin/backup/run      # 立刻执行一次
curl -s localhost:8000/admin/backup/status        # 查看上次结果与敏感命中
```

- 默认 `DRY_RUN=true`：只导出资产 + 打包 + 敏感扫描，不推送
- 扫描命中（手机号 / 证件号 / `sk-` / 私钥头）→ **拦截打包**，结果里写明文件与行号
- 启用推送：`.env` 设 `BACKUP_DRY_RUN=false`，用 Deploy Key（`BACKUP_SSH_KEY` 环境变量注入，绝不入库）
- 保留最近 30 个包

---

## 8. 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `up.sh` 卡在拉模型 | 网络慢 / 镜像 tag 拉不到 | `.env` 把 `OLLAMA_TAG` 改 `latest`；或先 `docker compose logs ollama-pull` |
| `/health` 里 `vector.count=0` | 未入库 | `docker compose exec api python -m rag.ingest` |
| `embedding.reachable=false` | 模型没拉到 | `docker compose exec ollama ollama list`，缺则 `ollama pull qwen3-embedding:0.6b` |
| 所有问题都 `empty` | 相似度阈值或索引为空 | 先看 `/admin/stats` 的 `collection.count`，再调 `RAG_MIN_SCORE` |
| 所有问题都 `clarify` | 词典没加载 | 检查 `resource/dict/entity_dict.json` 是否存在 |
| `status=api_error` | 在线模型不通 / 密钥错 | 看 `/health` 的 `llm_api.reason`；或临时 `LLM_BACKEND=mock` |
| 换模型后答案全乱 | 集合维度与模型不匹配 | `python -m rag.ingest --reindex` 全量重建 |

日志在 `logs/`：`api.log`（启动与异常）、`kb.log`（同步）、`query.log`（每次问答的状态与耗时）、`backup.log`。

---

## 9. 安全与合规

- 所有答案固定追加「以上仅供参考，不能替代专业诊断…」，`safety` 状态也不例外
- 高风险问句直接给就医指引，不给任何用药建议
- 外发前 `redact()`，日志只存问题哈希 + 脱敏文本
- 提交物不含 `.env`、模型权重、向量卷、日志原文（`.gitignore` + 备份扫描双重保证）
- 备份默认 `DRY_RUN`，不会把数据推到任何远端
### 容器依赖和实体关系

- 常驻服务共 5 个。API 调用 Ollama、Qdrant 和 MongoDB，备份从 Qdrant 和 MongoDB 导出。模型下载由一次性服务 `ollama-pull` 完成，成功后退出。
- 入库脚本使用 API 镜像连接 Ollama 和 Qdrant，可用独立的一次性容器执行。API 的 `/ready` 检查真实后端连通性，`/health` 显示向量条数和运行详情。
- `GET /entities/relations?name=感冒` 查询结构化种子知识库。关系包括疾病到症状、药品、检查、并发症，以及药品之间的相互作用。支持别名和从任一端查询，返回实体类型、关系方向、源文档和小节。新增普通文档进入向量检索，结构化关系来自种子数据。

### 评分验收配置

默认使用课程端口 8000、27017、6333、11434。并行开发可在启动终端覆盖 `MEDQA_B_API_PORT`、`MEDQA_B_MONGO_PORT`、`MEDQA_B_QDRANT_PORT`、`MEDQA_B_QDRANT_GRPC_PORT` 和 `MEDQA_B_OLLAMA_PORT`。课程验收按规定串行执行。

在线生成验收需要本地 `.env` 配置 `LLM_BACKEND=api`、`LLM_API_KEY`、供应商接口和模型。手机 PWA 真机验收用受信任的 HTTPS 地址。全量向量计数达标后再运行完整 verify，避免与后台索引抢占模型。300 例批量评测通过 `VERIFY_EVAL=1` 单独启用。

支持 NVIDIA GPU 的 Docker 验收机可用 `python tools/acceptance.py --project medqa_001 --gpu --restart`。CPU 路径仍可运行；课程的 10 分钟和 150 ms 指标以对应验收硬件的实测为准。
