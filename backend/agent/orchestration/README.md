# 校园工具注册与历史编排

- `tools/catalog.py`：统一校园工具注册、原始参数契约与调用校验。
- 当前桌面入口为 `conversations.campus_agent.run_native`，复用 `agent.runtime.loop.run_turn`，模型根据工具观察自主决策。
