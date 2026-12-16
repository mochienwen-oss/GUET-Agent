# 桌面版第三方说明

- Windows x64 桌面壳使用 Electron、Chromium 和 Node.js，原始 LICENSE 和 LICENSES.chromium.html 随 Electron 发行目录保留。
- Vue 前端依赖按 frontend/package-lock.json 锁定，打包时将可找到的许可文件加入 resources/licenses/npm-frontend。
- electron-builder 是构建工具，不随用户应用加载。此版不打包旧的本地编程 Host 或模型权重。
- 本地校园服务的 Python 依赖锁定在 packaging/requirements-campus-local.txt。随包运行时包含相应的 Python 和 wheel 许可信息。
- 校园联调测试使用合成数据，不包含真实学生账号、互联网模型密钥或邮件凭据。
