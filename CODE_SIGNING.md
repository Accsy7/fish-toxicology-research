# Code signing policy

[简体中文](#代码签名政策) · [Download and verify](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10) · [Privacy policy](PRIVACY.md)

**FishToxicology Desktop 2.0.0-rc.10 is unsigned.** No SignPath certificate has been granted for this release. The [GitHub build attestation](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815) links the installer to the build. It does not verify a Windows publisher. Keep Windows protections enabled and stop if a digest or source is unexpected.

## Scope of the application

We applied to [SignPath Foundation](https://signpath.org/) on 17 December 2026 for future Windows builds. Approval is pending. The following credit applies **only to future releases explicitly identified as signed through this program**.

> Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/)

- Only project-owned Windows programs and installers built by GitHub Actions from reviewed [public source](https://github.com/Accsy7/fish-toxicology-research/tree/fix/portable-v2/portable) qualify for a request. The [rc.10 sources](https://github.com/Accsy7/fish-toxicology-research/tree/v2.0.0-rc.10/portable) remain available separately.
- The signing configuration must restrict file names, product name (FishToxicology Desktop) and the matching product version for the build. Never submit arbitrary binaries, user data or credentials. [Upstream components](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/THIRD_PARTY_NOTICES.md) may remain inside the installer under their own licenses. They must not receive our project signature.
- Before enabling signing, require multi-factor authentication for team access to GitHub and SignPath and verify the role assignments below. A successful build alone cannot authorize a signature.

The [MIT license](LICENSE), [build workflow](https://github.com/Accsy7/fish-toxicology-research/blob/fix/portable-v2/.github/workflows/portable.yml), [signing configuration](https://github.com/Accsy7/fish-toxicology-research/tree/fix/portable-v2/portable/windows/signpath) and [public verification records](docs/verification/v2.0.0-rc.10/README.md) are available for review. Automated rehearsals use temporary untrusted certificates and make no requests to SignPath.

## Responsibilities for signed builds

| Role | Who and what |
| --- | --- |
| Authors | The [repository](https://github.com/Accsy7/fish-toxicology-research) owner and collaborators with write access maintain the source and build definitions. |
| Reviewers | The [repository owner](https://github.com/Accsy7) must review proposed changes from outside the maintainers before they can enter a signed build. |
| Approvers | Only the [repository owner](https://github.com/Accsy7) may manually approve each signing request after checking the source revision, workflow, version, artifact list and test results. |

These roles define the policy for future signing. They grant no account privileges. Before distribution, verify the returned files, Windows trust chain, timestamp and publisher, then publish checksums and provenance for the final bytes. Use a separate version for a new build. See the [Foundation conditions](https://signpath.org/terms) and [report suspected misuse privately](SECURITY.md).

## 代码签名政策

**2.0.0-rc.10 没有 Windows 发布者签名。** 当前的 [GitHub 构建证明](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815)可核对安装包由哪个提交生成。请保留系统防护，来源或摘要异常时停止安装。

项目已于 2026 年 12 月 17 日为后续 Windows 版本提交 SignPath Foundation 开源签名申请，尚待审核。只有获批、完成签名并在发布页明确标注的版本，才适用上面的服务与证书署名。

仓库所有者和有写权限的协作者维护源码。签名启用前，团队须核实 GitHub 与 SignPath 的双重验证和分工。由[仓库所有者](https://github.com/Accsy7)审核外部贡献，逐次核对提交、构建、版本、文件清单及测试结果，再手动批准签名。仅允许为公开源码构建的项目自有程序及安装包申请签名，排除第三方程序、私人资料和凭据。

可查阅[签名配置](https://github.com/Accsy7/fish-toxicology-research/tree/fix/portable-v2/portable/windows/signpath)和[公开验证记录](docs/verification/v2.0.0-rc.10/README.md)。托管演练仅用临时测试证书，不向 SignPath 发出签名请求。

发布前核验签名、证书链、时间戳及发布者。使用新版本发布签名后的文件，并为最终文件生成摘要和构建证明。[隐私政策](PRIVACY.md) · [私密反馈安全问题](SECURITY.md)
