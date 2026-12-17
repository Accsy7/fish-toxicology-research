"""Open an unmodified synthetic desktop workbook in an independent office suite on Actions."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace


def render():
    if os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted" or os.environ.get("RUNNER_OS")!="Linux":
        raise SystemExit("Requires the hosted disposable runner")
    root=Path(os.environ["RUNNER_TEMP"])/"sheet-view"
    root.mkdir()
    portable=Path(__file__).resolve().parents[1]
    sys.path[:0]=[str(portable/"desktop"),str(portable/"app")]
    from exports_v2 import record_line, workbook, read_excel
    target=root/"synthetic.xlsx"
    table=dict(id="test",component="base",name="readings",title="示例记录",
               paths=["synthetic.sqlite3"],columns=["record_id","name","value","unit","note"])
    pin=SimpleNamespace(g={"revision":"a"*64})
    rows=[
        dict(record_id="EX-001",name="示例物质 A",value=0,unit="mg/L",note="保留数值零"),
        dict(record_id="EX-002",name="示例物质 B",value=2.75,unit="mg/L",
             note="仅用于核对长文本分段。"+"Synthetic record / 合成记录 · "*800+"ENDMARK"),
        dict(record_id="EX-002",name="示例物质 C",value="0",unit="mg/L",note="重复编号，单独保存"),
        dict(record_id="EX-004",name="示例物质 D",value=None,unit=None,note="未报告"),
        dict(record_id="EX-005",name="示例物质 E",value=4.25,unit="mg/L",note="=1+2"),
    ]
    entries=[(*record_line(table,pin,True,row,{"scope":"all"}),table,row) for row in rows]
    workbook(target,entries,[table])
    assert list(read_excel(target))==[entry[1] for entry in entries]
    def run(*args):
        return subprocess.run(args,cwd=root,check=True,timeout=100,stdout=subprocess.PIPE).stdout
    print(run("libreoffice","--version").decode().strip())
    options=json.dumps({"SinglePageSheets":{"type":"boolean","value":"true"}})
    print(run("libreoffice","-env:UserInstallation="+(root/"profile").as_uri(),"--headless",
              "--convert-to","pdf:calc_pdf_Export:"+options,target.name).decode().strip())
    pdf=target.with_suffix(".pdf").name
    text=run("pdftotext","-layout",pdf,"-").decode()
    pages=[page for page in text.split("\f") if page.strip()]
    assert len(pages)==2,("page count",len(pages))
    main,detail=pages
    assert all(term in main for term in ["EX-001","EX-004","EX-005","R1","R2","R3","R4","R5","2.75","=1+2"]),main[:650]
    assert len(re.findall(r"\b0\s+mg/L",main))==2,main[:650]
    assert main.count("EX-002")==2 and "_revision" not in main and "record_json" not in main
    assert detail.count("R2")>=2 and "EX-002" in detail and "EX-001" not in detail,detail[:550]
    assert "ENDMARK" in "".join(detail.split()),"The end of the long note is clipped"
    run("pdftoppm","-f","1","-l","1","-singlefile","-scale-to","1500","-png",pdf,"workbook-main")
    # Show the first part of the detail page at reading size.
    run("pdftoppm","-f","2","-l","2","-singlefile","-scale-to-x","1500","-scale-to-y","-1",
        "-W","1500","-H","970","-png",pdf,"workbook-text")
    print("OFFICE_EXPORT_READBACK",len(rows),"rows, two sheets, long text, repeated ID, literal formula and hidden source fields")


if __name__=="__main__":
    render()
