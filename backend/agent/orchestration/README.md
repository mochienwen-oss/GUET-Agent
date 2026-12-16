# 第 3 壳：GUET 编排

- `graph.py`：学生对话入口与任务分派。
- `chat_skills.py`：识别课堂、文档、PPT 等对话意图。
- `intent_schema.py`：意图识别优先用 JSON Schema，只要求 `intent`；`question` 仅用于澄清。网关明确不支持时才尝试 JSON Object，两种格式都经过本地校验。
- `rag_graph.py`：按分派路径组织工具调用、检索证据与回答成文。
- `model_tasks.py`：校园助手系统提示词和会话命名。

从 HTTP 会话入口进入，使用 Agent 运行时及下游业务能力。本目录不负责 HTTP 路由注册、不维护模型供应商协议。
