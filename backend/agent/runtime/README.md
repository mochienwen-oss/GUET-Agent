# 第 2 壳：Agent 执行

- `loop.py`：模型请求、工具执行和结果回填循环；当前桌面校园 ReAct 与原有 PPT Master 复用该循环。
- `tools/`：通用工具层。 `definition.py` 统一工具声明和参数契约，`execution.py` 校验并执行，`policy.py` 判定权限，`results.py` 管理工具结果与引用。
- `model_calls.py`、`cost_budget.py`：模型调用、预算、用量记账与重试。
- `context_builder.py`、`run_store.py`：上下文准备与运行记录。

本层不注册具体校园工具。调用方提供可用工具与执行函数；校园注册在 [agent/orchestration/tools](../orchestration/tools/)，共享执行契约在相邻的 `agent/core/`。
