<div align="center">

# GUET-Agent

[分层阅读地图](ARCHITECTURE.md)

**校园资料问答 · 对话式文件生成 · 校园服务与邮件提醒**

以校内文档为依据回答规章问题，支持回查引用，并在同一会话中办理查询和生成文件。

[快速开始](#-快速开始) · [功能](#-功能) · [架构](#-架构) · [配置](#-配置) · [安全](#-安全与数据边界)

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![Vue](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)

</div>

---

## 为什么做这个

校园规章有不同的版本、适用对象和生效范围。项目按章节和条款切分正文，
保留标题与原文位置，让读者核对回答所依据的条款。

GUET-Agent 的取舍是：**宁可回答「没有依据」，也不给一个看起来合理的答案。**

- 检索结果经证据闸门判定为 `no_evidence` / `irrelevant_result` 时，直接返回明确状态，不让模型自由发挥。
- 基于知识库生成的回答可携带引用锚点，供读者回查原文段落。
- 规章可批量清洗并发布通过结构校验的正文和表格行，疑难内容可交给管理员核对。

## ✨ 功能

| | 能力 | 说明 |
|---|---|---|
| 🔍 | **资料检索问答** | 正文与通过校验的表格行都可通过向量和 BM25 召回，引用可回看原文片段或原表对应行 |
| 📑 | **引用可回查** | 点击引用定位知识库中的原文段落 |
| ✅ | **规章入库** | 支持批量清洗和自动校验，也可在后台逐块确认、剔除和编辑 |
| 📊 | **文件生成** | 会话内制作、编辑、预览和导出 PPT，可直接在对话里生成 Word 或 Markdown |
| 🏫 | **校园服务** | 空教室、个人课表、教学平台通知、待办和课表考试，需学校账户授权 |
| ✉️ | **邮件提醒** | QQ SMTP 发送，支持定时汇总和更新提醒，三类内容可独立订阅；也可从个人中心或对话发送到已验证的邮箱，通过发送记录查看状态 |
| 📎 | **表格处理** | 在当前会话上传 Excel 或 CSV，用自然语言请求分组统计等操作 |
| 🧠 | **长期记忆** | 用户可查、可要求遗忘；不靠记忆 ID 猜测 |

## 🚀 快速开始

### 前置

- Python 3.13、Node.js 20+
- PostgreSQL 16（启用 `pgvector` 扩展）、Redis
- 一个 OpenAI 兼容的模型 API Key
- 本地放置嵌入与精排模型权重（见[配置](#-配置)）

### 1. 克隆与依赖

```bash
git clone https://github.com/mochienwen-oss/GUET-Agent.git
cd GUET-Agent

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cd frontend && npm ci && cd ..
```

### 2. 配置

```bash
cp .env.example .env
```

至少填写 `DATABASE_URL`、`ADMIN_PASSWORD` 和模型密钥（默认为 `DASHSCOPE_API_KEY`，以 `deepseek.api_key_env` 为准）。
**`ADMIN_PASSWORD` 留空会拒绝创建管理员账号并启动失败**——这是刻意设计，避免默认弱口令。

### 3. 启动

```bash
# 后端（必须在 backend/ 下启动，入口固化了平台初始化顺序）
cd backend
python main.py                   # 监听 :8080

# 前端（另开终端）
cd frontend
npm run dev                      # 监听 :3000，/api 代理到 :8080
```

打开 http://localhost:3000 ，用 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 登录。

> **Windows 本地数据服务**：`scripts/runtime/start_local_data.ps1` 可一键拉起本地
> PostgreSQL 与 Redis。脚本优先使用纯英文路径下的可执行文件副本——含中文的路径会让
> 部分二进制以低完整性标签运行，写不进数据目录。

### 4. 建库与入库

首次启动自动建表并创建管理员。批量入库复用当前数据库和向量库配置，支持目录中的 PDF、DOCX、Markdown 和 TXT。

```powershell
python scripts/knowledge/ingest_regulations.py "./guet数据文件/规章制度" --publish
```

去掉 `--publish` 可只做清洗。清洗稿和 `ingest-report.json` 默认写入
`run/regulations-ingest/`，可用 `--output` 指定目录。报告列出发布块数、OCR 待核页及未通过校验的表格行。
同标题规章更新已发布版本。通过人工审核发布的文档继续在**管理后台 → 数据审核**维护。

## 🏗 架构

`frontend/` 是 Vue 3、Pinia 和 Vite 前端，使用 `/api` 与 `backend/` 的 FastAPI 服务通信。后端入口是 `backend/main.py`，`backend/application/app.py` 统一挂载各模块的路由。前端路由由 `frontend/src/app/router/` 装配，各功能页、组件、接口和对应语言文件放在 `frontend/src/features/`。

### 模块目录与分支协作

从 fork 同步后的 `main` 按功能开分支。跨前后端的同一功能可以在一个分支修改对应的两侧目录。

| 功能 | 后端目录 | 前端目录 |
| --- | --- | --- |
| 对话与 Agent | `backend/conversations/`（会话、消息、引用展示），`backend/agent/`（意图、工具注册和编排） | `frontend/src/features/chat/` |
| 知识库与数据审核 | `backend/knowledge/` 的 `ingest/`、`catalog/`、`review/`、`curriculum/` 和 `routes/` | `frontend/src/features/admin/catalog/`、`frontend/src/features/admin/review/` |
| 检索、证据与问答校验 | `backend/knowledge/retrieval/`、`backend/knowledge/answer/`，由 Agent 运行时调度 | `frontend/src/features/admin/retrieval/`、聊天引用组件 |
| 课表、空教室与教学平台 | `backend/campus/`（含 `portal/`） | `frontend/src/features/campus/`（含 `portal/`） |
| 邮件采集、设置与投递 | `backend/notifications/` | `frontend/src/features/notifications/` |
| PPT 制作、编辑与交付 | `backend/presentations/` | `frontend/src/features/presentation/` |
| 会话附件、Word／Markdown 与表格计算 | `backend/artifacts/`（表格计算在 `sheets/`） | `frontend/src/features/artifacts/`，由聊天页面接入 |
| 历史摘要与长期记忆 | `backend/memory/` | `frontend/src/features/memory/` |
| 站点认证与学校票据 | `backend/security/` | `frontend/src/features/auth/`、共享会话状态 `frontend/src/stores/auth.ts` |
| 个人中心 | 认证、记忆与邮件模块各自提供接口 | `frontend/src/features/profile/` 组装个人资料与各设置入口 |

应用装配、数据库会话、兼容迁移和模型客户端分别位于 `backend/application/`、`backend/database/` 与 `backend/llm/`，业务 ORM 模型在各模块的 `models.py`。前端共享组件、样式和语言包入口位于 `frontend/src/components/`、`frontend/src/styles/` 和 `frontend/src/locales/`。如果一个分支要调整共享类型、外部 API 或数据库字段，在对应 PR 写清影响的模块，方便并行分支同步。

### 检索链路

```
查询 → 双路召回（dense + BM25 sparse）→ 精排 → 证据闸门
                                              │
                    ┌─────────────────────────┴──────────────────┐
                 有依据                                      无依据/不相关
                    │                                             │
          父子回读（small-to-big）                    明确状态返回，不生成
          按 token 预算装配证据
                    │
              生成 + 引用锚点
```

切块用于召回，回答时可回读父级段落，保留解释条款所需的上下文。

### 几条不显然的设计约束

- `core/platform_boot` **必须在导入任何 SQLAlchemy 之前执行**，否则 Windows 上 WMI 探测会卡死。入口 `main.py` 已固化该顺序。
- 审核和建索引共用切分实现，并传入相同的文档分类。已审核表格行的标识还关联原文版本与行身份，修改后需要重新核对。
- 人工编辑会**写回文档正文**，否则任何一次重索引都会把编辑静默还原。
- 工具调用受策略层约束：按 effect 分类授权，拒绝身份参数越权，外部提交需审批令牌。

## ⚙️ 配置

关键项（完整列表见 `.env.example`）：

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 连接串（`postgresql+psycopg://...`） |
| `REDIS_URL` | 缓存与会话 |
| `LLM_API_KEY` / `DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY` | 模型密钥，变量名由 `deploy/llm-api.json` 的 `deepseek.api_key_env` 指定 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 管理员种子账号，**口令必填** |
| `QQ_SMTP_SENDER` / `QQ_SMTP_AUTH_CODE` | 可选，启用 QQ 邮箱提醒时填写发件邮箱和 SMTP 授权码 |
| `VECTOR_BACKEND` | `pgvector`（默认，向量存业务库）或 `qdrant` |
| `EMBED_MODEL` / `RERANK_MODEL` | 本地权重目录，默认 `model/embedding_m3`、`model/rerank_m3` |
| `EMBED_DEVICE` / `RERANK_DEVICE` | `cpu` 或 `cuda` |
| `TOP_K` | 召回条数 |

模型权重与知识库语料**不随仓库分发**，需自行准备。`deploy/llm-api.json` 只存环境变量名，不含明文密钥。

## 🔒 安全与数据边界

仓库只包含代码与配置示例。以下内容**仅本地保留，已被 `.gitignore` 排除**：

- `.env` 与任何真实密钥
- 上传原件与整页渲染图（`backend/data/document_assets/`）
- 预备区文档与人工编辑（`backend/data/staging_docs.json`）
- 知识库入库产物：实体目录、文档清单、人工裁决记录
- 学校 CAS 票据（加密存储，等价于教务访问权）
- 学生个人课表、会话文件、模型权重、本地数据库目录

管理员口令无默认值；缺失即启动失败。学校票据恢复入口默认只允许本机调用
（`SCHOOL_RESUME_LOCAL_ONLY=true`），部署在反向代理后请保持该设置。

## 📁 目录

| 路径 | 内容 |
|---|---|
| `backend/` | 按业务归属组织的 FastAPI 后端 |
| `frontend/` | 按功能组织的 Vue 3 前端 |
| `scripts/knowledge/`、`scripts/documents/` | 知识库导入、文档解析与培养方案维护 |
| `scripts/evaluation/`、`scripts/diagnostics/` | 问答评测与数据管线诊断 |
| `scripts/runtime/`、`deploy/` | 本地数据服务、模型配置与 Nginx 部署 |
| `requirements.txt` | 后端依赖 |
| `.env.example` | 环境变量示例 |

## 🛠 开发

```bash
cd frontend && npm run typecheck # Vue 与 TypeScript 类型检查
```

```bash
cd frontend && npm run build     # vue-tsc 类型检查 + 构建
```

后端改码需重启；前端 `npm run dev` 热更。注意 `:8080` 服务的是构建产物，
改前端后需 `npm run build` 才会在该端口生效。

## 📄 许可与第三方

`backend/agent/skills/ppt_master/` 为整包接入的第三方 Skill，其原始许可与
第三方素材声明随包保留，见该目录下 `THIRD_PARTY_NOTICES.md`。
图标与音效素材（Tabler / Simple Icons / Phosphor / Kenney 等）各自遵循其原始许可。

## ⚠️ 免责声明

本项目为学习与研究用途的实现，非学校官方系统。检索结论以原文为准；
涉及学籍、成绩、学分认定的决策请以学校正式文件与教务部门解释为准。
