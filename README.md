<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

# FishToxicology Desktop

Search fish toxicity records, compare experimental conditions and follow connections back to their sources. Export tables or back up your active library on your own computer.

**[Download for Windows x64 · 2.0.0-rc.10](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Setup-2.0.0-rc.10-x64.exe)**　·　[Illustrated guide](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Guide-2.0.0-rc.10.pdf)　·　[Data and recovery](docs/Desktop.en.md)　·　[Release notes](https://github.com/Accsy7/fish-toxicology-research/releases/tag/v2.0.0-rc.10)

This prerelease has a primarily Chinese interface. Download the EXE to try the built-in example. Research data is obtained separately. Version 2.0.0-rc.10 adds [local receipt comparison](docs/Desktop.en.md#check-a-returned-receipt) and clearer recovery and connection errors.

The installer and guide have [GitHub build provenance](https://github.com/Accsy7/fish-toxicology-research/attestations/82703815). The installer has no trusted Windows publisher signature yet. Check the [SHA-256](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/SHA256SUMS-2.0.0-rc.10.txt) before installation. [Download verification records](https://github.com/Accsy7/fish-toxicology-research/releases/download/v2.0.0-rc.10/FishToxicology-Verification-2.0.0-rc.10.zip).

[Code signing policy](CODE_SIGNING.md) · [Privacy policy](PRIVACY.md)

![Network overview of the synthetic example library, with substances, observations, species and pathway records](docs/assets/desktop-network.png)

<details>
<summary>Filter, compare and export records in Search</summary>

![Search in the example library with species and evidence filters, source identifiers and export controls](docs/assets/desktop-search.png)

Open 示例物质 A for a record or select two substances and click Compare. The example uses synthetic records. Network shows a sample in its overview. Read the source records to check experimental conditions.

</details>

[Desktop source](https://github.com/Accsy7/fish-toxicology-research/tree/v2.0.0-rc.10/portable/desktop) · [Backup and migration](https://github.com/Accsy7/fish-toxicology-research/blob/v2.0.0-rc.10/portable/desktop/README.md) · [Report an issue](https://github.com/Accsy7/fish-toxicology-research/issues/new/choose)

---

## AI research plugin · 1.5.1-rc.1

Use this separate package for research in an AI client. Desktop runs on its own.

<p align="center">
  <img src="docs/assets/research-cover.png" alt="Fish Toxicology Research Plugin · 鱼类毒性研究插件" width="100%">
</p>

<p align="center">
  <strong><a href="https://github.com/Accsy7/fish-toxicology-research/releases/download/v1.5.1-rc.1/fish-toxicology-research-software-1.5.1-rc.1.zip">Download AI plugin ZIP</a></strong>　 /　
  <a href="https://github.com/Accsy7/fish-toxicology-research/blob/main/docs/INSTALL.en.md">Installation</a>　 /　
  <a href="docs/METHODS.en.md">How it works</a>
</p>

An AI plugin for studying **the toxicity of organic pollutants in fish**. It combines a SQLite database, a database frontend, AI analysis and computational tools to compare risks and select compounds for experiments.

### What is included

<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/workflow-mobile-en.svg">
  <img src="docs/assets/workflow-en.svg" alt="SQLite database and frontend: compounds, experimental effects and proteins. AI analysis: risk groups and representative compounds. Computational tools: data queries and calculation checks." width="100%">
</picture>

The AI uses research findings and experimental conditions to make testable predictions, taking conflicting evidence into account.

### Start a study

1. **Prepare your project.** Download and extract the software package, then create a separate folder for your study.
2. **Load the plugin.** Follow the [client guide](https://github.com/Accsy7/fish-toxicology-research/blob/main/docs/INSTALL.en.md). Give the AI the package's `toolkit/INSTALL.md` and ask: **“Connect this research tool to the current project.”**
3. **Describe the research question.** Specify the species, candidates and effects of interest. Add existing papers or experimental plans. For example:

   > Study the estrogen-related toxicity of bisphenols in zebrafish. Use BPA as the reference, compare relative risks, and select representative compounds for experiments.

Outputs are saved in your project's `research/` directory. Reopen the same project to continue.

### Research outputs

| Scientific figures | Analysis workbook | Interactive report |
| :--- | :--- | :--- |
| SVG · PDF · PNG<br>Captions and underlying data | 00–07 XLSX<br>Predictions, evidence and experiments | Web overview and candidate details<br>Filters, sources and downloads |

<details>
<summary><strong>Package contents and scope</strong></summary>

- The **1.5.1-rc.1 software package** contains the skill, query and export programs, templates, client adapters and Excel dependencies. Database catalog **0.4.2-local.1** and the approved independent frontend **1.13.1-local.1** are separate components. The 1.5.0 full workpack remains a historical release.
- The database stores chemical identities and structures, experimental conditions and effects, genes, proteins and source records. New studies supplement the evidence for their own scope.
- Tools cover evidence queries, calculation-record checks, plotting and exports. Specialized calculations, such as molecular docking, are configured separately when appropriate.

</details>

### Plugin release notes

This prerelease adds source-based retrieval diagnostics, per-observation experimental conditions and explicit research-completion checks. The installer binds portable external catalogs with `--catalog` and preserves existing research, data and frontend settings. Targeted engineering regressions are separate from new-topic scientific validation.

[Release notes](CHANGELOG.md) · [Installation and updates](INSTALL.en.md)

## License

Code: [MIT](LICENSE). Research instructions, documentation, figures and templates: [CC BY 4.0](LICENSES/CC-BY-4.0.txt). Database compilation: [ODC-By 1.0](LICENSES/ODC-By-1.0.txt). Code examples use MIT; original explanatory text in the database uses CC BY 4.0. Third-party content retains its own [licenses and attribution](THIRD_PARTY_NOTICES.md).
