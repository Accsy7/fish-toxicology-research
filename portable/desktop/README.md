# FishToxicology Desktop 2

**Windows x64 · 2.0.0-rc.4 · 候选版**　[使用说明](使用说明.txt) · [原版功能核对](原版功能核对.md) · [托管构建](../../.github/workflows/portable.yml) · [旧便携版](../README.md) · [构建与维护](../windows/README.md)

桌面版可以独立安装。程序、管理记录、用户资料分开存放。安装时不下载研究数据库。程序本身不需要海外账户或本机 Python 环境。

## 获取、升级与退出

在通过检查的 [GitHub Actions 构建](https://github.com/Accsy7/fish-toxicology-research/actions/workflows/portable.yml) 中，取 `desktop-installer` 产物，解压并核对安装程序的 SHA-256 与同次 Windows 作业的 `APPROVED_TESTED_BYTES` 记录。不要把 GitHub 的产物 ZIP 摘要当成里面 EXE 的摘要。托管构建产物有保留期限，候选安装程序未签名。

- 从开始菜单打开 FishToxicology。浏览器访问本机服务。关闭标签页后任务仍可继续。要完全退出，选择页头或通知区域的「退出软件」。
- 升级前先备份管理记录和资料库。相同版本可重装，不同版本在独立目录并存，共用管理记录。一次只打开一个版本。若旧版无法识别新数据库结构，使用匹配版本或在恢复原备份后打开。
- 使用开始菜单、Windows 已安装的应用或安装目录的 `Uninstall.exe` 卸载。管理记录、断点、资料和自行保存的导出都会保留。
- 对旧便携版另用 `portable-removal-tool` 产物中的 `Uninstall.exe`。先预览并核对目录。工具只接受已登记的发行清单，只移除内容未变的程序文件。保留旧资料库、个人材料、数据清单、修改过的文件和未知文件。已登记 .10、.12 至 .15 和 .21 的特定清单。.16 至 .20 需在选择软件目录后点「选原 ZIP 核验」，选择本人保存的同版原始 ZIP。工具从已登记的原包只读比对发行清单，不解压或上传。没有匹配原包或清单时会停止。

| 存放内容 | 位置 |
| --- | --- |
| 程序及卸载、恢复入口 | `%LOCALAPPDATA%\Programs\FishToxicology\2.0.0-rc.4` |
| 管理记录、设置、日志和示例 | `%LOCALAPPDATA%\FishToxicology\Desktop2` |
| 个人资料库 | 用户指定文件夹下的 `FishToxicology-Library` |
| 新下载、索引、跨盘提示和断点 | 资料库内的 `.fish-v2`，移动时务必保留 |

## 桌面工作区

| 想完成的工作 | 从哪里开始 |
| --- | --- |
| 先看看界面 | 在 Downloads 打开示例库。它含虚构物质、观测和关系索引，便于试用，不能用于研究。 |
| 找一条记录 | 接入资料后在 Search 左侧选择物质、实验与性质、物种、指标、通路与蛋白或文献。顶部可按名称、类别、物种和资料类型检索。要搜索某一来源的原始字段，可从「来源与筛选」进入。 |
| 查实验或通路成员 | 在物质档案中点 Read evidence 查看实验条件与来源。通路详情可查成员，点有明确对应关系的基因或蛋白可回查通路。历史资料独立标注。 |
| 比较物质 | 在 Substances 跨页勾选至少两项，点 Compare 核对实验条件、数值、单位和出处。分栏比较默认每组 4 种。比较 CSV 只含已读取的非预测结果。 |
| 查关系 | 打开 Network 查看全库资料关系。详情页的 Network 直接定位记录或物质。详见下方三种范围和逐层展开入口。 |
| 查个人资料 | Search → Personal documents 导入、查看原文和备份。按页码、行号或工作表位置查阅。扫描件不执行 OCR。关键词检索无需模型。 |
| 管理资料 | Data & versions 下有整库下载、收录范围、来源与批次、本地维护。右上角 Tasks 可查任务、错误原因、重试和导出位置。 |

## Network 从哪里看

在顶部打开 **Network**。左侧是全库目录的当前切片，右侧「网络工具」中可查找对象、调整画布和切换范围。先在「观测内物质」按编号或名称检索，选中一项，点「展开关系」。点右侧的记录编号可追到具体观测，再用「查看来源记录」核对来源表。只定位到索引的对象会标明「关系索引」。

| 需要看什么 | 入口 | 数量含义 |
| --- | --- | --- |
| 全库资料间的联系 | Network → 探索关系 | 按四类观测分层取样，结合物种、通路及成员目录。右侧 12 项表示可识别的模块。数字是当前画布已加载的对象数，不能相加当作全库总数。 |
| 完整观测关系 | 网络工具 → 资料范围 → 打开完整观测关系图 | 需要配套的完整观测索引。可切换显示层级、聚焦对象并回查来源。完整观测索引只覆盖观测及对应实体。 |
| 当前记录或一组结果 | 在档案、实验详情点 Network，或点检索列表的「···」 | 默认按类型合并，双击分组展开。可勾选对象、隐藏资料类型、查看原始记录。导出前看清进度、已读数量和显示限制。 |
| 其他表、逐层展开 | 画布上方「···」→ 按表查看关系 → 逐层展开与布局 | 按批读取邻域，可框选、固定、撤销和恢复布局。表格模式下的分组、分页和加载进度与全库图分开。 |

**PNG 只保存当前画面。** 全库图的「画布设置」支持导入和导出布局。筛选图的「导出」可取关系 JSON、CSV 和图片。需要可还原的数据文件时，请使用整库 ZIP。

关系图中的连线、距离和节点大小不代表因果、风险或效应量。比较按原单位并列展示。不同来源的同名物质、盐型、混合物和制剂需要独立核对。跨表匹配使用可用的主标识和文字字段，每张表先返回最多三条预览。

## 文件清理后如何恢复

1. 退出旧版并保留原件、原目录结构、清单、下载分片和个人材料。有 `.fish-intake.json` 时选择「接入已有资料库」，指定资料库或其上级。只剩零散文件时，在既有文件夹下「新建资料库」。
2. 在 Downloads 中先「检查已有资料」。如保留 .21 原包，点击「导入 .21 清单」，从 ZIP 中只提取六份指定且摘要匹配的清单。也可以接入已解压的 .21 目录。程序不会运行旧版代码。清单不包含已丢失的原件。
3. 基础库发布归档走「基础分发库」。公开版可查看缺件、按批在浏览器下载，再选择放置附件的目录。个人历史版按同版清单识别。已展开的旧资料用「接入旧版资料」按组预览，核对需要复制的容量，再确认。接入会登记管理记录、资料库标识和必要的索引。原查询数据只读。
4. 个人文献单独核对。同义词原件为无表头 gzip，每行由正整数 CID、制表符、名称组成。若 ECOTOX 拒绝访问，可以选择有权使用的原始日期 ZIP 及可信 SHA-256。
5. 点击「检查并补齐」选择公开来源。先核对、再按顺序获取和建索引。已接入的来源只有主动勾选才会重新获取。可停止整批或单项，在任务记录中查看具体原因并重试。发布方已换版时重新发起获取。独立归档只核验摘要，需按对应来源建库后才可查询。
6. 退出重开后分别核对物种标识、同义词和 CID、结构原件、图上对应记录、文献和导出。管理记录与资料库分别备份。软件显示「已检查」或示例查询成功无法证明整库已经验收。

## 怎样选导出格式

| 用途 | 入口和结果 |
| --- | --- |
| 从当前目录导出 | Search → Export 可以导出当前页、全部匹配、已选物质或整库。选「更多格式与版本」回到 Downloads。 |
| 带走当前数据 | Downloads → Current library →「导出当前库」。完整 ZIP 包含启用版本的已登记原件、索引、相对路径和摘要。按原样存储，预留至少与原件总量相当的空间。任务完成后另行保存 SHA-256，目标库用「恢复整库 ZIP」核对、另存、切换。 |
| 保留一个原库 | SQLite only 可选单个数据库文件。若要保留配套分片、文献或索引，请用完整 ZIP。 |
| 分析可读表 | Excel workbook 和 SQL export 默认覆盖已接入的可读源表，排除重复的派生视图。也可勾选表、导出全部筛选结果或当前页。单表可设起始行，可限制总条数。Excel 分工作表并保留原始记录，SQL 写入 `catalog_records`，含来源及逐行 JSON。 |
| 明细与参考文件 | Supporting files 可取 CSV、字段字典、空表结构或文件清单。没有资料库时可从本人 .21 ZIP 核对并取回随包发行参考文件。原版参考文件描述发行内容，当前清单反映本库启用版本。 |
| 浏览某个组件 | 文件清单按来源、状态、大小和路径查找。所选文件 ZIP 只打包指定文件，不能作为完整备份恢复。 |
| 个人文档 | 文档备份保留原件及摘要，可从新版或 .21 文档 ZIP 重建索引。原模型设置和旧向量不作为恢复授权。 |

任务式导出写入资料库内的 `.fish-v2\exports`，可在 Tasks 打开目录。快速查询本页、比较 CSV、PNG、布局及参考文件由浏览器保存。整库 ZIP 不包括软件、任务历史、旧版本、未登记文件、管理记录和下载断点。请另存这些材料及私有工作区。保留可信归档和对应 SHA-256，导入前先核对来源。有个人资料的导出请私下保存。

## 支持范围

获取前可以点「联网估算空间」。只读取公开目录、清单和少量文件头，计算新库参考用量。PubChem SDF 仅显示原件的近似大小及运行余量，另需计算索引和临时空间。复用已有文件会影响实际下载量。对已有原件的核对不需要联网估算。

| 资料 | 能力与边界 |
| --- | --- |
| 基础库 | 公开分发库 399 项，配套身份别名须独立取得授权。个人历史版按原始介质核对 400 项。实际启用范围以已核验文件为准。 |
| 同义词 | 原件核对、分桶索引、名称反查。保留来源声明，不自动合并化学品身份。 |
| PubChem SDF | 属性投影、CID 定位、单条原件导出。更新时核对同名分片和原索引。 |
| PubChem BioAssay | CID 或 AID 查询，保留撤销与证据分类字段。 |
| EPA ECOTOX | 鱼类试验结果查询。来源拒绝访问时可从获准的本地归档导入。 |
| Reactome 和 GOA | 斑马鱼通路、层级及注释。不能代替目标物种的实验依据。 |
| 个人资料 | .21 清单匹配的 PDF、HTML、XML 可解析。个人文档还可导入 TXT、MD、CSV、TSV、XLSX 和 PDF。仅在明确配置并同意后向本机服务提交片段或检索词。 |

原整库清单的 14 类中有 5 类具备上述在线获取路径。基础库、EPA ToxVal、全文、本地 KEGG、分子来源、原始资料、重建来源、来源目录、ToxRef 仍依赖特定材料或授权。旧研究工具的全部功能没有迁入这个客户端。请保留原来的研究环境。安装包不含这些来源，也不会自动开展分析或更改研究结论。

使用资料时区分示例及实际版本。请保留来源、原始编号与论文引文，遵循各来源许可。[第三方说明](../../THIRD_PARTY_NOTICES.md) 与安装目录的许可文件随程序提供。

## 备份和诊断

在「本地维护」备份管理记录。保管好 `manager\backups` 中同名的 SQLite 文件和 JSON 摘要。备份中含本机路径，请勿公开。数据库打不开时，完全退出软件，从开始菜单选择「恢复管理记录」或打开安装目录的 `Restore.exe`。程序检查摘要、数据库结构、完整性及外键，再切换到独立副本，保留原管理文件。恢复后重新核对所有资料。资料库原件、索引与研究输出需另外备份。

程序不自动上传运行情况。反馈问题可保存「诊断摘要」，先检查内容再自行提交。请勿附上完整日志、私人路径、原件或登录材料。

## English

Windows x64 release candidate for local data management, cross-table search, substance comparison, interactive networks, versioned exports and whole-library backup. Download the `desktop-installer` artifact from a passing workflow. Match the executable SHA-256 with the job log. This build is unsigned. A private library and a legacy application archive are unnecessary for building or trying the sample. Access to research materials depends on the selected version, permission and source availability.

Exit via the application or notification area before upgrading. The Start menu includes removal and management recovery shortcuts. Back up the actual library separately. The installed `Uninstall.exe` removes the selected application version. Legacy portable editions have a separate, manifest-pinned tool. This candidate has been exercised on synthetic fixtures. Full recipient-side data acceptance is outstanding.
