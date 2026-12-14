# Offline synonym lookup · 离线同义词查询

Build an index from a gzip file you supply. Look up names and export one page of source records. No Windows installation, old library, account or network access is needed after dependencies are installed.

用本人获准使用的 gzip 文本创建本地索引，查询名称对应的 CID，并按页导出 CSV。安装依赖后可离线使用。输入和生成的索引由你保管。

## Quick start · 快速开始

Use 64-bit Python 3.12 on Windows or Linux. Start in the repository root or the extracted source package, in a virtual environment. Only DuckDB is required. The input must be UTF-8 with a positive integer CID, one tab and a name on every line. No header or quoting. Use a real local folder with enough space for the staged index. Links and network paths are rejected.

在仓库根目录或源码包解压目录运行。使用 64 位 Python 3.12，建议启用虚拟环境。输入采用 UTF-8 编码，每行是正整数 CID、一个制表符和名称，无表头和引号。索引及临时文件建在输出目录所在磁盘。请选择空间充足的本地目录，避开链接和网络路径。

```console
python -m pip install --only-binary=:all: -r portable/requirements.txt
python -I -B -X utf8 portable/synonyms.py build CID-Synonym-filtered.gz name-index
python -I -B -X utf8 portable/synonyms.py query name-index Norfloxacin --limit 50 --offset 0 --csv page.csv
```

For a small example with no external data, use these commands after installing the dependency. The first command creates a new file and refuses to overwrite it.

以下示例使用合成记录，不需要下载数据。安装依赖后运行，已有同名文件时会停止。

```console
python -c "import gzip; gzip.open('example.gz','xb').write(b'123\tExample name\n555\tExample name\n')"
python -I -B -X utf8 portable/synonyms.py build example.gz example-index
python -I -B -X utf8 portable/synonyms.py query example-index "EXAMPLE NAME" --limit 1 --csv first.csv
```

The example reports `total_matching_derived_rows = 2` and `has_more = true`. Add `--offset 1` to see the second row. Omit `--csv` or choose a different filename. When available, give `build` the expected SHA-256 of the compressed input using `--sha256`. Missing or changed files in the requested partition cause an error. An empty result means no matching name in this index. A match reports a source claim, without resolving chemical identity.

示例有两条记录，第一页只显示一条。加上 `--offset 1` 查看第二条，去掉 `--csv` 或换用新文件名。已知原料的 SHA-256 时可在构建命令后加 `--sha256` 和对应摘要。程序核对本次读取的分桶，文件变化或缺失会报错。零条仅表示该索引中未命中。名称关联不能单独确认化学身份。

The JSON retains the original names. In CSV, a leading apostrophe protects cells that could otherwise run as spreadsheet formulas. The index and CSV destination must be new. Software is licensed under MIT. No third-party data or redistribution rights are included.

JSON 保留原始名称。CSV 会给可能被当作公式的单元格加前导单引号。索引目录和 CSV 均须使用新名称。代码采用 MIT 许可，数据授权由各来源另行规定。
