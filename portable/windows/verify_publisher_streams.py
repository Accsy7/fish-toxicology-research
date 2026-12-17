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
from transport import MIB, Web, response_size, version_of

# Full streams are opt-in and restricted to the pinned, installed public build.
full=os.getenv("FISH_ALL_STRUCTURES")=="1"
if full:
    wf="Accsy7/fish-toxicology-research/.github/workflows/published.yml@"+os.environ["GITHUB_REF"]
    if (os.environ.get("GITHUB_WORKFLOW_REF")!=wf or os.getenv("FISH_PUBLISHED_ACCEPTANCE")!="1" or
            os.environ.get("VERIFIED_EXE")!="c66f346b8929b42ea2307361025a617e446c9c2e588cf6740223b57d7f92b253" or
            app.parents[1].name!="2.0.0-rc.9"):
        raise SystemExit("Use the checked public installer in the dedicated workflow")
limit=(128 if full else 6)*1024**3
timeout_seconds=19200 if full else 2400
start=time.monotonic()
http=Web()


def stop():
    if time.monotonic()-start>=timeout_seconds:
        raise Fault("network_timeout")


def compounds():
    """Pin the complete directory, then select a sample or the explicit full set."""
    def progress(fields):
        if fields["completed"]%50==0:
            print("SDF_CATALOGUE",fields["completed"],fields["total"],flush=True)
    snapshot=sdf.inspect(stop,progress)
    entries=snapshot["entries"]
    count=len(entries)
    if (count<3 or snapshot["snapshot_id"]!=sdf._identity(entries) or
            not all(re.fullmatch("[a-f0-9]{32}",e["md5"]) for e in entries)):
        raise Fault("source_invalid")
    # The live audit is intended to check every published digest. Do not
    # silently substitute a packaged checksum cache for a network observation.
    if Path(sdf.__file__).with_name("pubchem-sdf-current-checksums.json").exists():
        raise Fault("source_invalid")
    positions=list(range(1,count+1)) if full else [1,count//2+1,count]
    catalogue=dict(available=count,checksums=count,positions=positions,
                   listing_sha256=snapshot["listing_id"],snapshot_sha256=snapshot["snapshot_id"],
                   listed_bytes=sum(sdf._listed_bytes(e["listed_size"]) for e in entries),
                   directory_stable=False)
    report["sdf_catalogue"]=catalogue
    if full and (not 0<catalogue["listed_bytes"]<=limit or count>512):
        raise Fault("source_invalid")
    for number in positions:
        entry=entries[number-1]
        url=sdf._download_url(entry)
        for attempt in range(4):
            response=None
            try:
                response=http.open(url,{"Range":"bytes=0-0"},stop)
                span=re.fullmatch(r"bytes 0-0/(\d+)",response.headers.get("Content-Range",""))
                length=int(span[1]) if response.status==206 and span else (
                    response_size(response.headers) if response.status==200 else 0)
                if not length or not 0<length<=sdf.MAX_SHARD or response.read(1)!=b"\x1f":
                    raise Fault("source_invalid")
                item=dict(url=url,bytes=length,md5=entry["md5"],validator=version_of(response.headers),
                          magic=b"\x1f\x8b",available=count,position=number,
                          split_after=min(8*MIB,length//2) if number==1 and response.status==206 else 0)
                break
            except Exception as exc:
                fault=classify(exc)
                if not fault.retryable or attempt==3 or (fault.retry_after or 0)>60:
                    raise
                time.sleep(max(2**(attempt+1),fault.retry_after or 0))
            finally:
                if response is not None:
                    http.close(response)
        if full:
            item["listing"]={k:entry[k] for k in ("modified","listed_size","md5_modified","md5_size")}
            item["probe_retries"]=attempt
        yield item
    if sdf._identity(sdf._listing(stop))!=catalogue["listing_sha256"]:
        raise Fault("source_changed")
    catalogue["directory_stable"]=True
    print("SDF_CATALOGUE_OK",json.dumps(catalogue),flush=True)


def objects(group):
    if group=="names":
        r=synonyms.inspect(stop)
        yield dict(url=sdf.SYNONYM_URL,bytes=r["bytes"],md5=r["md5"],validator=r["modified"],magic=b"\x1f\x8b")
    elif group=="pubchem":
        yield from compounds()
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
    split=row.get("split_after",0)
    resumed=False
    while done<size:
        stop()
        time.sleep(.45)
        offset=done
        response=None
        try:
            end=split if offset<split else size
            response=http.open(url,{"Range":f"bytes={offset}-{end-1}"},stop)
            if response.status==206:
                if response.headers.get("Content-Range")!=f"bytes {offset}-{end-1}/{size}":
                    raise Fault("source_changed")
                if offset and offset==split:
                    resumed=True
            elif offset or end!=size:
                raise Fault("source_invalid")
            response_size(response.headers,end-offset)
            if row["validator"] and version_of(response.headers,row["validator"])!=row["validator"]:
                raise Fault("source_changed")
            while done<end:
                stop()
                part=response.read(min(MIB,end-done))
                if not part:
                    raise Fault("disconnected")
                if not done and row.get("magic") and not part.startswith(row["magic"]):
                    raise Fault("source_invalid")
                sha.update(part)
                if md5:
                    md5.update(part)
                done+=len(part)
                # One stream at a time, with a 24 MiB/s per-file ceiling in the full audit.
                if full:
                    time.sleep(max(0,done/(24*MIB)-(time.monotonic()-began)))
            if response.read(1):
                raise Fault("source_changed")
        except Exception as exc:
            fault=classify(exc)
            if (not fault.retryable or (fault.retry_after or 0)>60 or done>=size or retries>=(4 if full else 2) or
                    time.monotonic()-start>=timeout_seconds):
                raise
            retries+=1
            time.sleep(max(2**retries,fault.retry_after or 0))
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
    if split:
        if not resumed:
            raise Fault("response_invalid")
        item["continued_at"]=split
    for key in ("release","available","position","listing","probe_retries"):
        if key in row:
            item[key]=row[key]
    return item


report=dict(schema=1,commit=os.environ["GITHUB_SHA"],run=os.environ["GITHUB_RUN_ID"],
            setup_sha256=os.environ["VERIFIED_EXE"],utc=datetime.datetime.now(datetime.UTC).isoformat(),
            scope="sequential public publisher checksum streams",raw_bytes_retained=False,byte_limit=limit,
            whole_pubchem_downloaded=False,private_library_accepted=False,groups={})
if full:
    report.update(scope="PubChem Compound CURRENT-Full/SDF compressed files only",version="2.0.0-rc.9",
                  release_commit="050c5c2d2ea6a3cf11e55912e49316f9a56a3207",all_structures_verified=False,
                  max_streams=1,max_MiB_s=24,timeout_seconds=timeout_seconds)
receipt=Path(os.environ["RUNNER_TEMP"])/("structures.json" if full else "publishers.json")
groups=(("pubchem",None),) if full else (("names",1),("pubchem",3),("bioassay",3),("pathways",3),("ecotox",1))
for key,count in groups:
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
            if full:
                receipt.write_text(json.dumps(report,indent=2)+"\n","utf8")
                print("SDF_FILE_OK",item["position"],item["available"],item["name"],item["bytes"],
                      item["seconds"],item["retries"],flush=True)
            else:
                print("PUBLISHER_FILE",key,json.dumps(item),flush=True)
        if full:
            cat=report["sdf_catalogue"]
            count=cat["available"]
            if (not cat["directory_stable"] or count!=cat["checksums"] or
                    [f["position"] for f in result["files"]]!=list(range(1,count+1)) or
                    len({f["name"] for f in result["files"]})!=count or
                    not all(f["publisher_md5"] for f in result["files"])):
                raise Fault("source_changed")
            report["all_structures_verified"]=True
        result["ok"]=len(result["files"])==count
    except Exception as ex:
        # Never include publisher data, parameters or exception bodies in logs.
        result.update(code=classify(ex).code,category=type(ex).__name__)
        print("PUBLISHER_ISSUE",key,result["code"],result["category"],flush=True)
    receipt.write_text(json.dumps(report,indent=2)+"\n","utf8")
files=[r for group in report["groups"].values() for r in group["files"]]
report.update(ended_utc=datetime.datetime.now(datetime.UTC).isoformat(),
              ok=all(group["ok"] for group in report["groups"].values()),seconds=round(time.monotonic()-start,3),
              verified_bytes=sum(r["bytes"] for r in files),publisher_checksums=sum(bool(r["publisher_md5"]) for r in files))
receipt.write_text(json.dumps(report,indent=2)+"\n","utf8")
print("PUBLISHER_TOTAL",report["verified_bytes"],"bytes",report["seconds"],"s",report["publisher_checksums"],"official MD5")
if not report["ok"]:
    raise SystemExit("One or more publisher streams were not verified. See "+receipt.name)
