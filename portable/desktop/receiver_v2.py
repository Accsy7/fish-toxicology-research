"""Manual, offline receiving check for the current library, with a portable receipt."""
from datetime import datetime, timezone
import hashlib
import json

from assets_v2 import member
from catalogue_v2 import Snapshot
from diagnostics import Fault, classify
from queries_v2 import Queries
from store_v2 import COMPONENTS, VERSION, identity


def baseline(ctx):
    with ctx.store.connection() as con:
        row=con.execute("""SELECT receipt FROM job WHERE library=? AND kind='restore_library'
                        AND status='complete' ORDER BY updated DESC,rowid DESC LIMIT 1""",(ctx.key,)).fetchone()
    return json.loads(row[0]).get("transfer") if row and row[0] else None


def reread(ctx,snap):
    # No lookup in the hash cache, even for files with an unchanged time and size.
    # Do not update it on a mismatch. Conflicting declarations must also fail.
    members={}
    for name,pin in snap.pins.items():
        for rel,want in pin.data["files"].items():
            ctx.cancel()
            if rel in members and members[rel][1]!=want:
                raise Fault("hash_mismatch","同一文件在不同组件中的登记不一致。")
            members[rel]=(name,want)
    if not members:
        raise Fault("missing","请先接入资料或恢复整库备份。")
    count=len(members)
    total=0
    for i,(rel,(name,want)) in enumerate(members.items()):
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
    result=reader.acceptance(ctx.key)
    # Export only stable check names and codes. No identifiers from private
    # records, paths, exception details, search history or original content.
    checks=[]
    for row in result["checks"]:
        check=dict(kind=row["kind"],ok=row["ok"])
        if row["ok"]:
            check["formats"]=row["formats"]
        else:
            check["code"]=row["error"]["code"]
        checks.append(check)
    def check(kind,read):
        ctx.cancel()
        try:
            read()
            checks.append(dict(kind=kind,ok=True))
        except Exception as exc:
            checks.append(dict(kind=kind,ok=False,code=classify(exc).code))
    if "pubchem" in snap.pins:
        check("sdf",lambda:reader.sdf(ctx.key,dict(term="4539",generation=snap.ids["pubchem"])))
    if "documents" in snap.pins:
        def document():
            doc=next((r for r in snap.pins["documents"].data["items"] if r["kind"]=="pdf"),None)
            if not doc:
                raise Fault("missing")
            reader.document(ctx.key,doc["id"])
        check("pdf",document)
    return checks


def verify_library(ctx):
    snap=Snapshot(ctx.service,ctx.key,cancel=ctx.cancel)
    if snap.example:
        raise Fault("invalid_request","请切换到待核验的资料库。")
    transfer=baseline(ctx)
    files,size=reread(ctx,snap)
    ctx.report("复查表结构与查询导出")
    tables=len(snap.discover())
    checks=reading(ctx,snap)
    current={name:pin.g["revision"] for name,pin in snap.pins.items()}
    expected=transfer["versions"] if transfer else {}
    changed=sorted(name for name,v in expected.items() if current.get(name)!=v)
    extra=sorted(set(current)-set(expected)) if transfer else []
    aligned=bool(transfer and not changed and not extra and files==transfer["files"])
    restarted=bool(transfer and transfer["session"]!=ctx.service.session)
    groups=[]
    for key in COMPONENTS:
        if key not in snap.pins:
            continue
        info=snap.pins[key].data
        required=int(info.get("required",0))
        missing=max(0,required-int(info["count"]))
        groups.append(dict(component=key,files=len(info["files"]),missing=missing,skipped=int(info.get("skipped",0))))
    partial=any(r["missing"] or r["skipped"] for r in groups)
    readable=all(c["ok"] for c in checks)
    notes=[]
    if not transfer:
        notes.append("没有可比对的恢复记录，仅核对当前启用的资料。")
    elif not aligned:
        notes.append("当前库与上次恢复的范围或版本不同，请确认后再交接。")
    elif not restarted:
        notes.append("请完全退出程序，重新打开后再核验。")
    if partial:
        notes.append("部分组件有缺项或跳过的文件，请核对范围。")
    if not readable:
        notes.append("部分查询或原件回读未通过，请核对相应资料。")
    snap.ensure()
    passed=aligned and restarted and not partial and readable
    receipt=dict(schema=1,version=VERSION,utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 verified_recovery=passed,scope="active_files",files=files,bytes=size,tables=tables,
                 archive_sha256=transfer["sha256"] if transfer else None,archive_matches=aligned,
                 restarted=restarted,changed=changed,additional=extra,components=groups,checks=checks,notes=notes)
    summary="恢复核验通过。" if passed else notes[0]
    return dict(message=f"已逐份核对 {files:,} 个启用文件。{summary}",issues=bool(notes),verification=receipt)
