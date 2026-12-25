# GUET-Agent 分层阅读地图

先看请求经过哪些壳，再钻进单项功能。下面列的是当前代码入口。供应商接入和校园编排已分别归位；桌面客户端和 HTTP API 各自运行，配套 Vue 共享组件继续使用原目录。

| 壳（由内到外） | 当前目录 / 阅读入口 | 负责什么 |
| --- | --- | --- |
| 1. 模型接入 | [`backend/llm/`](backend/llm/) | 供应商协议、传输、配置、响应和用量归一化 |
| 2. Agent 执行 | `backend/agent/core/`、[`backend/agent/runtime/`](backend/agent/runtime/) | 通用执行、工具调用，以及 `model_calls.py` / `cost_budget.py` 的模型调用策略 |
| 3. GUET 编排 | [`backend/agent/orchestration/`](backend/agent/orchestration/) | 统一注册校园业务工具，执行模型选择的业务调用 |
| 4. 业务能力 | `backend/{knowledge,campus,artifacts,presentations,memory,notifications}/` | 知识检索、校园业务、文件、PPT、记忆、通知，彼此是并列能力 |
| 5. HTTP / 会话 | [`backend/application/`](backend/application/)、`backend/conversations/`、`backend/security/` | 应用装配、路由、SSE、会话与访问控制 |
| 6. 桌面 | [`desktop/`](desktop/) · [`frontend/src/desktop.ts`](frontend/src/desktop.ts) | Electron 桌面连接与 Vue 校园界面；无 Web 应用入口 |

数据库、缓存、配置和文件存储是公共支撑，不是每次请求都要顺序经过的第 7 壳。

## 从哪里开始读

- 学生对话：桌面聊天 → `POST /api/chat` 或 `/api/campus/guest-chat[/stream]` → `conversations.campus_agent.run_native` → `agent.runtime.loop.run_turn`。模型自主决定直接回答或调用已注册工具；真实工具结果以 `role=tool` 回填同一轮对话。
- PPT Agent：相关代码保留在 `backend/presentations/`，校园对话中暂不恢复 PPT 能力。
- 校园对话的模型请求：`llm.dashscope_live.LiveModel.complete_agent`；工具注册与校验：`agent.orchestration.tools.catalog`。旧通用调用和图编排仍供历史诊断使用，不是当前桌面聊天的生产入口。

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
python -B scripts/diagnostics/verify_native_catalog.py
python -B scripts/diagnostics/verify_native_react_http.py
python -B scripts/diagnostics/verify_native_observations.py
python -B scripts/diagnostics/verify_native_public_tool.py
```

这些是原生 ReAct 的工具契约和合成场景回归：实际 HTTP 路由、业务回调及观察回填使用隔离测试环境；不是线上模型 EDD 或真实学生账号验收。

### 空教室与课表

模型按业务需求调用原接口字段，后端仅执行原接口参数校验与真实学校会话鉴权。工具结果（包括未登录或接口失败）返回模型继续处理。明确的 UI 操作可直接使用相应服务接口。
