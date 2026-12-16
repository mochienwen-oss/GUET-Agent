# 第 5 壳：HTTP 应用

- `app.py`：FastAPI 装配、路由注册、HTTP 错误与前端静态托管。
- `lifespan.py`：服务启动与退出；`runtime_identity.py`：运行实例标识。
- `backend/conversations/routes.py`：学生对话、会话和 SSE。
- `backend/security/`：认证和访问控制。其他功能 HTTP 入口随各自业务包维护，在 `app.py` 统一接入。

后端仍由 `backend/main.py` 启动，URL 和公开接口不改。
