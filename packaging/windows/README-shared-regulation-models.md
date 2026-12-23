# 桂电校园助手：同机共享规章检索模型

Windows 上从已有便携正式包构建后续版本时，使用
`stage_campus_shared.py --asar <已安装的 asar.js> --base-version <当前包版本> --version <新版本>`。
这条入口不会把向量模型或重排模型装进发行目录，也不改快捷方式或自动清理旧版本。

- BGE-M3 向量模型：`D:\guet-agent\model\embedding_m3`
- BGE 重排模型：`D:\guet-agent\model\rerank_m3`
- 发行包仍自带规章快照、预计算向量、本机程序及运行时；两套模型权重不随包迁移。
- 打包和启动都会核验模型清单。缺文件、哈希不同、路径通过重解析点改向，或增加会影响加载的额外文件，都会拒绝继续。不联网下载，不切换到其他模型。
- 这是针对当前 Windows 电脑的瘦身包。复制到另一台电脑，必须在对应位置提前安装相同版本的两套模型，不能假定它仍是自包含发行包。

验收：`verify_shared_model_boundary.py` 测试完整性保护；
`verify_shared_regulations_package.py --package <候选目录>` 使用临时数据库和无真实账号、无云端的公开查询验证召回和重排。
