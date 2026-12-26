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
- 校园对话的模型请求：`llm.dashscope_live.LiveModel.complete_agent`；工具注册与校验：`agent.orchestration.tools.catalog`。原固定图编排已退役；其他共用模型调用仅在对应业务能力中使用。

## 会话内记忆与校园授权

- 登录对话以数据库验证的账号和会话为唯一历史归属。同一账号重新登录后，同一会话的已完成问答和服务器保留的摘要继续可用；不同会话、不同账号及游客之间不共享记忆。
- 真实校园授权另行校验。个人业务工具观察及其外置分页结果，只能在原会话、原校园授权与原观察有效期内继续作为工具数据；校园票据更新或者观察过期后重新查询真实业务。历史问答和摘要不代表当前校园数据。会话身份、授权指纹、时间戳均仅保存在后端。
- 已有历史无需删除或重新入库：读取时先验证数据库归属，再在内存中兼容原会话快照；旧缺少独立授权标记的个人工具观察不会作为新的当前数据。原始问答、老记忆存储、用户设置、会话文件保留。
- 模型不再具备账号级长期记忆读写工具，也不加载账号偏好为提示词。账号设置仍由现有界面/API 独立管理；用户在本会话中表达的偏好可以保留在本会话历史。
- 保持原生 ReAct、实际模型分词器、258K 上下文、80% 压缩阈值和当前完整工具调用组的保护。没有新增业务路由或跨会话检索。

## 桌面对话和文件传输

- 桌面历史通过 `GET /api/conversations/{id}/messages?limit=50&before_id=...` 逐页取得。向前翻页使用独占的最旧消息 ID，页内按时间正序；返回 `messages`、`has_more`、`next_before_id` 和服务器会话信息。未使用分页参数的旧客户端保留原数组契约。
- 普通分页 JSON 上限 450000 UTF-8 字节；超出普通页的完整单条消息最多 768 KiB，仍不截断原文卡片、正文或文件记录，超出该上限明确返回 413。分页数据不重复传输原文卡片。
- 文件及回答导出返回经过现有大小、归属、路径、格式校验的 Markdown、Word、Excel、CSV 原始字节和相应媒体类型。已完成回答的重新生成只恢复当前会话核实过的真实文件回执，不重新执行写入。
- 删除先提交账号所属会话及其文件元数据的数据库事务，再删除该会话确切的文件/工具结果目录，不跟随符号链接、不递归未知目录。锁定文件在同一次授权内有一次短暂重试；持续失败时明确报告会话已删除但磁盘清理未完整，不凭已删除会话的 ID 重新取得其他目录权限。
- 默认会话标题仅由第一次成功回答触发持久化，最终 SSE 提交帧携带服务器会话信息。并发手动改名优先，不因迟到的回答被覆盖。

## 第 4 壳的业务目录

| 目录 | 业务入口 |
| --- | --- |
| [`knowledge/`](backend/knowledge/) | 规章与培养方案；`retrieval/` 召回证据，`answer/` 校验和组织答案 |
| [`campus/`](backend/campus/) | 校园门户、课表和空教室；工具从 `tool.py` 开始 |
| [`artifacts/`](backend/artifacts/) | 文件、文档和表格；`sheets/` 是表格工具 |
| [`presentations/`](backend/presentations/) | PPT API、工作区、编排和生成；配套素材在 `agent/skills/ppt_master/` |
| [`memory/`](backend/memory/) | 保留原记忆存储和管理接口；原生校园 Agent 只使用本会话上下文 |
| [`notifications/`](backend/notifications/) | 邮件和校园提醒 |

## 离线回归

使用项目 Python 环境，在仓库根目录运行：

```powershell
python -B scripts/diagnostics/verify_native_catalog.py
python -B scripts/diagnostics/verify_native_react_http.py
python -B scripts/diagnostics/verify_conversation_memory.py
python -B scripts/diagnostics/verify_desktop_product_contracts.py
python -B scripts/diagnostics/verify_native_observations.py
python -B scripts/diagnostics/verify_native_public_tool.py
```

这些是原生 ReAct 的工具契约和合成场景回归：实际 HTTP 路由、业务回调及观察回填使用隔离测试环境；不是线上模型 EDD 或真实学生账号验收。

### 空教室与课表

模型按业务需求调用原接口字段，后端仅执行原接口参数校验与真实学校会话鉴权。工具结果（包括未登录或接口失败）返回模型继续处理。明确的 UI 操作可直接使用相应服务接口。
