[简体中文](Desktop.zh-CN.md) · [Home](../README.md)

# FishToxicology Desktop guide

**Windows x64 · [2.0.0-rc.10 prerelease](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10)**　[Installer](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Setup-2.0.0-rc.10-x64.exe) · [Illustrated guide](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Guide-2.0.0-rc.10.pdf) · [Checksums](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/SHA256SUMS-2.0.0-rc.10.txt) · [Verification records](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Verification-2.0.0-rc.10.zip)

Check the installer’s SHA-256 and [GitHub build provenance](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815) before installing. This prerelease has no trusted Windows publisher signature. Windows may show “Unknown publisher”. Stop if the digest or source is unexpected. Keep system protections enabled.

[Code signing policy](../CODE_SIGNING.md) · [Privacy policy](../PRIVACY.md)

Open PowerShell in your download folder. Run `Get-FileHash .\FishToxicology-Setup-2.0.0-rc.10-x64.exe -Algorithm SHA256` and compare the result with the installer line in Checksums above. To verify the build workflow and source revision, follow the [release instructions](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10).

Installer SHA-256 is `0367ad2a2bc22f0ee46fff280fd30a7f435e0163de26efb2261b7e6656977f65`. The [original build](https://github.com/Accsy7/fish-toxicology-research/actions/runs/49990660727) and [independent verification](https://github.com/Accsy7/fish-toxicology-research/actions/runs/50000658648/job/154129553851) cover the installer, guide and 19 records. The `public_release: false` field describes the build before manual publication. The desktop uninstaller is bundled in Setup. The separate legacy tool listed in the manifest is unnecessary.

[Post-release checks](verification/v2.0.0-rc.10/README.md) used the public download on two Windows servers to recover 15,112 synthetic files. Verify your own library after removing the backup media and reopening it.

## First query

1. Run the EXE, then open FishToxicology from the Start menu. The app opens a local page in your browser. It runs without a separate Python installation or AI client. Most controls are in Chinese.
2. Choose **打开示例库** to open the example. In Search, open **示例物质 A** for conditions and sources. Select two substances and click Compare. The example contains synthetic records for practice.
3. In Network, select an object, expand its connections and open a source record. The overview uses a sample. Choose 筛选关系 to filter observations, find shared connections across two to six substances or save your exploration in 画布设置. Node positions and edges alone tell you nothing about causality, effect size or risk.
4. For your own data, go to Data & versions → Downloads. Create a library, attach an existing one or restore a full ZIP. Choose a writable folder outside the program directory.

## Choosing data

Research data is separate from the installer. Use **检查已有资料** to check existing files first. Choose **检查并补齐** to select sources and estimate space before downloading. The app offers online acquisition for five of the fourteen categories in the legacy inventory.

| Need | Source | First check |
| --- | --- | --- |
| Names and identifiers | PubChem synonyms | Look up a full name in Quick search. Verify the chemical identity. |
| Chemical structures | PubChem SDF | Look up a CID. Shards and indexes can be large. |
| Activity | PubChem BioAssay | Look up a CID or AID, then check assay conditions and record status. |
| Fish experiments | EPA ECOTOX | Search for a species or chemical. Check endpoint, unit and duration. |
| Zebrafish pathways and annotations | Reactome and GOA | Look up pathways or gene annotations. Check species coverage. |

- Start with one relevant source. Allow 15 GiB of headroom per destination volume for a sequential batch, plus downloads, indexes and temporary space. Refresh estimates after a version or disk change.
- When an estimate fails, retry that source or proceed with the available ones. If a publisher denies access, check availability and permissions. For ECOTOX you can supply a permitted original dated ZIP and an independently trusted digest. After an interruption, open **任务记录** to review or resume. Keep the original directory and `.fish-v2` intact.
- The base library, full text and other legacy collections require specific materials or permissions. Use **接入基础分发库** with a matching manifest and archives. A legacy manifest alone cannot restore deleted originals. See [recovery notes](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/desktop/README.md) and the [offline synonym tool](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/SYNONYMS.md).
- Keep versions, identifiers and references with your results. Check each provider’s terms and redistribution rights before sharing.

If a proxy or a network portal requires sign-in, complete that step on the network first. Check your connection for DNS failures. For a certificate or TLS error, keep the checkpoint and check the source and system clock. Keep certificate validation enabled.

## Existing files and history

The library check lists optional sources separately from missing or damaged registered files. For large libraries, pages sorted by file name or source show the size of the current page. Select **统计总大小** to measure all matches. In a retained revision you can select files across pages and export them without switching your active revision. Check the revision and selection count before exporting. Use a full backup for migration.

## Backup, migration and removal

- **Data.** Choose **备份当前库** in a personal library and save the full ZIP on another disk. In Tasks, select **保存交接清单**. Keep this JSON or the original SHA-256 separately from the ZIP. The JSON contains versions, scope, counts and digests. It cannot authenticate the sender. The ZIP covers registered active files and indexes. Back up history, unfinished downloads, unregistered files, management records and study outputs separately. Tables, one SQLite database and selected files do not restore a library.
- **Recovery.** Choose **恢复整库 ZIP** in an empty destination library. Select **使用交接清单** or paste the separately saved SHA-256. Check the file name, components, omissions and destination. If you resume an interrupted restoration, allow space for a new copy in case a damaged one needs to be preserved. After restoration, exit completely, disconnect the backup medium, reopen the app and select Local tools → **核验当前库**. Check familiar records, documents and exports as well. Checks sample actual records in the active library. Only matching backups can repair individual damaged files. Retain originals until recovery is confirmed.
- **Moving to another drive.** In Local tools choose **迁移资料库**. Check the target and estimated space. The app copies active files and eligible checkpoints, then verifies the copy. Choose **切换到新库** to switch. The original stays in place.
- **Upgrades.** Back up your library and management records separately, then exit before upgrading. Keep each management backup’s matching `.sqlite` and `.json` files together. Application versions install separately and share management records. Open one at a time. If an older version cannot read a newer management schema, use the matching software and your pre-upgrade backup. Review the [version notes](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/desktop/README.md).
- **Exit and removal.** Closing the browser can leave tasks running. Choose **退出软件** in the header or notification area. Uninstall through Start, Windows Installed apps or `%LOCALAPPDATA%\Programs\FishToxicology\2.0.0-rc.10\Uninstall.exe`. User data and management records remain. See [legacy portable editions](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/README.md) for older distributions.

## Check a returned receipt

1. Store the full backup ZIP and the handoff JSON from **保存交接清单** separately. Agree which sources and additional files are needed.
2. After recovery, quit, disconnect the backup medium and reopen the receiving library. Run **核验当前库**. Check file counts, component versions, restart and readback results, then choose **保存回执**. Return this JSON privately.
3. On the sending computer, open **本地维护 → 资料备份 → 核对回执**. Choose the original handoff and the returned receipt, then expand the version, time and digest. The browser compares both files locally. It also indicates when only a digest was used during recovery.
4. Open a familiar record, an included document and its source connections. Check agreed exports. An archive alone allows only an integrity check. Keep originals if a restart is pending, anything is missing or any check failed. A receipt does not authenticate the sender.

<details>
<summary>See the receipt comparison using synthetic files</summary>

![Comparing a handoff and a receipt locally](assets/desktop-handoff.png)

</details>

## Support and feedback

The desktop app and the AI plugin have separate releases. Desktop maintenance prioritizes the current public Windows x64 prerelease. Check its [release notes](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) for changes, tested scenarios and limitations. Older builds are retained for migration reference. Check the recorded upgrade and rollback paths for each build.

[Report an app issue, data issue or feature request](https://github.com/Accsy7/fish-toxicology-research/issues/new/choose). Use the example library for reproduction where possible. Diagnostics stay local by default. Preview the summary under Local tools and share only the necessary version, error code and task state. Leave private paths, research material, account details, full logs and backups out of public reports. [Report a security issue privately](https://github.com/Accsy7/fish-toxicology-research/security/advisories/new).
