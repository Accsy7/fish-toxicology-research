# Release notes / 版本说明

## Windows Desktop 2.0.0-rc.11 · Unreleased / 内部候选

- 修正多个组件共用文件时的数量核对。新恢复的回执可追溯原备份的软件版本、压缩包大小和版本清单摘要。缺少应有的回读记录时会提示补验。旧回执仍可使用。
- 用公开的 rc.10 原始安装包核对升级、回退和双向恢复。检查安装后的说明是否指向本版本的实际卸载程序。
- 文件路径按盘符和目录名逐段校验。打开已完成的备份前重新核对目标目录身份。研究工具从内置列表选取排序列和方向。
- 完整构建检查工作流、C#、前端和 Python 源码。独立 Windows 主机生成并重新核对安装包、PDF、证明 ZIP 和摘要清单。可信签名流程会复核受保护分支、版本、发布者与时间戳。正式签名默认关闭。
- The release workflow checks source, recovery receipts and the actual rc.10 upgrade path. It downloads the staged files again and compares all four digests before handoff. Signing rehearsals do not confer Windows trust.

## [Windows Desktop 2.0.0-rc.10](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) · prerelease / 桌面预发布版

[安装包 / Windows x64](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Setup-2.0.0-rc.10-x64.exe) · [使用说明 / Guide](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Guide-2.0.0-rc.10.pdf) · [构建证明 / Provenance](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815) · [摘要 / SHA-256](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/SHA256SUMS-2.0.0-rc.10.txt)

预发布版未附 Windows 可信发布者签名。The installer has GitHub provenance and no trusted Windows publisher signature.

