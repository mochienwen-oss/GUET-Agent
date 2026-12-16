# GUET-Agent

**桌面版 0.8.11（Windows x64）**

桌面校园助手提供校园登录、课表、通知与教学待办、个人账户和邮件草稿预览。从这一版开始，仓库只维护桌面客户端，不再构建或托管单独的网页版。原来的校园业务、对话、知识库、文件生成和审核等 FastAPI 接口仍保留，不意味着桌面预览已开启所有服务。

## 使用桌面版

如果已有完整免安装目录，双击 `Start-CampusBreath-0811.cmd`，保持 `runtime` 和 `win-unpacked` 在同一目录。启动器运行只绑定本机回环的 HTTPS 校园服务；单独执行 EXE 不会拉起它。

- 学校账户和二次验证由用户本人填写；游客不能查询校园私有数据。
- 本地校园预览不启用真实模型问答、RAG 或邮件发送。只在明确标注「真实校园联调」的窗口输入真实账户，不在合成测试中使用。
- 这个仓库同步源码，不提交 EXE、运行时、真实校园账号或数据库。详见 [Windows 构建与校验](BUILDING.md)。

## 生成桌面渲染器

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build:desktop
```

输出 `frontend/dist-desktop`，供 Electron 打包。桌面资源通过 `guet://app` 加载，只有用户端的原生桥接处理允许的本机 API 操作。本项目不提供独立的浏览器单页应用或前端开发服务地址。

## 独立的校园 API 服务

需要维护现有后端时，使用 Python 3.13 和 [requirements.txt](requirements.txt)，在开发或专用服务环境配置专用的 PostgreSQL/pgvector、Redis 及各自需要的读写权限。从 `.env.example` 参考变量；本地 [deploy/](deploy/) 下的模型与反代配置保留。请先确认目标数据库与启动初始化范围，不要对生产库直接做本地测试。

```powershell
Set-Location backend
python -m uvicorn main:app --host 127.0.0.1 --port 8080
```

连到 `/api/health` 验证 JSON 健康状态。根路径和老网页路由返回 404；FastAPI 不再回退到任何历史 `frontend/dist`。如有 Nginx，[deploy/nginx.conf](deploy/nginx.conf) 仅转发 `/api/`，保留 SSE 连接和认证所需的代理行为。源码更新不会自动替换已运行的服务。

## 代码与数据边界

| 目录 | 用途 |
| --- | --- |
| `desktop/` | Electron 窗口、本机校园连接、IPC 和打包配置 |
| `frontend/` | Vue 桌面渲染入口和共享组件 |
| `backend/` | FastAPI 应用、访问控制、校园、知识库、模型、文件和邮件服务 |
| `scripts/`, `deploy/` | 本地构建、验收、知识库管理和部署样例 |

见 [架构说明](ARCHITECTURE.md)。不提交 `.env`、校内会话、认证票据、数据库文件、个人文档或测试图片。真实学校认证和邮件的生产使用需要另行配置和授权。

[Windows 第三方说明](THIRD_PARTY_NOTICES.md)·[PPT Skill 原始许可与声明](backend/agent/skills/ppt_master/THIRD_PARTY_NOTICES.md)

本项目不是学校官方系统；涉及学籍、成绩和学分认定的决策以学校正式文件与教务口径为准。
