# FishToxicology Desktop 2.0.0-rc.9

[安装与下载](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.9) · [安装包和指南的构建证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82597407) · [本页两份记录的来源证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82689377) · [托管运行](https://github.com/Accsy7/fish-toxicology-research/actions/runs/49983369370)

## 公开预发布后的复核

2026-12-17（UTC）在 GitHub 托管环境中使用已发布的 rc.9。四个发布附件和标签保持原样。这一页单独保留后续核对结果。

| 范围 | 核对结果 | 记录 |
| --- | --- | --- |
| [访客下载](https://github.com/Accsy7/fish-toxicology-research/actions/runs/49983369370/job/154069539726) | 从公开地址匿名取回安装包、指南、原始证明 ZIP 和摘要清单，核对标签、4 个附件、15 份记录及 2 张首页截图。安装包、PDF、候选清单和内部摘要清单均通过在线和离线验证。 | [公开附件](public-desktop-release.json) |
| [PubChem 结构数据](https://github.com/Accsy7/fish-toxicology-research/actions/runs/49983369370/job/154069729520) | 在 Windows 上安装同一份 EXE，用其读取器依次读取 Compound 的 CURRENT-Full/SDF 目录中全部 **359 份压缩文件，共 109.00 GiB**（117,036,139,821 字节）。逐件与来源提供的 MD5 比对并计算 SHA-256。核对前后目录一致。 | [分片清单](structures.json) |

本次用时约 80 分钟，每次读取一份文件，速率上限为 24 MiB/s。首片在 8 MiB 处分段续读。各片探测和传输共重试 0 次。只保留文件信息、计数和摘要。检查范围限于当次目录中的压缩分片，未解压建索引，未核验其他数据集、个人资料库或实际接收机。MD5 用于核对来源目录中的内容。安装包仍未取得 Windows 可信发布者签名。

## 核对原始字节

用 GitHub 的 Download raw file 下载 [structures.json](structures.json)、[public-desktop-release.json](public-desktop-release.json) 和 [SHA256SUMS.txt](SHA256SUMS.txt)，保留原始换行。使用 [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify) 按[复核工作流的提交](https://github.com/Accsy7/fish-toxicology-research/blob/463a347bb5e28d730f293017ca1886dd4e581e98/.github/workflows/published.yml)逐件核验。

```powershell
$repo = 'Accsy7/fish-toxicology-research'
$commit = '463a347bb5e28d730f293017ca1886dd4e581e98'
$flags = @('--repo', $repo, '--source-digest', $commit, '--source-ref', 'refs/heads/fix/portable-v2',
           '--signer-workflow', "$repo/.github/workflows/published.yml", '--deny-self-hosted-runners')
foreach ($file in @('structures.json','public-desktop-release.json','SHA256SUMS.txt')) {
    gh attestation verify $file @flags
    if ($LASTEXITCODE) { throw "Verification failed for $file" }
}
```

离线核验时使用[原始证明](provenance.jsonl)和从可信渠道独立取得的根材料。目录保留[当次根材料快照](trusted-root.jsonl)与[证明地址](attestation-url.txt)。请勿把与待验文件一起下载的快照作为唯一信任依据。安装包及指南使用[原始构建的提交](https://github.com/Accsy7/fish-toxicology-research/commit/050c5c2d2ea6a3cf11e55912e49316f9a56a3207)，核验命令见[预发布说明](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.9)。

## English

An unauthenticated client retrieved all four [prerelease assets](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.9) and checked their hashes. A separate Windows runner used the published installer to read **359 of 359 compressed PubChem Compound CURRENT-Full/SDF files** (109.00 GiB), match every publisher MD5 and record each SHA-256. The directory matched before and after the run. Only metadata and digests were retained.

The check covers that SDF snapshot. Decompression, indexing, other datasets and any private receiving machine remain outside its scope. The PowerShell example verifies the two reports and their checksum list. Use the original release instructions for the installer and the guide. The installer has no trusted Windows publisher signature.
