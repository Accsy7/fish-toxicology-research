[English](Desktop.en.md) · [返回首页](../README.zh-CN.md)

# FishToxicology 桌面版使用与维护

**Windows x64 · [2.0.0-rc.10 预发布](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10)**　[下载安装包](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Setup-2.0.0-rc.10-x64.exe) · [图文指南](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Guide-2.0.0-rc.10.pdf) · [附件摘要](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/SHA256SUMS-2.0.0-rc.10.txt) · [验证证明包](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Verification-2.0.0-rc.10.zip)

安装前核对安装包的 SHA-256 和 [GitHub 构建证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815)。本版还没有 Windows 可信发布者签名，系统可能显示「未知发布者」。摘要不符或来源存疑时停止安装。请保留系统防护。

[代码签名政策 · Code signing policy](../CODE_SIGNING.md) · [隐私政策](../PRIVACY.md)

在安装包所在目录打开 PowerShell，运行 `Get-FileHash .\FishToxicology-Setup-2.0.0-rc.10-x64.exe -Algorithm SHA256`。对照上方「附件摘要」中同名文件的一行。要核对构建者和源码提交，按[发布说明](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10)中的命令验证。

本版安装包 SHA-256 为 `0367ad2a2bc22f0ee46fff280fd30a7f435e0163de26efb2261b7e6656977f65`。[原始构建](https://github.com/Accsy7/fish-toxicology-research/actions/runs/49990660727)与[独立复核](https://github.com/Accsy7/fish-toxicology-research/actions/runs/50000658648/job/154129553851)核对了安装包、指南及 19 份回执。证明包里的 `public_release: false` 记录构建当时的状态。桌面卸载程序随安装包提供，清单所列独立旧版工具无需下载。

[发布后复核](verification/v2.0.0-rc.10/README.md)从公开页面取回安装包，在两台 Windows 主机间恢复 15,112 份合成文件。实际接收仍需移走备份介质，重开并核验自己的资料库。

## 第一次查询

1. 运行安装包，从 Windows 开始菜单打开 FishToxicology。程序会在浏览器里打开本机界面。无需另装 Python 或 AI 插件。
2. 选「打开示例库」，在 Search 中点「示例物质 A」，查看条件和来源。勾选两种物质后用 Compare 对照。示例为合成记录，仅供熟悉操作。
3. 在 Network 中选中对象，展开关系并查看来源。概览使用分层抽样。展开「筛选关系」可查看 2 至 6 种物质的共同关联，在「画布设置」保存探索过程。图上的位置与连线不能说明风险、效应大小或因果关系。
4. 换用真实资料时，在 Data & versions → Downloads 新建资料库、接入已有资料或恢复整库 ZIP。请将资料库放在独立的可写目录，避免放进程序目录。

## 按需要获取资料

安装包不含整库。已有原件先点「检查已有资料」。准备联网时点「检查并补齐」，只勾选所需来源并查看容量估算。原整库的 14 类资料中有 5 类可通过以下入口按需联网获取。

| 想查的内容 | 来源 | 怎么用 |
| --- | --- | --- |
| 名称与 CID | PubChem 同义词 | 在快速查询中输入完整名称，再核对具体化学品身份。 |
| 化学结构 | PubChem SDF | 用 CID 找分子属性和结构。分片与索引可能很大。 |
| 活性记录 | PubChem BioAssay | 用 CID 或 AID 检索，核对测定条件与记录状态。 |
| 鱼类试验 | EPA ECOTOX | 按物种或化学品查找，再核对终点、单位和时间。 |
| 斑马鱼通路与注释 | Reactome 与 GOA | 查通路和基因注释，留意物种范围。 |

- 先从需要的一类开始。部分来源估算失败时，可仅重试失败项，或确认只处理可用项。每个目标卷按顺序下载时预留 15 GiB 运行空间，另留下载、索引和临时文件空间。估算结果随来源版本和磁盘余量变化。
- 访问被拒绝时，先检查来源的授权和可用性。ECOTOX 可改用已获准的原始日期 ZIP 和独立可信的摘要。中断后到「任务记录」查看原因并继续。保留原目录和 `.fish-v2`。
- 其余资料需要对应介质或授权，包括基础库、全文和特定历史来源。有配套清单和归档时可选「接入基础分发库」。旧清单只能用于核对已有文件。详见[接入与恢复](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/desktop/README.md)和[同义词离线工具](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/SYNONYMS.md)。
- 来源许可和署名要求各自适用。引用或共享结果时保留版本、来源和原始编号，先确认可再分发范围。

若提示代理认证或网络门户登录，请先完成相应网络认证。域名解析失败时检查当前网络。证书或 TLS 异常时保留断点，先核对来源和系统时间，勿关闭证书验证。

## 已有资料和历史版本

「检查已有资料」会分开列出尚未接入的来源和已经登记但缺失或异常的文件。大库按文件名或来源翻页时显示本页大小。点「统计总大小」查看全部匹配项的容量。可在历史版本里跨页勾选文件，核对所选版本和数量后导出。操作会保留当前查询版本。换机时请另做整库备份。

## 备份、换机与卸载

- **备份资料**　在个人资料库选「备份当前库」，另选磁盘保存完整 ZIP，再到任务记录点「保存交接清单」。分开保管 JSON 和 ZIP，也可另存 SHA-256。清单仅记录版本、范围、数量和摘要，不能验证发送人身份。整库 ZIP 覆盖当前启用的已登记文件和索引。请另存历史版本、断点、未登记文件、管理记录和研究成果。表格、单库 SQLite 和文件选集各有用途，不能替代整库备份。
- **恢复核对**　在目标电脑的空库里选「恢复整库 ZIP」，选择「使用交接清单」或粘贴备份时单独保存的 SHA-256。查看文件名、组件、缺项和目标盘。中断后可重试，遇到损坏副本时软件会保留原件并另存，请留足空间。完成后完全退出，移开备份介质，重新打开，再从「本地维护」点「核验当前库」。对照约定范围，另查常用记录、文献和导出。核验会从已启用的资料抽取实际记录。可从匹配备份中「仅修复异常文件」。保留原件直至确认恢复成功。
- **同机换盘**　在「本地维护」选「迁移资料库」，查看目标与容量。程序会复制并回读启用文件和符合条件的断点。核对通过后再点「切换到新库」，原库保留。
- **升级**　在「本地维护」备份管理记录，保留同名的 `.sqlite` 和 `.json`。请勿混用不同备份的说明文件。单独备份资料库。完全退出旧版后再装新版。不同版本使用独立程序目录并共享管理记录，每次只打开一个。旧版无法读取新版管理结构时请使用匹配版本和升级前备份。先核对所选版本的[兼容说明](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/desktop/README.md)。
- **退出与卸载**　关闭网页后任务仍可能继续。使用页头或通知区域「退出软件」。卸载入口在开始菜单、Windows 已安装的应用，以及 `%LOCALAPPDATA%\Programs\FishToxicology\2.0.0-rc.10\Uninstall.exe`。保留用户资料和管理记录。[旧便携版的处理方法](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/README.md)另列。

## 核对接收回执

1. 发送端将「备份当前库」产生的 ZIP 和「保存交接清单」产生的 JSON 分开保管。交接前列明必须接收的资料和另存的附件。
2. 接收端恢复后完全退出、移走原介质、重开接收库，再点「核验当前库」。确认文件数、组件、回读与重启状态。点「保存回执」，通过双方认可的渠道交还 JSON。
3. 发送端进入「本地维护 → 资料备份 → 核对回执」，选择原交接清单和返回的回执。展开「版本、核验时间和摘要」。两个文件只在当前窗口读取，无需上传。若只用摘要恢复，界面会标明当时未用交接清单。
4. 另查一条熟悉的记录、一份纳入交接的文献、对应关系图和约定的导出。只有归档时只能确认文件完整性。未重启、范围有缺项、回读失败或摘要不同，保留原件并查清差异。回执本身无法确认对方身份。

<details>
<summary>查看示例回执的核对界面</summary>

![在本地比对交接清单和接收回执，示例采用合成资料](assets/desktop-handoff.png)

</details>

## 版本与反馈

桌面版和 AI 研究插件单独发布。桌面版优先维护当前公开的 Windows x64 预发布版。每版的变更、验证范围与已知限制以对应的 [Release](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) 为准。历史版本保留作迁移参考，升级与回退请以相应版本的验收记录为准。

在[反馈入口](https://github.com/Accsy7/fish-toxicology-research/issues/new/choose)选择软件问题、数据问题或功能建议。为方便复现，尽量用示例库说明操作步骤。程序不自动上传诊断信息。可在「本地维护」预览诊断摘要，检查后只分享必要的版本、错误代码与任务状态。公开讨论请避开私人目录、个人资料、研究内容、账号、完整日志和备份。 [私密报告安全问题](https://github.com/Accsy7/fish-toxicology-research/security/advisories/new)。
