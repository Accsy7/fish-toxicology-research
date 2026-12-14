# Windows 资料库恢复组件

这部分源码提供 Windows 便携版的目录识别、断点续传、基础库恢复、同义词索引与查询、任务回执和启动器。它与仓库根目录的 AI 研究工具分别维护。发行物里的第三方数据、运行时和用户资料不随此目录提交。

已有软件的使用者可在「数据与版本 → 整库下载」选择「检查并补齐已有资料」。多个库需先选定一个。安装器核对已存在的文件，对需要恢复的公开组件使用登记来源。缺少权限、可用空间不足或版本改变会记入任务明细。保留旧目录和原件直到在接收机完成查询、打开原件、导出和重启复核。

## 验证范围

GitHub Actions 在临时 Windows 环境编译启动器，使用合成资料执行恢复与导出测试。只运行仓库内的测试不会下载整库。CI 生成的启动器只用于构建，单个 EXE 无法独立运行。测试通过仅代表覆盖的场景通过。

## Source scope

This directory contains the Windows portable recovery components. It does not include an embedded Python runtime, the full browser application, data, credentials or individual library bindings. The Windows CI job runs offline fixtures after dependency installation. It cannot certify a recipient's actual library.
