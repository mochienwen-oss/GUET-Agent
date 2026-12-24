# GUET-Agent

桂电校园助手可以查公开校规，也可以在登录学校账户后查看本人的课表、校园通知和教学待办。对话支持把几个只读目标按顺序处理，例如“先看明天的课表，再查教学待办”。个人账户和邮件草稿预览保留。这个仓库只维护桌面客户端，不再构建或托管独立网页版；保留后端接口不代表桌面版已开启全部服务。

## 桌面版

- 学校账户和二次验证由用户本人填写；游客不能查询校园私有数据。
- 游客可查询公开校规。在回复下选择“原文依据”或“相关条款”可展开对应小节；证据有冲突时保留原文差异。检索使用本机 BGE 和 BM25，返回最多三个完整小节。
- 轻量包不含模型权重。本机需要保留 `model\embedding_m3` 和 `model\rerank_m3`；启动器校验共享文件，不会静默下载其他模型。
- 已配置百炼时，公开校规可交由模型解读。本人明确发送的个人业务查询，先由本机验证权限，再将本轮必要的工具结果和读取状态交模型组织答复。学校密码、验证码和会话凭据不属于模型输入。邮件发送未启用。
- 这个仓库同步源码，不提交 EXE、模型权重、运行时、真实校园账号或数据库。详见 [Windows 构建与校验](BUILDING.md)。

![游客首页：可直接输入公开校规问题](assets/desktop/desktop-home.png)

![公开校规答复：正文与样例存在差异时，分别列出两种说法](assets/desktop/desktop-policy.png)

![原文依据弹窗：在完整小节中高亮与问题有关的表格行](assets/desktop/desktop-source.png)

## 生成桌面渲染器

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build:desktop
```

输出 `frontend/dist-desktop`，供 Electron 打包。桌面资源通过 `guet://app` 加载，只有用户端的原生桥接处理允许的本机 API 操作。本项目不提供独立的浏览器单页应用或前端开发服务地址。

## 校园 API 服务

桌面客户端与 API 服务进程分开运行，桌面启动器会初始化受限的校园服务配置。维护时可在源码根目录运行以下命令查看独立服务入口需要的参数：

```powershell
python scripts/runtime/campus_full_local.py --help
```

当前启动器仅监听 HTTPS 回环地址，需要专用 PostgreSQL 配置；不要用生产数据库做本地测试。服务与桌面使用同一 FastAPI 应用和校园对话接口，未初始化配置时直接执行 `uvicorn main:app` 会停止，不会开放旧网页版、PPT 或管理后台。此入口不是可直接暴露到公网的部署配置。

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
