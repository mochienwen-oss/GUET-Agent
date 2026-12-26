# 第 5 壳：HTTP 应用

- `app.py`：显式桌面 profile 的 FastAPI 入口与对话路由注册。
- `campus_real_local.py`：实际中间件、业务路由、服务启停与清理。旧 Web 启动模块仅保留打包兼容路径，不再执行。
- `backend/conversations/routes.py`：学生对话、会话和 SSE。
- `backend/security/`：认证和访问控制。其他功能 HTTP 入口随各自业务包维护，在 `app.py` 统一接入。

后端仍由 `backend/main.py` 启动，URL 和公开接口不改。
