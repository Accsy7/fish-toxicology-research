# Windows 桌面版、旧库接续与离线工具

**[Windows 桌面版 2.0 候选](desktop/README.md)** 可以从公开源码独立构建。安装、恢复管理记录与卸载各有入口。安装包不含研究资料，旧库可按组件接入。仓库首页链接的研究插件和以往便携版均独立维护。

| 目标 | 入口 | 所需材料 |
| --- | --- | --- |
| 安装新版、恢复备份、查看验收范围 | [桌面版说明](desktop/README.md) | Windows x64 和本人可用的资料，或内置小型示例 |
| 独立建立索引、查询名称、按页导出 | [离线同义词工具](SYNONYMS.md) | Python 3.12、DuckDB 和本地 gzip 原件 |
| 接续旧版 Windows 资料库 | [接收机操作说明](guide.zh-CN.txt) | 已有完整程序、资料库及获准的资料 |
| 阅读或修改恢复流程 | [目录识别](app/local_library_discovery.py)、[分项恢复](app/library_repair.py)、[前端核对](app/receipt_checks.js) | 源码与合成样例 |

Windows 便携版处于候选阶段。仓库不分发完整运行环境、受限资料和个人配置。旧库的实际可用范围取决于接收机已有文件、归档权限及版本是否匹配。

## 接续旧库

1. 退出旧版。保留原软件、归档、任务回执、已有下载和原来的资料目录。将完整候选包解压到另一个文件夹。
2. 在「数据与版本 → 整库下载」选择「检查并补齐已有资料」。多个库时指定一个。未发现时用「接入其他位置的资料库」。恢复过程可能联网核对所选组件的公开来源。
3. 在明细中分别查看基础库、文献、同义词和其他组件。未检查、缺少权限、版本改变以及原件损坏均不能记为通过。分发档案覆盖 399 个基础文件，查询还需要与清单匹配的本地别名表。
4. 按提示完全退出并重启。打开上次任务，选择「核对查询和导出」。检查示例物种的标识能否在 Excel 和 SQL 中找回，同义词 CID 能否在 CSV 中找回。再打开文献原件，并对实际使用的组件分别复核。
5. 「保存检查摘要」只包含状态、版本和数量。完整回执含本地路径，请勿发布到公开 issue。检查不会自动上传资料。

## 构建与验证

[托管检查](../.github/workflows/portable.yml) 使用 Windows、Linux 和 Chrome，在临时环境编译启动器、验证合成资料恢复、检查导出内容，并从独立源码包运行命令行工具。测试不会取得私人数据。合成样例不能替代一台真实接收机的整库验收。可选的[跨机验证、公开来源校验与签名](windows/验证与签名.md)分别记录依据。

`offline-synonyms-source` 包含独立工具、说明、MIT 许可证、摘要和合成测试。维护者可用以下命令在新目录生成该包。

```console
python -I -B portable/package_synonyms.py ../offline-synonyms-source
```

旧便携版候选的组装另需摘要固定的历史 20261125.15 母包及同次构建的启动器。启动器单独无法运行。以下命令仅适用于持有相应母包的维护者，默认不带个人文献。旧便携版完整候选未经分发审批，勿上传至公开 Release。

```console
python -I -B -X utf8 portable/build.py parent.zip candidate.zip --launcher FishToxicology.exe --launcher-sha256 <hex-digest>
```

## English

The [standalone name lookup tool](SYNONYMS.md) can be used from a clean checkout or the `offline-synonyms-source` CI artifact. It accepts local input only. The Windows recovery sources are a separate candidate for existing installations. The launcher is a build input. The legacy portable package requires a pinned prior distribution. [Desktop 2](desktop/README.md) builds independently from public source. Actual library acceptance requires appropriate source materials and verification on the receiving machine. CI uses synthetic inputs, with no recipient data. Please omit private paths and full receipts from public reports.
