"""Manual, offline receiving check for the current library, with a portable receipt."""
from datetime import datetime, timezone
import hashlib
import json
import re

from assets_v2 import member, signature
from catalogue_v2 import Snapshot
from diagnostics import Fault, classify
from queries_v2 import KINDS, READBACK, Queries, probe_term
from store_v2 import COMPONENTS, VERSION, identity


def inventory(receipts):
    """Compare content across machines without retaining any names or paths.

    Restoration rebases every path, so revision IDs alone cannot be compared
    across machines. Preserve duplicates, component ownership and coverage.
    """
    groups=[]
    digests={}
    for key in COMPONENTS:
        if key not in receipts:
            continue
        info=receipts[key]
        files=info["files"]
        missing=max(0,int(info.get("required",0))-int(info.get("count",0)))
        groups.append(dict(component=key,files=len(files),missing=missing,skipped=int(info.get("skipped",0))))
        digests[key]=sorted(files.values())
    return groups,signature([groups,digests])


def handoff(doc,archive_bytes,sha):
    """Small companion to a complete ZIP. No user paths, terms or individual digests."""
    groups,digest=inventory(doc["receipts"])
    return dict(format="FishToxicology.handoff",schema=1,version=doc["software"],
                scope="active_files",files=len(doc["files"]),bytes=sum(r["bytes"] for r in doc["files"]),
                archive_bytes=archive_bytes,archive_sha256=sha,inventory_sha256=digest,
                versions_sha256=signature(doc["versions"]),components=groups)


def baseline(ctx):
    with ctx.store.connection() as con:
        row=con.execute("""SELECT receipt FROM job WHERE library=? AND kind IN ('restore_library','repair_library')
                        AND json_type(receipt,'$.transfer')='object'
                        AND status='complete' ORDER BY updated DESC,rowid DESC LIMIT 1""",(ctx.key,)).fetchone()
    return json.loads(row[0]).get("transfer") if row and row[0] else None


def reread(ctx,snap):
    # No lookup in the hash cache, even for files with an unchanged time and size.
    # Do not update it on a mismatch. Conflicting declarations must also fail.
    members=list(snap.files())
    if not members:
        raise Fault("missing","请先接入资料或恢复整库备份。")
    count=len(members)
    total=0
    for i,(name,rel,want) in enumerate(members):
        ctx.cancel()
        path=member(snap.root,rel)
        before=identity(path)
        digest=hashlib.sha256()
        with path.open("rb") as stream:
            while block:=stream.read(4*1024**2):
                ctx.cancel()
                digest.update(block)
                total+=len(block)
                ctx.report("逐份核对资料",label=name,done=i,total=count,unit="files",received=total)
        if before!=identity(path):
            raise Fault("source_changed",path.name)
        if digest.hexdigest()!=want:
            raise Fault("hash_mismatch",path.name)
        snap.pins[name].seen[path]=before
    ctx.report("逐份核对资料",done=count,total=count,unit="files",received=total)
    return count,total


def reading(ctx,snap):
    reader=Queries(ctx.service)
    result=reader.acceptance(ctx.key,snapshot=snap,cancel=ctx.cancel)
    # Only fixed field names and counts cross the boundary into a saved receipt.
    # A query key, path or part of the user's documents must never appear there.
    checks=[]
    for row in result["checks"]:
        check=dict(kind=row["kind"],ok=row["ok"])
        if row["ok"]:
            check.update(formats=row["formats"],rows=row["rows"])
        else:
            check["code"]=row["error"]["code"]
        checks.append(check)

    def check(kind,read):
        ctx.cancel()
        try:
            read()
            checks.append(dict(kind=kind,ok=True))
        except Exception as exc:
            ctx.cancel()
            checks.append(dict(kind=kind,ok=False,code=classify(exc).code))

    if "pubchem" in snap.pins:
        check("sdf",lambda:reader.sdf(ctx.key,dict(term=probe_term(snap,"pubchem"),generation=snap.ids["pubchem"])))
    if "documents" in snap.pins:
        items=snap.pins["documents"].data["items"]
        pdf=next((r for r in items if r["kind"]=="pdf" and
                  snap.path("documents",r["path"]).stat().st_size<=128*1024**2),None)
        if pdf:
            check("pdf",lambda:reader.document(ctx.key,pdf["id"]))
        else:
            def original():
                if not items:
                    raise Fault("no_probe")
                with snap.path("documents",items[0]["path"]).open("rb") as source:
                    if not source.read(1):
                        raise Fault("source_invalid")
            check("original",original)
    if "personal" in snap.pins:
        def personal():
            from documents_v2 import read
            docs=snap.pins["personal"].data["items"]
            if not docs:
                raise Fault("no_probe")
            doc=next((d for d in docs if d["passages"]),docs[0])
            page=read(ctx.service,ctx.key,dict(generation=snap.ids["personal"],id=doc["id"]))
            if len(page["rows"])!=min(20,doc["passages"]):
                raise Fault("lookup_mismatch")
        check("personal",personal)
    return checks