- 使用已发布的 rc.9 原包验证升级、回退与双向恢复。两个版本分目录安装，共用管理记录。
- 交接清单在新旧版本间双向核对，保留只提供摘要时的恢复路径。GitHub 用合成资料单独运行旧工具包的安装、回退和查询测试。
- 修复 Linux 上旧工具首次绑定尚未创建的课题目录时找不到资料的问题。Windows 安装包和程序统一核对版本号，保留正式版高于同一补丁版本下所有候选版的顺序。
- 本地维护可用原交接清单核对接收方返回的回执，区分未重启、部分核验、文件不符和回读通过。两个 JSON 均在当前窗口读取。
- 随程序和证明包提供直接依赖清单，安装后复核版本、发行包摘要和许可。按固定版本查看 GitHub 公告。
- 管理记录备份固定一次读取的快照，校验说明就绪后才显示可恢复的数据库。缺件、混用、空间不足和版本冲突单独提示。
- 区分代理认证、网络登录、域名解析、连接失败和来源跳转。读取途中发生 TLS 错误时停止，不轮换地址。
- 提供[独立复核步骤](portable/windows/验证与签名.md#复核-github-来源证明)。维护者可校验完整候选文件，也可核对不带旧版卸载程序的公开附件。
- The release uses a separate application directory. Hosted checks exercised handoff in both directions with the published rc.9 installer and tested the legacy toolkit using synthetic data.
- Compare a returned receipt with the original handoff locally. Management backups now save a consistent snapshot and flag mismatched files. Network errors distinguish proxy sign-in, portal access, DNS and TLS failures.
- Review the direct dependency inventory, upstream advisories and Windows version ordering. The [verification script](portable/windows/verify_evidence.ps1) checks the installer, guide and extracted records without launching the application.

## [Windows Desktop 2.0.0-rc.9](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.9) · prerelease / 桌面预发布版

- 在「备份当前库」任务中可保存不含文件名和正文的交接清单。接收端可导入清单或粘贴旧版摘要。预览与实际恢复前核对同一个备份，离线核验再次比较组件、文件和字节数。
- 再次恢复时，异常副本单独保留。所有组件核验完毕后才切换版本。安装检查增加 rc.8 与本版双向整库备份恢复、移开原资料和重启查询。
- 恢复前显示归档文件名，窄窗下完整显示 SHA-256，并分开排列核验状态与回读格式。
- 大库按文件名或组件翻页只读取当前页的文件状态。总大小按需统计。按大小和状态筛选仍覆盖全部匹配项。
- 对照同一 SHA-256 提供备用来源时，主文件下架或无法继续分块可接续剩余数据。下载与写盘可并行，已保存进度只计算写入并登记的块。若断点登记只写入预期文件头的前段，可在有匹配本机记录或尚无有效载荷时复核重建。
- 托管验收增加公开预发布附件的匿名下载、在线与离线来源核验。公网文件流覆盖 PubChem 结构分片的完整校验目录和首、中、末三份文件。
- A portable handoff JSON links a complete backup to its offline receipt. Manual digests remain supported. File lists check disk state for visible rows. Hosted checks now cover bidirectional ZIP restoration with rc.8, public provenance and a wider sample of publisher files.

## Windows Desktop [2.0.0-rc.8](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.8) · prerelease / 预发布

- 资料库检查将可选来源收起，单列已登记文件缺失、损坏和部分接入。空库不再提示需要修复。
- 下载核对响应长度和版本。来源忽略分块请求时沿用首个完整响应。仅有版本标识时，分块回读逐块比对接收摘要。PubChem 空间估算计入同时建索引的临时空间。
- 备份前后核对目标目录，恢复前再次确认所有文件。管理记录异常时停止写入。恢复后若误删当前副本的选择记录，程序会提示恢复，保留原件与副本。任务队列可等待短时锁冲突，避免重复下载和重复导出。
- 历史副本可直接导出跨页勾选的文件。筛选后标明当前页外的选中数量，导出前显示来源版本。分片排序增加稳定的行顺序，避免同值记录在翻页或导出时错位。原窗口重新提交同一备份请求会返回原任务。
- 查询缓存隔离每次返回的结果。导出本页前后核对资料库和版本。完整托管验收包含一小时的连续操作和进程资源记录。
- Validates response lengths and block contents. Accounts for temporary SDF indexing space. Detects replaced backup folders, stale results and damaged management records. Full qualification includes one hour of repeated use of the installed reader.

## Windows Desktop [2.0.0-rc.7](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.7) · prerelease / 预发布

- 支持仅重试不可用的来源，显示断点复用量、传输速度与剩余时间。可向另一磁盘迁移启用资料，或从匹配备份中修复异常文件。
- 保留原版工作区与 Network 画布，增加共同关联、按观察条件筛选、差异比较及图形导出。提供安装程序、图文指南、校验值与 GitHub 构建证明。
- Includes targeted retries, portable checkpoints, cross-volume migration, selective repair, Network filters and evidence comparison. The public assets include the Windows installer, illustrated guide, checksums and GitHub build provenance.

## Windows Desktop 2.0.0-rc.6 · candidate / 桌面候选版

- 新增离线接收核验。恢复后重新打开，逐份核对启用文件和版本，并回读查询、导出及可用原件。回执注明范围差异与未完成项。
- 以 rc.5 为升级和回退基线。跨两台托管 Windows 主机传递合成备份，检查断点、单块损坏、错误摘要、移除介质及重开后的可用性。
- 大规模核验通过后，由 GitHub 为实际程序和核验清单生成[产物证明](portable/windows/验证与签名.md)。公开文件流可选，Windows 可信签名需要单独配置。无自动发布。
- Adds offline receiver verification and a scoped receipt. Full qualification signs GitHub provenance for the tested files. Authenticode rehearsal uses a disposable untrusted certificate in an isolated build. The default installer remains unsigned.

## Windows Desktop 2.0.0-rc.5 · candidate / 桌面候选版

- Start with a sample, new library, existing data or a complete backup. Verify a separately supplied base release manifest and archives independently of legacy software.
- Identify the source version and reusable files before transfer. In a batch the shared space allowance is counted once. A changed listing, damaged file and denied download each offer a specific recovery action.
- Keep search coverage, observation evidence, review status and numeric zero visible. Export the selected comparison view with its scope and source revisions. Distinguish graph objects from directory records and show single-member labels.
- Keep each spreadsheet record on one main row. Follow the detail key to long text. Back up active files to a selected folder, compare versions before restoration and browse history by component.
- Check real installation and removal dialogs, cancellation, rc.4 continuity and rollback on hosted Windows with generated data. The unsigned candidate has no bundled private data. See the [desktop guide](portable/desktop/README.md) for acceptance limits.
- 桌面候选版更新了首次建库、下载估算、检索、比较、关系图、备份恢复、窄窗阅读和卸载流程。[原版功能核对](portable/desktop/原版功能核对.md)列出入口和资料要求。研究工具的版本号独立管理。

## 1.5.1-rc.1 — 2026-10-21 / prerelease

- Add identity and source-DOI retrieval diagnostics. An empty query is not treated as absence of evidence.
- Preserve experimental conditions and evidence bindings through extraction, analysis, workbook/report export and completion registration.
- Separate program validation from scientific objective completion, and reject changed source conditions or unsupported completion records.
- Add portable `--catalog` installation. Full data repairs require the separate 0.4.2-local.1 observation revision plus the unchanged 0.4.1 baseline components.
- Ship software and skill without SQLite databases or a database UI. Keep the approved 1.13.1-local.1 frontend independent; do not install the 1.9 test frontend.
- This is a supervised-use prerelease. Targeted software checks do not establish new-topic scientific validity or production acceptance.

- 增加身份与来源 DOI 检索诊断；零匹配不等于无证据。
- 逐来源记录保留实验条件，贯通提取、分析、工作簿/网页和完成登记。
- 区分程序检查与科学目标完成，阻断来源条件被改写或完成记录无依据的情况。
- 新增 `--catalog` 可移植绑定；完整数据修复另需 0.4.2-local.1 observations 修订与原 0.4.1 基线组件。
- 软件包不含 SQLite 或数据库界面；保留独立的已认可 1.13.1 前端。
- 预发布科研试用；工程回归不代表新课题科学迁移或生产验收通过。

## 1.5.0

- Check skill and tool versions during installation. Back up plugin files during updates and restore them if installation fails.
- Support configurable fields and layouts in Excel workbooks and web reports generated from the same analysis data.
- Fix long-text display in Excel and chart display for negative values and empty datasets.
- Add licenses for project code, documentation and database compilation, with dependency and data-source attribution.

- 安装时检查技能与工具版本。更新时备份插件文件，安装失败时恢复。
- Excel 工作簿与网页报告支持自定义字段和布局，使用同一份分析数据生成。
- 修复 Excel 长文本显示，以及图表遇到负值或空数据时的显示问题。
- 添加项目代码、文档和数据库编排的许可证，以及依赖和数据来源的署名。
