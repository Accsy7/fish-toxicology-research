# FishToxicology Desktop privacy policy

[简体中文](#桌面版隐私政策) · [Code signing policy](CODE_SIGNING.md) · [User guide](docs/Desktop.en.md)

## What stays on the computer

The Windows desktop app runs its browser interface on the loopback address `127.0.0.1`. No project account is required. Installation does not fetch a research library. The app does not automatically send usage analytics, crash reports, personal documents or database contents to the maintainers or a signing service.

Library files, indexes, partial downloads, task history, settings and diagnostic records are kept locally. Records may include file paths, search terms and source identifiers. Your browser may keep history and downloads. Exports and backups can contain private research material. Choose a private folder and check whether it syncs to another service. Uninstalling keeps the library and management records. Review and back up what you need before manually removing data, exports and backup copies.

## When information leaves the app

- **Source checks and downloads.** Requesting a size estimate, checking a source or starting or resuming a download can contact the selected provider. The provider and any proxy you use can receive connection information such as your IP address, request time, requested resource identifiers and byte ranges. The app may retry a request. Providers have their own notices, including [Harvard Dataverse](https://support.dataverse.harvard.edu/harvard-dataverse-privacy-policy), [NCBI / PubChem](https://www.ncbi.nlm.nih.gov/home/about/policies/), [US EPA / ECOTOX](https://www.epa.gov/privacy/privacy-and-security-notice), [Reactome](https://reactome.org/about/privacy-notice) and [EMBL-EBI / GOA](https://www.ebi.ac.uk/data-protection/privacy-notice/embl-ebi-public-website/).
- **Optional semantic search.** If you explicitly enable embeddings, document passages and queries go to the service you select on this computer. The app connects only to loopback for this feature. Check that service’s logging, retention and network settings before using it with private material.
- **Links and support.** Following a link sends a browser request to that site. Downloads, issues and security reports on GitHub are covered by [GitHub’s privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). Signing-service links are subject to [SignPath’s privacy policy](https://signpath.io/privacy-policy). Neither a SignPath account nor an upload to SignPath is needed to use the app. Windows, your browser, security software and any sync service operate under their own settings.

Diagnostics are shared only when you choose to send them. Use the example library and redact names, paths, tokens, logs and private data before [opening a public issue](https://github.com/Accsy7/fish-toxicology-research/issues/new/choose). [Report privacy or security incidents privately](SECURITY.md).

## 桌面版隐私政策

桌面版通过本机地址 `127.0.0.1` 打开界面，无需注册。安装时不下载研究库。应用不会自动向维护者或签名服务发送使用统计、崩溃报告、个人文献及数据库内容。

资料库、索引、下载分片、任务历史、设置和诊断记录保存在本机，可能包含路径、查询词和来源标识。卸载会保留资料库与管理记录。浏览器可能保留历史和下载文件。请检查导出、备份和云同步位置，确认有可用备份后再按需手动清理。

- 估算、检查来源、下载及续传会连接所选数据提供方，失败时可能重试。来源站点及所用代理可能收到 IP 地址、时间、资源标识和请求范围。具体政策见上方各来源链接。
- 主动启用语义检索后，文献片段和查询词会发给你选择的本机服务。请先核对该服务的日志、留存和联网设置。
- 打开外部链接、下载程序和提交反馈适用相应网站的隐私政策。使用软件无需注册 SignPath 或向其上传资料。系统、浏览器、安全软件及同步工具按各自设置运行。

分享诊断前请预览并去除姓名、路径、凭据、完整日志及私人数据。普通反馈尽量使用示例库复现。[私密反馈隐私或安全问题](SECURITY.md) · [代码签名政策](CODE_SIGNING.md) · [使用指南](docs/Desktop.zh-CN.md)
