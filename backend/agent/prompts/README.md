# 校园助手提示词入口

- 正式桌面校园模型提示在 `backend/llm/campus_prompt.py`：`REACT_PREFIX` 为静态部分，`react_messages` 组装历史、当前环境资料与用户问题。
- 工具定义由 `agent.orchestration.tools.catalog.campus_schemas` 生成。模型可直接回答或选择实际可用工具；真实观察以 `role=tool` 和对应调用 ID 回填，后端负责结构、参数和真实授权校验。
- `conversations/desktop_context.py` 管理校园会话上下文；不要使用已退役工作流的独立系统提示与分流逻辑。
- 当前原生入口回归：`python -B scripts/diagnostics/verify_native_react_http.py`。
