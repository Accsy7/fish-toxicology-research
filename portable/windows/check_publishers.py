"""Opt-in live metadata check with the packaged readers. Never fetch a database."""
import datetime
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error

if (os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true"
        or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"
        or os.environ.get("FISH_CHECK_PUBLIC_METADATA")!="1"
        or os.environ.get("GITHUB_EVENT_NAME") not in ("push","workflow_dispatch")):
    raise SystemExit("Requires a disposable hosted runner and explicit metadata opt-in")

TEMP=Path(os.environ["RUNNER_TEMP"])
APP=Path(sys.executable).resolve().parents[3]
if APP.name!="app" or not APP.is_relative_to(Path(os.environ["LOCALAPPDATA"])/"Programs"/"FishToxicology"):
    raise SystemExit("Expected the built embedded runtime")
sys.path.insert(0,str(APP))
from components import current_pubchem_sdf as sdf, current_bioassay as bio
import current_synonyms as synonyms
import current_pathways as paths
import public_ecotox as eco
from diagnostics import Fault, classify
from transport import Web, version_of


def stop():
    if time.monotonic()>deadline:
        raise TimeoutError()


def header(url,size=None,validator=None,magic=None):
    """One byte only. A source ignoring Range is closed immediately."""
    stop()
    time.sleep(.4)
    reply=web.open(url,{"Range":"bytes=0-0"},stop)
    try:
        if reply.status==206:
            match=re.fullmatch(r"bytes 0-0/([0-9]+)",reply.headers.get("Content-Range",""))
            count=int(match[1]) if match else 0
        else:
            count=int(reply.headers.get("Content-Length","0"))
        if (count<=0 or (size and count!=size) or
                (validator and version_of(reply.headers,validator)!=validator)):
            raise Fault("source_changed")
        data=reply.read(1)
        if not data or (magic and data!=magic):
            raise Fault("source_invalid")
        return reply.status
    finally:
        web.close(reply)


def names():
    r=synonyms.inspect(stop)
    return dict(files=1,bytes=r["bytes"],http=header(sdf.SYNONYM_URL,r["bytes"],magic=b"\x1f"))


def compounds():
    listing=sdf._listing(stop)
    first=next(iter(listing))
    digest=sdf._metadata(sdf.BASE+first+".md5",512,stop).strip().decode("ascii")
    if not re.fullmatch(r"[0-9a-fA-F]{32}\s+\*?"+re.escape(first),digest):
        raise Fault("source_invalid")
    return dict(files=len(listing),sampled=1,http=header(sdf.BASE+first,magic=b"\x1f"))


def activities():
    r=bio.inspect(stop)
    return dict(files=r["files"],bytes=r["bytes"])


def pathways():
    r=paths.inspect(stop)
    codes=[]
    for key,item in sorted(r["inputs"].items()):
        codes.append(header(item["url"],item["bytes"],item.get("etag") or item["modified"],
                            b"\x1f" if key=="goa" else None))
    return dict(files=3,release=r["release"],http=codes)


def ecotox():
    r=eco.inspect(stop)
    return dict(files=1,bytes=r["estimated_bytes"],release=r["date"],
                http=header(r["url"],r["estimated_bytes"],r["validator"],b"P"))


report=dict(commit=os.environ["GITHUB_SHA"],run=os.environ["GITHUB_RUN_ID"],utc=datetime.datetime.now(datetime.UTC).isoformat(),
            scope="public metadata and small header samples only",full_library_accepted=False,checks={})
web=Web()
for name,probe in (("names",names),("pubchem",compounds),("bioassay",activities),
                   ("pathways",pathways),("ecotox",ecotox)):
    start=time.monotonic()
    deadline=start+70
    try:
        item=dict(ok=True,**probe())
    except Exception as ex:
        fault=classify(ex)
        item=dict(ok=False,code=fault.code,category=type(ex).__name__)
        if isinstance(ex,urllib.error.HTTPError):
            item["http"]=int(ex.code)
            ex.close()
        if isinstance(ex,ValueError):
            # The classifying location is safe to share. Never print publisher data.
            tb=ex.__traceback__
            while tb.tb_next:
                tb=tb.tb_next
            item["location"]=Path(tb.tb_frame.f_code.co_filename).name+":"+str(tb.tb_lineno)
    item["milliseconds"]=round((time.monotonic()-start)*1000)
    report["checks"][name]=item
    print("PUBLIC_METADATA",name,json.dumps(item),flush=True)
    time.sleep(.5)

(TEMP/"public-source-check.json").write_text(json.dumps(report,indent=2)+"\n","utf8")
with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf8") as stream:
    print("\n### 公开来源兼容性抽查\n\n本表只记录公开目录、版本、清单和文件头。公开文件流的完整性和耗时另记。\n",file=stream)
    print("| 组件 | 结果 | HTTP | 耗时 ms |\n| --- | --- | --- | ---: |",file=stream)
    for name,item in report["checks"].items():
        print("|",name,"|",("通过" if item["ok"] else item["code"]),"|",item.get("http","—"),
              "|",item["milliseconds"],"|",file=stream)
if not all(i["ok"] for i in report["checks"].values()):
    print("::warning::One or more metadata probes were inconclusive. See the per-source report before distributing.")
