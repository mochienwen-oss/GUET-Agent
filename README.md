<div align="center">

# GUET-Agent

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

cd frontend && npm install && cd ..
```

### 2. 配置

```bash
cp .env.example .env
```

至少填写 `DATABASE_URL`、`LLM_API_KEY`、`ADMIN_PASSWORD`。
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
python scripts/knowledge/ingest_regulations.py "D:/guet-agent/guet数据文件/规章制度" --publish
```

去掉 `--publish` 可只做清洗。清洗稿和 `ingest-report.json` 默认写入
`run/regulations-ingest/`，可用 `--output` 指定目录。报告列出发布块数、OCR 待核页及未通过校验的表格行。
同标题规章更新已发布版本。通过人工审核发布的文档继续在**管理后台 → 数据审核**维护。

## 🏗 架构

```
frontend/  Vue 3 + Pinia + Vite
    │  /api 代理
    ▼
backend/
  application/     FastAPI 装配与路由挂载
  routers/         对话、文件、管理端、PPT 和邮件设置接口
  agent/
    runtime/       意图规则、会话追问、模型兜底、业务路由、上下文预算
    tools/         校内检索、校园服务、表格处理等业务实现
    skills/        按需加载的业务说明和 PPT Master
  documents/
    ingest/        文档解析
    catalog/       文档目录和正文切分
    review/        预备区、块信号、人工裁决事实源
  notifications/  通知、待办和考试采集、邮件模板与派发
  llm/             模型客户端、用量预算
  security/        认证、口令、学校票据加密存储
```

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
- 块身份是 `sha256(块文本)`。审核台与入库侧必须用**同一 category** 切块——category 决定分段方式，两侧不一致会导致人确认过的块在入库侧对不上号。
- 人工编辑会**写回文档正文**，否则任何一次重索引都会把编辑静默还原。
- 工具调用受策略层约束：按 effect 分类授权，拒绝身份参数越权，外部提交需审批令牌。

## ⚙️ 配置

关键项（完整列表见 `.env.example`）：

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 连接串（`postgresql+psycopg://...`） |
| `REDIS_URL` | 缓存与会话 |
| `LLM_API_KEY` / `DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY` | 模型密钥，按 `deploy/llm-api.json` 的 profile 选用 |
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
| `backend/` | FastAPI 后端、Agent、检索、文档处理、权限 |
| `frontend/` | Vue 3 前端 |
| `scripts/` | 运维与数据处理脚本 |
| `deploy/` | 模型 profile、nginx 配置、环境变量示例 |
| `requirements.txt` | 后端依赖 |
| `.env.example` | 环境变量示例 |

## 🛠 开发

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
