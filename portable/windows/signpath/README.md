# Windows signing with SignPath Foundation

[Code signing policy](../../../CODE_SIGNING.md) · [Privacy policy](../../../PRIVACY.md) · [Windows checks](../验证与签名.md) · [Workflow](../../../.github/workflows/portable.yml)

**Off by default.** The public [2.0.0-rc.10 installer](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) is unsigned. This directory holds project-side templates for review. It does not indicate approval, a provisioned account, a trusted signature or a successful exchange with SignPath. There are no private keys in this workflow.

## What the reviewer can inspect

- [MIT license](../../../LICENSE), [third-party notices](../../../THIRD_PARTY_NOTICES.md), [dependency inventory](../desktop_inventory.py), [public release source](https://github.com/Accsy7/fish-toxicology-research/tree/v2.0.0-rc.10/portable) and [recovery records](../../../docs/verification/v2.0.0-rc.10/README.md).
- [Program build](../package_desktop.py), [installer recipe](../setup.iss), [fixed file list and verification](../signpath.ps1), [version checks](../check_file_versions.ps1).
- Two separate GitHub workflow artifacts. [payload.xml](payload.xml) covers six files. [installer.xml](installer.xml) covers only the final installer. Each requires a matching product name and the same product version. The version parameter comes from the build manifest. No wildcard, uploaded user file, personal library or stand-alone third-party executable is eligible.

| Request | Name inside the ZIP | Destination |
| --- | --- | --- |
| 1 | `FishToxicology.exe`, `Restore.exe`, `Uninstall.exe` | Desktop launcher, recovery tool and removal entry point |
| 1 | `Picker.exe` | `software/app/Picker.exe` |
| 1 | `LegacyUninstall.exe` | Separate legacy removal utility, excluded from the desktop installer |
| 1 | `NativeUninstaller.exe` | Project-specific [Inno uninstaller](https://jrsoftware.org/inno-setup/documentation/topic_setup_signeduninstaller.htm), installed as `maintenance/unins000.exe` |
| 2 | `Setup.exe` | `FishToxicology-Setup-<version>-x64.exe` |

For each request, check the commit and run, exact file list, product identity and hashes. Never approve automatically. Inno uses its own engine file version for the native uninstaller. The product name, binary product version and display version must still match. The second compilation embeds the signed native uninstaller and the updated program hashes. The signing job verifies the timestamp, full publisher subject, Windows trust chain and original file contents. Independent clean Windows jobs recheck the results before use.

## 开通前

1. 按[基金会条件](https://signpath.org/terms)核对开源许可、团队双重验证、外部贡献审核和人工审批人。收到正式批准后，先向基金会确认上述七个文件的签名范围，特别是 Inno 生成的卸载组件和独立旧版工具。若范围不符，暂停接入并修订文件清单与构建方式。
2. 依照[官方 GitHub 配置](https://docs.signpath.io/trusted-build-systems/github)，在 SignPath 中绑定本仓库、工作流和受保护的 `main`，限定 GitHub 托管主机并拒绝旧运行重试。如需审计访问，仅向此仓库授权[官方 GitHub App](https://github.com/apps/signpath)。部署前审阅权限。
3. 在 SignPath 建立两份[文件配置](https://docs.signpath.io/artifact-configuration/examples)，分别核对上方 XML、版本参数和文件限制。签名策略要求每次人工批准。用于提交的服务账号只给提交权限。先用服务端允许的验证流程核对配置和 Windows 资源字段，禁止为通过检查而放宽文件、名称或版本限制。
4. 将审核通过的源码、构建脚本及工作流集成到受保护的 `main`。在 GitHub 配置 `windows-signing` 环境，只允许该分支并要求审核。环境审核与两次签名审核各自生效。工作流还会按[本次运行的审批记录](https://docs.github.com/en/rest/actions/workflow-runs#get-the-review-history-for-a-workflow-run)复核环境名、批准状态和 Accsy7 的账号 ID。缺少记录时停止。审批前核实当前提交、产物、文件列表和版本。审批后再次核对受保护分支与标签。分支变化或同名标签已存在时停止。

## 获批后的设置

| 位置 | 键 | 内容 |
| --- | --- | --- |
| GitHub 仓库变量 | `FISH_SIGNING_PROVIDER` | `signpath`。不会同时使用微软签名作业。 |
| GitHub 仓库变量 | `FISH_PUBLISHER` | 获批证书的完整 Subject，须逐字匹配。不要猜测证书名称。 |
| 环境变量 | `SIGNPATH_ORGANIZATION_ID` | 获批组织的 UUID |
| 环境变量 | `SIGNPATH_PROJECT`、`SIGNPATH_POLICY` | 项目和人工签名策略的 slug |
| 环境变量 | `SIGNPATH_PAYLOAD`、`SIGNPATH_INSTALLER` | 两个不同的文件配置 slug |
| 环境 Secret | `SIGNPATH_API_TOKEN` | 在 `windows-signing` 中填写提交令牌，仅传递给固定提交的[官方 Action](https://github.com/SignPath/github-action-submit-signing-request/commit/f6fab66967157cd0cb21458b70a4dcf0d0c273eb)。不要发到聊天、Issue、日志或代码里。 |
| GitHub 仓库变量 | `FISH_SIGNPATH_SCOPE_VERIFIED`、`FISH_ENABLE_SIGNING` | 完成上述核对后才依次设为 `true`。关闭时先撤销 `FISH_ENABLE_SIGNING`。 |

使用后续新版本并保留 rc.10 原件。由仓库所有者在 `main` 手动运行 `Portable library checks`，选 `qualification=full` 和 `windows_signing=true`。先后在 SignPath 审核两次申请，每次工作流最多等待 30 分钟。失败时先在 SignPath 核对未决请求，确认已拒绝或失效，避免重复提交。工作流不自动发布。用签名后的实际文件重新生成并核对摘要、说明和 GitHub 证明，再做接收机整库验收。

## 没有账号时的核验

在原仓库桌面分支的提交说明使用 `[signpath-check]`。GitHub 托管的临时 Windows 主机以短期不可导出的测试证书演练两轮交接，核对 XML 允许名单、版本、退回文件、篡改样本和安装卸载。仅保存 `signpath-offline-rehearsal` 中的 JSON 回执。该步骤不请求 SignPath、不添加信任根、不发布演练安装包。服务端许可、配置和真实签名仍需获批后验证。
