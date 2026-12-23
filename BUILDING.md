# 桂电校园助手 · Windows 桌面构建

当前版本为 0.9.22。已有完整免安装目录时使用同目录的 `Start-Campus-0922.cmd`；仅运行 Electron EXE 不会启动桌面 API。用户数据归属保持不变，不要把原数据库或账号目录拷进发行包。

当前轻量构建由 [stage_campus_current.py](packaging/windows/stage_campus_current.py) 完成。需要一份先前已核验的同系列 portable 载体（含 Python、PostgreSQL、Electron、公开校规快照和向量索引）、[锁定版本的 ASAR 工具](desktop/package-lock.json)、已安装的共享 BGE 资源及配置好的百炼凭据。**仅克隆源码不包含这些运行时或数据**。共享模型位置及固定指纹由 [shared_regulations_models.py](scripts/runtime/shared_regulations_models.py) 定义，不将权重打入安装目录，也不回退到外网下载。

1. 在 `frontend` 安装锁定依赖，运行 `npm run build:desktop`，得到 `dist-desktop`。
2. 设置 `desktop/package.json` 和锁文件的目标版本。用下方命令将新目录置于旧版同级，禁止覆盖已有发行目录。
3. 运行新目录的 `Start-Campus-<版本数字>.cmd --verify-only`，在隔离状态下验证 TLS 和 PostgreSQL，然后验证正常桌面入口与共享模型。完成验收后才切换正式快捷方式。
4. 本仓库只公开源码、合成测试输入和公开数据引用。不要提交 `.env`、学校账号、模型权重、活动库或发行目录。

```powershell
python -B packaging/windows/stage_campus_current.py --carrier "<旧版本>\Campus-RAG-Windows" --dest "<新版本>\Campus-RAG-Windows" --renderer "<绝对路径>\frontend\dist-desktop" --asar "<绝对路径>\@electron\asar\bin\asar.js"
```

## 历史构建参考：0.8.11

这是独立 Windows x64 免安装预览。仓库不构建或托管 Web 版；原有 API 服务保留。日常双击本机发行目录的 `Start-CampusBreath-0811.cmd`；裸 EXE 不会拉起校园服务。只在标有「真实校园联调」的窗口由本人输入学校账号。

## 桌面交互

- **右上角铃铛**：把校园通知和教学待办放回原 Web 类似的位置，和系统窗口按钮分开。内部两页共享最近一次成功读取，刷新才向教学平台读取。未读计数由学校通知、未截止待办和本窗口的新公告组成；打开弹层不会改学校已读状态。打开后可用左右箭头切页、Esc 或关闭按钮返回铃铛，点外部不强抢焦点。短动画尊重减少动态效果设置。
- **只读与隐私**：本人登录后手动读取，选开前台刷新才每 60 秒检查；关闭、切走、最小化、失败、验证码状态或注销时不在后台刷新。只有本人点“打开教学平台原页”，且地址与当前校内会话的核验条目一致，才允许打开；合成模式绝不打开外部网页。学校另需验证码时先明确点击，不会自动发送。
- **保持原侧栏**：保留问答、课表、邮件和个人中心入口。旧 `#/notifications` 和 `#/todos` 会回到首页并打开对应铃铛页，不自动加载；`#/classrooms` 回到普通聊天，不执行查询。
- **空教室**：只有同一「校园问答」输入框，模型工具返回原 Web 的楼栋和教室结果卡，不再提供空教室按钮、单独页面或直接 IPC。后端仅接受一个注册的只读空教室工具，校验登录和校区、日期、星期、时段、节次、楼栋和教室；不接受声称是工具调用的用户字段，不预约。用明确的结构化结果区分无房间和失败。没有通用模型能力或本机编程。
- **这次没有打开真实模型**：实际模式保持模型/RAG 关闭，提示问答不可用。在合成验收启动后，用模拟账号在该输入框测试：“你好”只回复，不调用工具；“查一下明天上午的空教室”由合成模型返回注册工具调用，使用合成教务结果。它不是实时的学校空闲情况。生产启用真实模型、允许发送哪些对话，是单独的授权和设置。当前对话工具模型接口只接收本条用户输入，不接收学校票据、历史、文件、课表或工具返回。
- 原课表、个人中心、邮件正文草稿和本机合成捕获继续保留；没有启用真实发信、邮箱验证、定时、后台推送、模型或 RAG，也不迁移 Web 持久数据。

