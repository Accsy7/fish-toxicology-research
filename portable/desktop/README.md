# FishToxicology Desktop 2

**Windows x64 · 2.0.0-rc.2 · 候选版**　[使用说明](使用说明.txt) · [托管构建](../../.github/workflows/portable.yml) · [旧便携版](../README.md) · [构建与维护](../windows/README.md)

桌面版可以独立安装。程序、管理记录、用户资料分开存放。安装时不下载研究数据库。程序本身不需要海外账户或本机 Python 环境。

## 获取、升级与退出

在通过检查的 [GitHub Actions 构建](https://github.com/Accsy7/fish-toxicology-research/actions/workflows/portable.yml) 中，取 `desktop-installer` 产物，解压并核对安装程序的 SHA-256 与同次 Windows 作业的 `APPROVED_TESTED_BYTES` 记录。不要把 GitHub 的产物 ZIP 摘要当成里面 EXE 的摘要。托管构建产物有保留期限，候选安装程序未签名。

- 从开始菜单打开 FishToxicology。浏览器访问本机服务。关闭标签页后任务仍可继续。要完全退出，选择页头或通知区域的「退出软件」。
- 升级前先备份管理记录和资料库。相同版本可重装，不同版本在独立目录并存，共用管理记录。一次只打开一个版本。若旧版无法识别新数据库结构，使用匹配版本或在恢复原备份后打开。
- 使用开始菜单、Windows 已安装的应用或安装目录的 `Uninstall.exe` 卸载。管理记录、断点、资料和自行保存的导出都会保留。
- 对旧便携版另用 `portable-removal-tool` 产物中的 `Uninstall.exe`。先预览并核对目录。工具只接受已登记的发行清单，只移除内容未变的程序文件。保留旧资料库、个人材料、数据清单、修改过的文件和未知文件。已登记 .10、.12 至 .15 和 .21 的特定清单。.16 至 .20 需在选择软件目录后点「选原 ZIP 核验」，选择本人保存的同版原始 ZIP。工具从已登记的原包只读比对发行清单，不解压或上传。没有匹配原包或清单时会停止。

| 存放内容 | 位置 |
| --- | --- |
| 程序及卸载、恢复入口 | `%LOCALAPPDATA%\Programs\FishToxicology\2.0.0-rc.2` |
| 管理记录、设置、日志和示例 | `%LOCALAPPDATA%\FishToxicology\Desktop2` |
| 个人资料库 | 用户指定文件夹下的 `FishToxicology-Library` |
| 新下载、索引、跨盘提示和断点 | 资料库内的 `.fish-v2`，移动时务必保留 |

## 桌面工作区

- 从顶部的 Data & versions 进入「资料下载」，接入或新建资料库。公开来源按组件获取。「收录范围」列出各类资料的要求。「来源与批次」可核对并切换已保留的版本。「本地维护」管理备份、下载上限和卸载入口。
- 在 Search 查询后，可以在结果下方导出当前页，也可回到「资料下载」保存同一页 Excel 或 SQL。重新查询、切换资料库或当前组件换版后，原结果会清除。没有可用结果时不会导出空文件。
- 在 Tasks 查看进度、错误说明和继续任务的入口。旧版 Network 关系图与整库导出仍需使用原软件。

## 从原资料库恢复

1. 退出原软件。备份原件、清单、版本目录及个人导出。接入含 `.fish-intake.json` 的资料库或其父目录。可同时选择本人已解压的 .21 程序目录，以便核对基础库和个人资料清单。
2. 建议先「检查已有资料」。该步骤不联网。核对和建库会写管理记录、资料库标识与必要的索引，不会运行旧版代码。已有查询数据只读。多版并存但缺少可靠的选用记录时，程序会明确提示冲突。
3. 个人文献需要单独确认接入。同义词支持导入无表头的本地 gzip 文件，文件中每行由正整数 CID、制表符和名称组成。ECOTOX 允许使用获准的原始日期 ZIP 和配套可信摘要。不要为通过核验而改名、伪造清单或关闭证书检查。
4. 「任务记录」可停止和继续任务。出现「已检查 · 有待处理项」时请逐项检查。切换资料库后可在任务记录中找到其他库的进行中任务。继续操作沿用同一来源计划。若发布方已换版，请重新发起获取。已有的独立 SHA-256 归档不会自动解压或作为可查询组件登记。
5. 重开软件，在「Search 查询与导出」中核对物种和同义词。检查 Excel、SQL 的物种标识和 CSV 的名称与 CID。另行打开 PDF，核对实际使用的组件。示例库、原件通过校验或两项查询通过都无法证明整库验收完成。

## 支持范围

获取前可以点「联网估算空间」。只读取公开目录、清单和少量文件头，计算新库参考用量。PubChem SDF 仅显示原件的近似大小及运行余量，另需计算索引和临时空间。复用已有文件会影响实际下载量。对已有原件的核对不需要联网估算。

| 资料 | 能力与边界 |
| --- | --- |
| 旧基础库 | 固定摘要的核心库可查物种。另列配套 400 项中实际核验数。 |
| 同义词 | 原件核对、分桶索引、名称反查。保留来源声明，不自动合并化学品身份。 |
| PubChem SDF | 属性投影、CID 定位、单条原件导出。更新时核对同名分片和原索引。 |
| PubChem BioAssay | CID 或 AID 查询，保留撤销与证据分类字段。 |
| EPA ECOTOX | 鱼类试验结果查询。来源拒绝访问时可从获准的本地归档导入。 |
| Reactome 和 GOA | 斑马鱼通路、层级及注释。不能代替目标物种的实验依据。 |
| 个人资料 | .21 清单匹配的 PDF、HTML 和 XML。仅提供已核验 PDF 的副本。 |

原整库清单的 14 类中有 5 类具备上述在线获取路径。基础库、EPA ToxVal、全文、本地 KEGG、分子来源、原始资料、重建来源、来源目录、ToxRef 仍依赖特定材料或授权。旧研究工具的全部功能没有迁入这个客户端。请保留原来的研究环境。安装包不含这些来源，也不会自动开展分析或更改研究结论。

导出为当前查询页，包含数据版本和示例标记。请保留来源、原始编号与论文引文，遵循各来源许可。[第三方说明](../../THIRD_PARTY_NOTICES.md) 与安装目录的许可文件随程序提供。

## 备份和诊断

在「本地维护」备份管理记录。保管好 `manager\backups` 中同名的 SQLite 文件和 JSON 摘要。备份中含本机路径，请勿公开。数据库打不开时，完全退出软件，从开始菜单选择「恢复管理记录」或打开安装目录的 `Restore.exe`。程序检查摘要、数据库结构、完整性及外键，再切换到独立副本，保留原管理文件。恢复后重新核对所有资料。资料库原件、索引与研究输出需另外备份。

程序不自动上传运行情况。反馈问题可保存「诊断摘要」，先检查内容再自行提交。请勿附上完整日志、私人路径、原件或登录材料。

## English

Windows x64 release candidate for local data management and paged lookups. Download the `desktop-installer` artifact from a passing workflow. Match the executable SHA-256 with the job log. This build is unsigned. A private library and a legacy application archive are unnecessary for building or trying the sample. Access to research materials depends on the selected version, permission and source availability.

Exit via the application or notification area before upgrading. The Start menu includes removal and management recovery shortcuts. Back up the actual library separately. The installed `Uninstall.exe` removes the selected application version. Legacy portable editions have a separate, manifest-pinned tool. This candidate has been exercised on synthetic fixtures. Full recipient-side data acceptance is outstanding.
