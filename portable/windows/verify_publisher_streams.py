"""Bounded, explicit publisher-integrity audit. Stream into digests only.

No source bytes are written, unpacked, indexed, served or used as QA fixtures.
Only the isolated synthetic exercise tests persistence and cross-machine restore.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

if (os.name!="nt" or os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted"
        or os.getenv("GITHUB_EVENT_NAME") not in ("push","workflow_dispatch")
        or os.getenv("GITHUB_REPOSITORY")!="Accsy7/fish-toxicology-research"
        or os.getenv("GITHUB_REF") not in ("refs/heads/main","refs/heads/fix/portable-v2")
        or os.getenv("FISH_PUBLISHER_DIGESTS")!="1"):
    raise SystemExit("Requires explicit public digest verification on a hosted runner")
app=Path(sys.executable).resolve().parents[3]
if app.name!="app" or not app.is_relative_to(Path(os.environ["LOCALAPPDATA"])/"Programs"/"FishToxicology"):
    raise SystemExit("Use this run's embedded reader")
sys.path.insert(0,str(app))
from components import current_pubchem_sdf as sdf, current_bioassay as bio
import current_synonyms as synonyms
import current_pathways as paths
import public_ecotox as eco
from diagnostics import Fault, classify
from transport import MIB, Web, version_of

limit=6*1024**3
start=time.monotonic()
http=Web()


def stop():
    if time.monotonic()-start>=2400:
        raise Fault("network_timeout")


def lookup_compound():
    listing=sdf._listing(stop)
    name=next(iter(listing))
    url=sdf.BASE+name
    digest=sdf._metadata(url+".md5",512,stop).decode("ascii").strip()
    match=re.fullmatch(r"([a-fA-F0-9]{32})\s+\*?"+re.escape(name),digest)
    if not match:
        raise Fault("source_invalid")
    response=http.open(url,{"Range":"bytes=0-0"},stop)
    try:
        span=re.fullmatch(r"bytes 0-0/(\d+)",response.headers.get("Content-Range",""))
        count=int(span[1]) if response.status==206 and span else (
            int(response.headers.get("Content-Length","0")) if response.status==200 else 0)
        if not 0<count<=1024*MIB or response.read(1)!=b"\x1f":
            raise Fault("source_invalid")
        return dict(url=url,bytes=count,md5=match[1].lower(),validator=version_of(response.headers),
                    magic=b"\x1f\x8b",available=len(listing))
    finally:
        http.close(response)


def objects(group):
    if group=="names":
        r=synonyms.inspect(stop)
        yield dict(url=sdf.SYNONYM_URL,bytes=r["bytes"],md5=r["md5"],validator=r["modified"],magic=b"\x1f\x8b")
    elif group=="pubchem":
        yield lookup_compound()
    elif group=="bioassay":
        for item in bio.inspect(stop)["entries"]:
            yield dict(url=sdf.BIO_BASE+item["name"],bytes=item["bytes"],md5=item["md5"],
                       validator=item["modified"],magic=b"\x1f\x8b")
    elif group=="pathways":
        r=paths.inspect(stop)
        for key,item in sorted(r["inputs"].items()):
            yield dict(url=item["url"],bytes=item["bytes"],validator=item.get("etag") or item["modified"],
                       release=r["release"],magic=b"\x1f\x8b" if key=="goa" else None)
    elif group=="ecotox":
        r=eco.inspect(stop)
        yield dict(url=r["url"],bytes=r["estimated_bytes"],validator=r["validator"],release=r["date"],magic=b"PK")


def stream(row):
    size=row["bytes"]
    if not (row.get("md5") or row.get("validator")):
        raise Fault("source_invalid")
    url=row["url"]
    sha=hashlib.sha256()
    md5=hashlib.md5(usedforsecurity=False) if row.get("md5") else None
    done=0
    began=time.monotonic()
    retries=0
    while done<size:
        stop()
        time.sleep(.45)
        offset=done
        response=None
        try:
            response=http.open(url,{"Range":f"bytes={offset}-{size-1}"},stop)
            if response.status==206:
                if response.headers.get("Content-Range")!=f"bytes {offset}-{size-1}/{size}":
                    raise Fault("source_changed")
            elif offset:
                raise Fault("source_invalid")
            if int(response.headers.get("Content-Length",size-offset))!=size-offset:
                raise Fault("source_changed")
            if row["validator"] and version_of(response.headers,row["validator"])!=row["validator"]:
                raise Fault("source_changed")
            while done<size:
                stop()
                part=response.read(min(MIB,size-done))
                if not part:
                    raise Fault("disconnected")
                if not done and row.get("magic") and not part.startswith(row["magic"]):
                    raise Fault("source_invalid")
                sha.update(part)
                if md5:
                    md5.update(part)
                done+=len(part)
            if response.read(1):
                raise Fault("source_changed")
        except Exception as exc:
            fault=classify(exc)
            if (fault.code not in {"disconnected","network_timeout"} or done>=size or retries>=2 or
                    time.monotonic()-start>=2400):
                raise
            retries+=1
            time.sleep(2**retries)
        finally:
            if response is not None:
                http.close(response)
    elapsed=time.monotonic()-began
    if md5 and md5.hexdigest()!=row["md5"].lower():
        raise Fault("hash_mismatch")
    identity=urlsplit(url)
    item=dict(host=identity.hostname,name=Path(identity.path).name,bytes=done,sha256=sha.hexdigest(),
              publisher_md5=row.get("md5"),validation="publisher-md5" if md5 else "length-and-version",
              seconds=round(elapsed,3),MiB_s=round(done/MIB/elapsed,3),retries=retries)
    for key in ("release","available"):
        if key in row:
            item[key]=row[key]
    return item


report=dict(schema=1,commit=os.environ["GITHUB_SHA"],run=os.environ["GITHUB_RUN_ID"],
            setup_sha256=os.environ["VERIFIED_EXE"],utc=datetime.datetime.now(datetime.UTC).isoformat(),
            scope="sequential public publisher checksum streams",raw_bytes_retained=False,byte_limit=limit,
            whole_pubchem_downloaded=False,private_library_accepted=False,groups={})
receipt=Path(os.environ["RUNNER_TEMP"])/"publishers.json"
for key,count in (("names",1),("pubchem",1),("bioassay",3),("pathways",3),("ecotox",1)):
    result=report["groups"][key]=dict(files=[],ok=False)
    try:
        stop()
        for row in objects(key):
            stop()
            if not 0<row["bytes"]<=limit:
                raise Fault("source_invalid")
            # Reserve even a partial response against the limit.
            limit-=row["bytes"]
            item=stream(row)
            result["files"].append(item)
            print("PUBLISHER_FILE",key,json.dumps(item),flush=True)
        result["ok"]=len(result["files"])==count
    except Exception as ex:
        # Never include publisher data, parameters or exception bodies in logs.
        result.update(code=classify(ex).code,category=type(ex).__name__)
        print("PUBLISHER_ISSUE",key,result["code"],result["category"],flush=True)
    receipt.write_text(json.dumps(report,indent=2)+"\n","utf8")
files=[r for group in report["groups"].values() for r in group["files"]]
report.update(ok=all(group["ok"] for group in report["groups"].values()),seconds=round(time.monotonic()-start,3),
              verified_bytes=sum(r["bytes"] for r in files),publisher_checksums=sum(bool(r["publisher_md5"]) for r in files))
receipt.write_text(json.dumps(report,indent=2)+"\n","utf8")
print("PUBLISHER_TOTAL",report["verified_bytes"],"bytes",report["seconds"],"s",report["publisher_checksums"],"official MD5")
if not report["ok"]:
    raise SystemExit("One or more publisher streams were not verified. See publishers.json.")
