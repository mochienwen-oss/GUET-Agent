# 第 1 壳：DeepSeek 接入

- `llm_api_client.py`：构造一次 Chat Completions 请求，解析文本、工具调用、用量和流式结果；不执行工具，也不发起下一轮。
- `llm_api_config.py`：读取单个 DeepSeek 文本连接，密钥只从环境变量或本机环境配置中取。
- `usage.py`：统一 token 用量字段。

上层通过 `agent.runtime.model_calls.complete` 或 `complete_sync` 调用。任务输出上限、上下文检查、预算、运行记录和重试都由上层负责。见 [项目架构](../../ARCHITECTURE.md)。

## 配置

`deploy/llm-api.json` 使用 `llm-api/2`：`deepseek` 是唯一的文本连接，`tasks` 保留各任务参数。若部署覆盖了 `LLM_API_CONFIG_PATH`，更新代码时要同步迁移自备文件：从原活动配置拷贝 `base_url`、`model`、`api_key_env`、超时、窗口和参数，移入 `deepseek`；不再保留 `profiles`、`active_profile`、协议或字段切换。多模态入库继续复用同一网关连接，但保留 `deploy/multimodal.json` 中独立的视觉模型；该配置不再需要 `profile`。配置修改后需重启后端。
