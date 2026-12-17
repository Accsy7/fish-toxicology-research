<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# FishToxicology 桌面版

在自己的电脑上检索鱼类毒性资料，对照物质与实验条件，沿关系图回到来源记录。支持表格导出和整库备份。

**[下载 Windows x64 安装包 · 2.0.0-rc.10](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Setup-2.0.0-rc.10-x64.exe)**　·　[图文指南](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Guide-2.0.0-rc.10.pdf)　·　[资料获取与恢复](docs/Desktop.zh-CN.md)　·　[发布说明](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10)

这是预发布版，界面以中文为主。只需下载 EXE，安装后可直接打开示例库。研究资料按需另行获取。新版支持[本地核对接收回执](docs/Desktop.zh-CN.md#核对接收回执)，并细化了管理备份和网络异常提示。

安装包和图文指南均有 [GitHub 构建证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815)。安装包尚无 Windows 可信发布者签名。安装前请核对 [SHA-256](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/SHA256SUMS-2.0.0-rc.10.txt)。可下载[验证证明包](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Verification-2.0.0-rc.10.zip)。

[代码签名政策 · Code signing policy](CODE_SIGNING.md) · [隐私政策](PRIVACY.md)

![示例库的 Network 关系图。选择物质或观测，再沿连线查看对应记录](docs/assets/desktop-network.png)

<details>
<summary>在 Search 里筛选、比较和导出</summary>

![示例库的物质目录，包含物种和资料类型筛选器、来源编号以及导出入口](docs/assets/desktop-search.png)

打开「示例物质 A」查看详情，或勾选两种物质后点 Compare。示例库使用合成记录，供熟悉操作。Network 概览只显示部分关系，判断实验条件时请核对原始记录。

</details>

[桌面版源码](https://github.com/Accsy7/fish-toxicology-research/tree/v2.0.0-rc.10/portable/desktop) · [备份与迁移](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/desktop/README.md) · [使用反馈](https://github.com/Accsy7/fish-toxicology-research/issues/new/choose)

---

## AI 研究插件 · 1.5.1-rc.1

需要在 AI 客户端开展研究时，使用下方独立插件。桌面版可单独使用。

<p align="center">
  <img src="docs/assets/research-cover.png" alt="鱼类毒性研究插件 · Fish Toxicology Research Plugin" width="100%">
</p>

<p align="center">
  <strong><a href="https://github.com/Accsy7/fish-toxicology-research/releases/download/v1.5.1-rc.1/fish-toxicology-research-software-1.5.1-rc.1.zip">下载 AI 研究插件 ZIP</a></strong>　 /　
  <a href="https://github.com/Accsy7/fish-toxicology-research/blob/main/docs/装载教程.md">装载教程</a>　 /　
  <a href="docs/工作原理.md">工作原理</a>
</p>

面向**鱼类与有机污染物毒性研究**的AI插件，集成SQLite数据库、数据库前端、AI分析与计算工具，用于风险比较和实验代表物选择。

> **研究插件预发布版 1.5.1-rc.1。** 软件与 skill 已纳入检索、条件保留和完成检查修复；0.4.2 数据组件与 1.13.1 独立前端另行绑定，不随软件包安装。1.5.0 完整工作包继续保留为历史版本。详见[安装与更新](INSTALL.zh-CN.md)。

### 插件组成

<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/workflow-mobile.svg">
  <img src="docs/assets/workflow.svg" alt="SQLite数据库与前端：化合物 / 实验效应 / 蛋白质。AI分析：风险分组 / 实验代表物。计算工具：数据查询与计算记录核查。" width="100%">
</picture>

AI结合研究资料、实验条件和反证，提出可检验的预测。

### 开始一个课题

1. **准备项目。** 下载并解压软件包，另建自己的课题文件夹。
2. **装载插件。** 按[教程](https://github.com/Accsy7/fish-toxicology-research/blob/main/docs/装载教程.md)选择客户端，将包内`toolkit/INSTALL.md`交给AI：**“把这个研究工具接入当前项目。”**
3. **提出研究问题。** 说明物种、候选物和关注的效应，附上已有资料或实验安排。例如：

   > 研究双酚类对斑马鱼的雌激素相关毒性，以BPA为参照，比较风险并选出实验代表物。

成果存入课题目录的`research/`。下次打开同一项目即可继续。

### 研究成果

| 科研图版 | 分析工作簿 | 交互报告 |
| :--- | :--- | :--- |
| SVG · PDF · PNG<br>图注与对应数据 | 00—07 XLSX<br>预测、依据与实验记录 | 网页概览与逐物质详情<br>筛选、来源与文件下载 |

<details>
<summary><strong>下载内容与适用范围</strong></summary>

- **1.5.1-rc.1 软件包**包含 skill、查询与导出程序、模板、客户端适配文件和 Excel 依赖。**0.4.2 数据组件**与已认可的 **1.13.1 独立前端**另行绑定；1.5.0 完整包保留在历史 Release。
- 资料库收录化合物身份与结构、实验条件与效应、基因与蛋白及来源记录。新增课题按实际范围补充资料。
- 工具提供查询取证、计算记录核查、绘图和导出。分子对接等专项计算由AI根据适用性另行配置。

</details>

### 插件更新记录

增加来源检索诊断，逐记录保留实验条件，并明确核对研究目标完成情况。通过 `--catalog` 绑定独立的 0.4.2 数据修订；软件更新保留研究、数据库和独立前端设置。本版用于科研试用，工程回归与新课题科学验证分别记录。

[版本说明](CHANGELOG.md) · [安装与更新](INSTALL.zh-CN.md)

## 许可证

代码采用 [MIT](LICENSE)；研究说明、文档、图示和模板采用 [CC BY 4.0](LICENSES/CC-BY-4.0.txt)；数据库编排采用 [ODC-By 1.0](LICENSES/ODC-By-1.0.txt)。代码示例采用 MIT，数据库中的原创说明文字采用 CC BY 4.0。第三方内容保留各自的[许可与署名](THIRD_PARTY_NOTICES.md)。
