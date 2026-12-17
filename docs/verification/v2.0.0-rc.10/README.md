# FishToxicology Desktop 2.0.0-rc.10

[安装与下载](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) · [原包与指南的构建证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815) · [下列记录的独立证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82729922) · [复核运行](https://github.com/Accsy7/fish-toxicology-research/actions/runs/50008261709)

## 发布后复核

GitHub 托管主机从公开下载页匿名取回四个附件。在 Windows Server 2025 和 2022 上使用同一份公开安装包，逐项核对安装后的 539 份文件，再用合成资料完成换机。原始安装包、指南、证明 ZIP 和摘要清单均保持不变。

| 范围 | 核对结果 | 下载原始记录 |
| --- | --- | --- |
| [公开下载](https://github.com/Accsy7/fish-toxicology-research/actions/runs/50008261709/job/154151049549) | 核对 4 个附件、标签、19 份构建记录和 3 张公开截图。安装包、指南、候选清单及内部摘要清单均通过在线、离线验签。 | [下载回执](public-desktop-release.json) |
| [生成端](https://github.com/Accsy7/fish-toxicology-research/actions/runs/50008261709/job/154154939137) | 登记 14 组来源，备份 15,112 份文件。ZIP 为 2,328,885,339 字节。 | [交接清单与归档摘要](sender.json) |
| [传输与接收](https://github.com/Accsy7/fish-toxicology-research/actions/runs/50008261709/job/154156845720) | HTTPS 传输中强制退出并破坏一个已保存分块。重开后复用 156.25 MiB 已核对数据，补取坏块，校验归档并拒绝错配的摘要与交接清单。 | [中断](interruption.json) · [续传](transfer.json) · [恢复](restored.json) |
| 移开原介质后重启 | 核对 22 个组件、34 张表、15,112 份文件，共 2,322,646,265 字节。10 项查询或原件回读通过，另有 14 个组件只核对文件。检查 CSV、XLSX、SQL、ZIP 并再做备份。 | [重启](restart.json) · [逐项回执](verification.json) |
| 分页与换盘 | 检查百万行查询、深页、缓存、清单末页和移开、替换、重新接入原盘。 | [本次托管性能](performance.json) |

每项回读和仅核对文件的项目分别见 `verification.json` 的 `report.checks` 和 `report.file_only`。耗时只反映本次托管主机和合成样本。这里没有个人资料库、真实接收机的验收或 Windows 可信发布者签名。真实交接还需[核对实际资料和回执](../../Desktop.zh-CN.md)。

## 如何验证

[原构建提交](https://github.com/Accsy7/fish-toxicology-research/commit/6b268e257efb0a36264d9996c41d57707799ccb0)对应安装包和指南。下面的命令只核对[复核工作流](https://github.com/Accsy7/fish-toxicology-research/blob/49c0fab2084cccc941afd335ab7234453ec0d9c3/.github/workflows/portable.yml)签发的八份记录和[摘要清单](SHA256SUMS.txt)。通过 GitHub 的 Download raw file 取得文件并保留原始字节，使用 [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify) 在该目录核对。

```powershell
$repo = 'Accsy7/fish-toxicology-research'
$commit = '49c0fab2084cccc941afd335ab7234453ec0d9c3'
$flags = @('--repo', $repo, '--source-digest', $commit, '--source-ref', 'refs/heads/fix/portable-v2',
           '--signer-workflow', "$repo/.github/workflows/portable.yml", '--deny-self-hosted-runners')
$names = @('public-desktop-release.json','sender.json','interruption.json','transfer.json','restored.json',
           'restart.json','verification.json','performance.json','SHA256SUMS.txt')
foreach ($file in $names) {
    gh attestation verify $file @flags
    if ($LASTEXITCODE) { throw "Verification failed for $file" }
}
```

[证明文件](provenance.jsonl) · [当次信任根快照](trusted-root.jsonl) · [证明地址](attestation-url.txt)。离线核对时使用可信渠道独立取得的根材料。安装包和指南请按[发布说明](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10)中的原始提交核对。

## English

The public installer, guide, proof archive and checksum list were downloaded without signing in. Two GitHub-hosted Windows servers installed the exact released EXE and independently verified 539 installed files each. The exercise covered a broken HTTPS transfer, resumption, rejection of mismatched handoff data, and recovery of 15,112 synthetic files after removing the source media. See [the transfer report](transfer.json) and [the receipt](verification.json).

The commands above verify the eight exercise records and their checksum list against the exercise commit. Use the [release instructions](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) for the original installer and guide. The current installer has no trusted Windows publisher signature. A real recipient must verify their own data separately.