def readback_status(components,checks):
    """No probe is expected for an archive-only library. Missing probes fail closed."""
    expected={kind for kind in READBACK if KINDS[kind] in components}
    if "pubchem" in components:
        expected.add("sdf")
    if "personal" in components:
        expected.add("personal")
    found={c["kind"] for c in checks}
    if "documents" in components:
        expected.add("pdf" if "pdf" in found else "original")
    if found!=expected or len(found)!=len(checks):
        return False
    for check in checks:
        kind=check["kind"]
        if check.get("ok") is not True:
            return False
        if kind in READBACK and (type(check.get("rows")) is not int or check["rows"]<1 or
                                 tuple(check.get("formats",()))!=READBACK[kind][1]):
            return False
    return True if checks else None


def verify_library(ctx):
    snap=Snapshot(ctx.service,ctx.key,cancel=ctx.cancel)
    if snap.example:
        raise Fault("invalid_request","请切换到待核验的资料库。")
    transfer=baseline(ctx)
    files,size=reread(ctx,snap)
    ctx.report("复查表结构与查询导出")
    tables=len(snap.discover(refresh=True))
    checks=reading(ctx,snap)
    current={name:pin.g["revision"] for name,pin in snap.pins.items()}
    expected=transfer["versions"] if transfer else {}
    changed=sorted(name for name,v in expected.items() if current.get(name)!=v)
    extra=sorted(set(current)-set(expected)) if transfer else []
    groups,digest=inventory({k:p.data for k,p in snap.pins.items()})
    # Earlier receipts have only version IDs and file count. A new restore
    # also binds the expected data size and the path-independent inventory.
    compared=bool(transfer and "inventory_sha256" in transfer)
    aligned=bool(transfer and not changed and not extra and files==transfer["files"]
                 and (not compared or (digest==transfer["inventory_sha256"] and size==transfer["bytes"])))
    restarted=bool(transfer and transfer["session"]!=ctx.service.session)
    partial=any(r["missing"] or r["skipped"] for r in groups)
    readable=readback_status(current,checks)
    notes=[]
    if transfer and not aligned:
        notes.append("当前库与上次恢复的范围或版本不同，请确认后再交接。")
    elif transfer and not restarted:
        notes.append("请完全退出程序，重新打开后再核验。")
    if partial:
        notes.append("部分组件有缺项或跳过的文件，请核对范围。")
    if readable is False:
        notes.append("部分查询或原件回读不完整或未通过，请核对相应资料。")
    snap.ensure()
    # A file-only archive can match all bytes without having a queryable table.
    # Never label a no-op probe or an unanchored check a verified recovery.
    passed=aligned and restarted and not partial and readable is True
    receipt=dict(schema=2,file_integrity=True,readback_ok=readable,coverage_complete=not partial,
                 has_baseline=bool(transfer),file_only=[k for k in current if k=="archive" or k.startswith("legacy-")],
                 inactive=[k for k in ("base","names","ecotox","pathways","bioassay","pubchem","personal","documents")
                           if k not in current],version=VERSION,utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 verified_recovery=passed,scope="active_files",files=files,bytes=size,tables=tables,
                 archive_sha256=transfer["sha256"] if transfer else None,archive_matches=aligned,
                 inventory_sha256=digest,inventory_compared=compared,
                 handoff_checked=bool(transfer and transfer.get("handoff_checked")),
                 restarted=restarted,changed=changed,additional=extra,components=groups,checks=checks,notes=notes)
    # Earlier installations saved only the file inventory. Do not infer
    # the original archive metadata from the current app or destination.
    if transfer and "backup_origin" in transfer:
        origin=transfer["backup_origin"]
        if (not isinstance(origin,dict) or not isinstance(origin.get("version"),str)
                or not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:-rc\.[0-9]{1,5})?",origin["version"])
                or not isinstance(origin.get("versions_sha256"),str)
                or not re.fullmatch(r"[0-9a-f]{64}",origin["versions_sha256"])
                or type(origin.get("archive_bytes")) is not int or origin["archive_bytes"]<1):
            raise Fault("archive_format")
        receipt["backup_origin"]={k:origin[k] for k in ("version","versions_sha256","archive_bytes")}
    summary=("恢复核验通过。" if passed else notes[0] if notes else
             "本次仅核对文件，未做查询抽查。" if not checks else "查询与导出抽查通过，未比较备份。" if any(c.get("formats") for c in checks)
             else "原件或文档抽查通过，未比较备份。")
    return dict(message=f"已逐份核对 {files:,} 个启用文件。{summary}",issues=bool(notes),verification=receipt)