## 交互动效

只把双光束调成一次亮度和光晕的呼吸：接近发送图标时逐渐变宽变亮，汇合时接一条折光揭幕，桌面斜向、竖屏自下而上揭开真实首页。没有增加粒子或新环。

桌面侧栏在 252px 与 64px 之间可逆收展，主内容随布局同步移动；窄窗只滑动抽屉和遮罩，不挤压正文。开场保留旧版主段，只在收尾添加贴合真实输入框上下缘、汇入发送图标的流光。校园服务未改。

侧栏切换、课表切周、通知分页、消息发送、校园验证、邮件预览与对话框各用不同的位移或展开动作。锁定或发生错误不会显示成功效果，系统减少动态和高对比模式下保留控件状态和焦点。

## 桌面构建与核对

Windows x64，既有 Python 3.13 / `packaging/requirements-campus-local.txt` 依赖，锁定 Node.js / Electron。只绑定临时环回 HTTPS，不改 Windows 根证书。原数据与私有 `.env` 不读取。

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix desktop ci
.\scripts\build\build-windows.ps1 -Version 0.8.11 -Unpacked -Python C:\Python313\python.exe
.\scripts\runtime\start-campus-real.ps1 -Python <带本地依赖的python.exe> -VerifyOnly
.\scripts\runtime\start-campus-real.ps1 -Python <带本地依赖的python.exe> -DesktopExe <发行目录\win-unpacked\GUET-Campus-Breath-0811.exe>
```

`-VerifyOnly` 只检查本机服务、证书和访客拒绝，不会触发校园挑战。真实入口不会退回合成。开发验收仅使用显式 `--synthetic-test` 与 `GUET_CAMPUS_EXPECT_MODE=synthetic-school`，不要输入真实密码或验证码。未发布或安装。

## 登录验收（沿用 0.8.6 协议）

- 首次密码（及必要的图形验证码）提交成功后，桌面只显示二次验证码；不会保留或重新发送原密码。
- 动态码仍由用户点「发送验证码」向学校申请；验证器生成的码直接输入。明确错码可在同一次有效挑战内重试，返回、切换账号、过期或学校拒绝授权会终止原挑战。
- 快速验证不使用真实账号：运行 `scripts/evaluation/verify_campus_cas_continuation.py`（校方协议 MockTransport）、`scripts/evaluation/verify_campus_real_local.py`（本机 TLS）和 `scripts/evaluation/verify_campus_mfa_packaged.cjs <win-unpacked\\GUET-Campus-Breath-0811.exe> <python.exe> <测试报告目录>`（Windows 真打包客户端）。
- 真实预览不恢复 RAG、模型或邮件发送。教学平台自身的再次验证与校园统一身份验证是两条流程。


### Full-backend local desktop preview (0.9.0)

Build the 0.9.0 Windows client in an isolated checkout with the same Electron
and Vue build script. The preview uses application.app:app for its original
conversation and streaming controllers. The scripts/runtime/campus_full_local.py
launcher selects the restricted profile only from a fresh trusted process. Its
PostgreSQL database must be on loopback, have an isolated generated role/name,
and contain the separately generated desktop_runtime_stamp marker; the runner
will not adopt an existing development or production database. Run
verify_campus_full_local.py --pg-config <isolated file> using a Python
environment with the existing backend dependencies after explicit isolated
setup. Do not pass a production configuration. For the bundled Windows layout
see packaging/windows/README-0.9.0.txt and Start-CampusFull-090.cmd.
