# GUET-Agent 分层阅读地图

先看请求经过哪些壳，再钻进单项功能。下面列的是当前代码入口。供应商接入和校园编排已分别归位；桌面客户端和 HTTP API 各自运行，配套 Vue 共享组件继续使用原目录。

| 壳（由内到外） | 当前目录 / 阅读入口 | 负责什么 |
| --- | --- | --- |
| 1. 模型接入 | [`backend/llm/`](backend/llm/) | 供应商协议、传输、配置、响应和用量归一化 |
| 2. Agent 执行 | `backend/agent/core/`、[`backend/agent/runtime/`](backend/agent/runtime/) | 通用执行、工具调用，以及 `model_calls.py` / `cost_budget.py` 的模型调用策略 |
| 3. GUET 编排 | [`backend/agent/orchestration/`](backend/agent/orchestration/) | 判断走哪条校园业务路径，组织检索、工具与回答 |
| 4. 业务能力 | `backend/{knowledge,campus,artifacts,presentations,memory,notifications}/` | 知识检索、校园业务、文件、PPT、记忆、通知，彼此是并列能力 |
| 5. HTTP / 会话 | [`backend/application/`](backend/application/)、`backend/conversations/`、`backend/security/` | 应用装配、路由、SSE、会话与访问控制 |
| 6. 桌面 | [`desktop/`](desktop/) · [`frontend/src/desktop.ts`](frontend/src/desktop.ts) | Electron 桌面连接与 Vue 校园界面；无 Web 应用入口 |

数据库、缓存、配置和文件存储是公共支撑，不是每次请求都要顺序经过的第 7 壳。

## 从哪里开始读

- 学生对话：`frontend/src/features/chat/` → `backend/conversations/routes.py` → `backend/agent/orchestration/graph.py` → 对应业务能力或模型调用。
- PPT Agent：读智能体循环 `backend/agent/runtime/loop.py` 和 `backend/presentations/`。不把这条循环和学生对话的固定流程视为同一条路径。
- 模型请求：`agent.runtime.model_calls` → `llm.llm_api_client`。前者保留上下文检查、预算、运行记录、重试和取消；后者不反向导入 Agent 或业务模块。

## 第 4 壳的业务目录

| 目录 | 业务入口 |
| --- | --- |
| [`knowledge/`](backend/knowledge/) | 规章与培养方案；`retrieval/` 召回证据，`answer/` 校验和组织答案 |
| [`campus/`](backend/campus/) | 校园门户、课表和空教室；工具从 `tool.py` 开始 |
| [`artifacts/`](backend/artifacts/) | 文件、文档和表格；`sheets/` 是表格工具 |
| [`presentations/`](backend/presentations/) | PPT API、工作区、编排和生成；配套素材在 `agent/skills/ppt_master/` |
| [`memory/`](backend/memory/) | 对话历史与用户记忆 |
| [`notifications/`](backend/notifications/) | 邮件和校园提醒 |

## 离线回归

使用项目 Python 环境，在仓库根目录运行：

```powershell
python -B scripts/evaluation/verify_model_adapter_contract.py
python -B scripts/evaluation/verify_tool_runtime_contract.py
python -B scripts/evaluation/verify_model_layer_asgi.py
```

前两条分别验证模型和工具契约，第三条走真实 HTTP 路由、工具和临时 SQLite；模型 HTTP 使用合成响应，不需要密钥或线上服务。

### Classroom queries in the desktop API

The original authenticated POST /api/chat gates empty-classroom intent before
calendar parsing. A directed query, or a reply to a pending missing-date question
from the same active login and conversation, receives a server-owned Shanghai
calendar date for that turn. The local parser and domain validation resolve the
absolute dates and explicit weekday/period constraints. Neither a model-inferred
intent nor a generic model classroom-tool call can authorize that operation.
Ambiguity is clarified without calling the school or a model for extraction.

The unauthenticated, cross-conversation, revoked-session and automatic retry
paths do not dispatch a classroom query. Classroom clarifications live for up
to ten minutes in process memory, are bound to the immediately preceding reply
and are consumed on the next turn in that conversation. The existing structured
school endpoint is independent of natural-language intake. The normal live
DashScope desktop profile still refuses classroom queries; this change does
not enable a new real-school path in that launcher. Use an isolated synthetic
school profile for integration tests.
