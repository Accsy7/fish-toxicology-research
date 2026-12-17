"""Restore a complete, verified data ZIP without replacing existing files or registrations."""
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import stat
import tempfile
import zipfile

from assets_v2 import generation,member,relative,signature,verify,BASE_SHA
from catalogue_v2 import Snapshot,stamp
from diagnostics import Fault
from documents_v2 import unique
from store_v2 import COMPONENTS,safe,identity,pack
from transport import check_room,MIB,publish

HEADER="library-manifest.json"
LIMIT=128*MIB
BLOCKED={".exe",".dll",".sys",".scr",".bat",".cmd",".vbs",".js",".ps1",".psm1",".lnk",".url",
         ".py",".pyw",".com",".reg",".msi",".msp",".hta",".cpl",".pyd",".so",".appref-ms"}
SHA=re.compile(r"[0-9a-f]{64}")


def data_path(rel):
    if not isinstance(rel,str) or not rel or len(rel)>2048:
        raise Fault("unsafe_path")
    path=PurePosixPath(rel)
    if (str(path)!=rel or path.is_absolute() or path.suffix.lower() in BLOCKED or
            any(p in (".","..") or p.endswith((" ",".")) or re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)",p)
                for p in path.parts) or re.search(r'[\\:*?"<>|\x00-\x1f]',rel)):
        raise Fault("unsafe_path","归档包含无效路径或程序文件。")
    return rel


def header(archive):
    bad=Fault("archive_format")
    try:
        members=archive.infolist()
        if len(members)>300001 or archive.getinfo(HEADER).file_size>LIMIT:
            raise bad
        body=json.loads(archive.read(HEADER),object_pairs_hook=unique)
        if (body["format"]!="FishToxicology.library.v2" or body["scope"]!="all" or
                body["example"] is not False or not body["files"] or not body["receipts"] or
                not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:-rc\.[0-9]{1,5})?",body["software"])):
            raise bad
        if len(members)!=len(body["files"])+1 or len({m.filename.casefold() for m in members})!=len(members):
            raise bad
        declared={}
        portable=set()
        for row in body["files"]:
            rel=data_path(row["path"])
            normalized=short_name(rel).casefold()
            if (normalized in portable or type(row["bytes"]) is not int or row["bytes"]<0
                    or body["receipts"][row["component"]]["files"].get(rel)!=row["sha256"]):
                raise bad
            portable.add(normalized)
            item=archive.getinfo("library/"+rel)
            if (rel in declared or item.file_size!=row["bytes"] or item.flag_bits&1 or item.is_dir()
                    or item.compress_type!=zipfile.ZIP_STORED or stat.S_ISLNK(item.external_attr>>16)
                    or not SHA.fullmatch(row["sha256"])):
                raise bad
            declared[rel]=row["sha256"]
        seen=set()
        for component,receipt in body["receipts"].items():
            if (component not in COMPONENTS or not receipt["files"] or receipt.get("example") or
                    signature([component,receipt])!=body["versions"][component]):
                raise bad
            for rel,sha in receipt["files"].items():
                if declared.get(rel)!=sha or rel not in declared:
                    raise bad
                seen.add(rel)
            if component=="base" and receipt["files"][receipt["database"]]!=BASE_SHA:
                raise Fault("hash_mismatch","基础库与已登记的来源不符。")
        if set(declared)!=seen or set(body["receipts"])!=set(body["versions"]):
            raise bad
        return body
    except (ValueError,AttributeError,TypeError,KeyError,RuntimeError,RecursionError,zipfile.BadZipFile,NotImplementedError) as exc:
        raise bad from exc


def short_name(rel):
    return data_path(re.sub(r"^\.fish-v2/restored/[0-9a-f]{24}/","",rel))


def matching(snap,doc):
    """Map current names to backup entries. A matching label alone is insufficient."""
    links={}
    for key,receipt in doc["receipts"].items():
        pin=snap.pins.get(key)
        if not pin or len(receipt["files"])!=len(pin.data["files"]):
            return None
        names={(short_name(k),sha):k for k,sha in receipt["files"].items()}
        for current,sha in pin.data["files"].items():
            rel=names.pop((short_name(current),sha),None)
            if not rel or links.setdefault(current,rel)!=rel:
                return None
        if names:
            return None
    if len(links)!=len(doc["files"]) or len(set(links.values()))!=len(links):
        return None
    return links


def check_handoff(raw,doc,size):
    from receiver_v2 import handoff
    if not isinstance(raw,str) or not 0<len(raw)<=32768:
        raise Fault("handoff")
    try:
        record=json.loads(raw,object_pairs_hook=unique)
        sha=record["archive_sha256"]
        # Compare canonical JSON, not Python values (True == 1). Reject
        # additional keys, duplicate keys, and altered or incomplete totals.
        if not SHA.fullmatch(sha) or pack(record)!=pack(handoff(doc,size,sha)):
            raise Fault("handoff")
        return sha
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,Fault) as exc:
        raise Fault("handoff") from exc


def review_stamp(key,token,sha,source_id,method):
    return signature(["restore-preview-v1",key,token,sha,source_id,method])


def confirm_review(key,args,source_id):
    # Previously queued jobs had no preview stamp. They still require the
    # original SHA-256 and the full member-by-member readback.
    if "review" not in args:
        return
    r=args["review"]
    if not isinstance(r,dict) or set(r)!={"stamp","via"} or r["via"] not in ("handoff","digest"):
        raise Fault("invalid_request")
    if r["stamp"]!=review_stamp(key,args["token"],args["sha256"],source_id,r["via"]):
        raise Fault("backup_changed")


def plan(service,key,args):
    source=safe(args["path"],file=True)
    snap=Snapshot(service,key)
    if snap.example:
        raise Fault("invalid_request","请在个人资料库恢复。")
    before=identity(source)
    try:
        with zipfile.ZipFile(source) as z:
            doc=header(z)
    except zipfile.BadZipFile as exc:
        raise Fault("archive_format") from exc
    sha=args.get("sha256")
    via="digest"
    if "handoff" in args:
        via="handoff"
        supplied=check_handoff(args["handoff"],doc,source.stat().st_size)
        if sha and supplied!=sha:
            raise Fault("handoff")
        sha=supplied
    if sha is not None and (not isinstance(sha,str) or not SHA.fullmatch(sha)):
        raise Fault("invalid_request","请提供导出时生成的 SHA-256。")
    if identity(source)!=before:
        raise Fault("backup_changed")
    review=dict(via=via,stamp=review_stamp(key,snap.token,sha,before,via)) if sha else None
    from receiver_v2 import inventory
    groups,_=inventory(doc["receipts"])
    return dict(token=snap.token,sha256=sha,review=review,
        partial=[g for g in groups if g["missing"] or g["skipped"]],
        files=len(doc["files"]),total=sum(r["bytes"] for r in doc["files"]),
        can_repair=bool(matching(snap,doc)),retained=sorted(set(snap.ids)-set(doc["receipts"])),
        sources=[dict(component=k,count=len(v["files"]),active=k in snap.ids,
                      current=snap.pins[k].g["revision"] if k in snap.pins else None,
                      incoming=doc["versions"][k]) for k,v in doc["receipts"].items()])


def rebase(ctx,receipt,component,destinations,*,repair=False):
    files=receipt["files"]
    links={destinations[rel]:sha for rel,sha in files.items()}
    attrs={k:v for k,v in receipt.items() if k!="files"}
    def rel(r):
        if r not in files:
            raise Fault("archive_format","资料登记指向归档之外。")
        return relative(ctx.root,destinations[r])
    def directory(r):
        data_path(r)
        sample=next((n for n in files if n.startswith(r+"/")),None)
        if not sample:
            raise Fault("archive_format","索引缺少配套目录。")
        suffix=len(PurePosixPath(sample).parts)-len(PurePosixPath(r).parts)
        return relative(ctx.root,destinations[sample].parents[suffix-1])
    for field in ("database","binding","proof","path"):
        if field in attrs:
            attrs[field]=rel(attrs[field])
    if component=="pubchem" and attrs.get("bands"):
        # Each band can live in a different generation. Derive its directory
        # from the pinned raw file, including when relocating a repaired ZIP.
        base=attrs["folder"]
        attrs["folder"]=str(PurePosixPath(rel(base+"/snapshot.json")).parent)
        origins={}
        for stem in attrs["bands"]:
            old=attrs.get("origins",{}).get(stem,base)
            origin=PurePosixPath(rel(old+"/raw/"+stem+".sdf.gz")).parent.parent.as_posix()
            if origin!=attrs["folder"]:
                origins[stem]=origin
        attrs["origins"]=origins
    else:
        if "folder" in attrs:
            attrs["folder"]=directory(attrs["folder"])
        if "origins" in attrs:
            attrs["origins"]={k:directory(v) for k,v in attrs["origins"].items()}
    if component in ("documents","personal"):
        attrs["items"]=[dict(item,path=rel(item["path"])) for item in attrs["items"]]
        # A restored archive cannot authorize using another computer's local model.
        if not repair:
            attrs.pop("semantic",None)
    if component=="names":
        from assets_v2 import names_receipt
        # Validate the index ledger and read a real bucket before switching the binding.
        names_receipt(ctx,member(ctx.root,attrs["binding"]))
    return generation(ctx,component,links,**attrs)


def coupled(pin):
    """Only group files addressed relative to a reader's fixed directory."""
    rec=pin.data
    if pin.component=="pubchem":
        from current_sdf_reader import TYPES
        for stem in rec["bands"]:
            base=rec.get("origins",{}).get(stem,rec["folder"])
            members={base+"/"+folder+"/"+stem+suffix for folder,suffix in TYPES.values()}
            members.add(base+"/receipts/"+stem+".sdf.gz.json")
            if not members.issubset(rec["files"]):
                raise Fault("bad_index")
            yield members
    elif pin.component in ("names","bioassay","pathways","ecotox"):
        ref={"names":"binding","bioassay":"proof","pathways":"folder","ecotox":"database"}[pin.component]
        base=PurePosixPath(rec[ref])
        if ref!="folder":
            base=base.parent
        yield {rel for rel in rec["files"] if PurePosixPath(rel).is_relative_to(base)}


def write_member(ctx,stream,tmp,dest,sha,size):
    digest=hashlib.sha256()
    written=0
    with tmp.open("xb") as out:
        while block:=stream.read(4*MIB):
            ctx.cancel()
            written+=len(block)
            if written>size:
                raise Fault("hash_mismatch")
            digest.update(block)
            out.write(block)
        out.flush()
        os.fsync(out.fileno())
    if written!=size or digest.hexdigest()!=sha:
        raise Fault("hash_mismatch","原件与归档清单不符。")
    dest.parent.mkdir(parents=True,exist_ok=True)
    publish(tmp,dest)
    verify(ctx,dest,sha,size,force=True)


def repair(ctx,z,source,before,sha):
    """Never overwrite a damaged file or take an index binding from the backup."""
    from receiver_v2 import baseline
    snap=Snapshot(ctx.service,ctx.key,ctx.args["token"],ctx.cancel)
    if snap.example:
        raise Fault("invalid_request")
    doc=header(z)
    links=matching(snap,doc)
    if not links:
        raise Fault("version_conflict","当前启用的文件清单与备份不一致，不能混用。")
    rows={r["path"]:r for r in doc["files"]}
    failed=set()
    destinations={}
    observed={}
    for i,(rel,name) in enumerate(links.items()):
        ctx.report("定位缺失或损坏文件",done=i,total=len(links),unit="files")
        path=member(ctx.root,rel)
        row=rows[name]
        try:
            expected=identity(path)
            verify(ctx,path,row["sha256"],row["bytes"],force=True)
            observed[path]=expected
        except Fault as exc:
            if exc.code not in ("hash_mismatch","missing"):
                raise
            failed.add(rel)
        destinations[rel]=path
    write=set(failed)
    if failed:
        for key in doc["receipts"]:
            for group in coupled(snap.pins[key]):
                if group & failed:
                    write.update(group)
    # A private, stable generation for this job permits restart without
    # attaching incomplete files or aliasing the old files via hard links.
    root=member(ctx.private,"restored/"+ctx.family[:24])
    needed=0
    ready=set()
    for rel in write:
        path=member(root,short_name(rel))
        row=rows[links[rel]]
        if path.exists():
            verify(ctx,path,row["sha256"],row["bytes"],force=True)
            ready.add(rel)
            observed[path]=identity(path)
        else:
            needed+=row["bytes"]
        destinations[rel]=path
    if len(set(destinations.values()))!=len(links):
        raise Fault("archive_format","还原相对路径冲突。")
    if write:
        check_room(ctx.root,needed,floor=128*MIB)
        root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root,prefix="preparing-") as td:
            for i,rel in enumerate(sorted(write-ready)):
                ctx.report("另存已核验的修复文件",done=i+len(ready),total=len(write),unit="files")
                name=links[rel]
                row=rows[name]
                dest=destinations[rel]
                with (z.open("library/"+name) if rel in failed else member(ctx.root,rel).open("rb")) as stream:
                    write_member(ctx,stream,member(safe(td),"incoming"),dest,row["sha256"],row["bytes"])
                observed[dest]=identity(dest)
    changes=[]
    versions={}
    for key in doc["receipts"]:
        pin=snap.pins[key]
        versions[key]=pin.g["revision"]
        if write.intersection(pin.data["files"]):
            change=rebase(ctx,pin.data,key,destinations,repair=True)
            changes.append(change)
            versions[key]=change["revision"]
    for path,expected in observed.items():
        ctx.cancel()
        if identity(path)!=expected:
            raise Fault("source_changed")
    if identity(source)!=before:
        raise Fault("source_changed")
    snap.ensure()
    copied=len(write-failed)
    kept=len(links)-len(write)
    receipt=dict(repaired=len(failed),copied=copied,reused=kept,
                 message=f"修复 {len(failed):,} 份，另存配套文件 {copied:,} 份，原位复用 {kept:,} 份。原件已保留。")
    last=baseline(ctx)
    # A local repair alone never counts as a cross-computer restoration.
    if last and last["sha256"]==sha and all(snap.pins[k].g["revision"]==last["versions"].get(k) for k in versions):
        receipt["transfer"]=dict(last,versions=versions,session=ctx.service.session,repair=True)
    return receipt,changes


def prepare_restore(ctx,doc,sha):
    # A previous interrupted restore may have left both good and damaged
    # members. Never overwrite a member. Keep coupled indexes together when
    # an existing byte mismatch requires a separate set of files.
    names=[sha[:24],signature(["alternate",sha])[:24],signature([sha,ctx.family])[:24]]
    if ctx.job!=ctx.family:
        names.append(signature([sha,ctx.job])[:24])
    for attempt,name in enumerate(names):
        root=member(ctx.private,"restored/"+name)
        destinations={}
        observed={}
        needed=0
        try:
            for row in doc["files"]:
                ctx.cancel()
                rel=row["path"]
                path=member(root,short_name(rel))
                if path.exists():
                    expected=identity(path)
                    verify(ctx,path,row["sha256"],row["bytes"],force=True)
                    observed[path]=expected
                else:
                    needed+=row["bytes"]
                destinations[rel]=path
        except Fault as exc:
            if exc.code!="hash_mismatch" or attempt+1==len(names):
                raise
            ctx.report("保留异常副本，准备另存完整备份")
            continue
        if len(set(destinations.values()))!=len(destinations):
            raise Fault("archive_format","还原相对路径冲突。")
        check_room(ctx.root,needed,floor=128*MIB)
        root.mkdir(parents=True,exist_ok=True)
        return root,destinations,observed,attempt>0


def restore(ctx):
    args=ctx.args
    source=safe(args["path"],file=True)
    sha=args["sha256"]
    if not isinstance(sha,str) or not SHA.fullmatch(sha):
        raise Fault("invalid_request","请提供导出时生成的 SHA-256。")
    if stamp(ctx.service,ctx.key)[0]!=args["token"]:
        raise Fault("version_conflict")
    before=identity(source)
    confirm_review(ctx.key,args,before)
    ctx.report("核对整库 ZIP 的 SHA-256")
    verify(ctx,source,sha,force=True)
    if before!=identity(source):
        raise Fault("backup_changed")
    if ctx.kind=="repair_library":
        with zipfile.ZipFile(source) as z:
            return repair(ctx,z,source,before,sha)
    with zipfile.ZipFile(source) as z:
        doc=header(z)
        archive_bytes=source.stat().st_size
        root,destinations,observed,separate=prepare_restore(ctx,doc,sha)
        reused=len(observed)
        with tempfile.TemporaryDirectory(dir=root,prefix="preparing-") as td:
            for i,row in enumerate(doc["files"]):
                ctx.report("恢复并核验归档资料",done=i,total=len(doc["files"]),unit="files",label=row["component"])
                rel=row["path"]
                dest=destinations[rel]
                if dest in observed:
                    # Reuse only files independently read during this attempt.
                    # A file appearing after preflight must not be overwritten.
                    continue
                tmp=member(safe(td),"incoming")
                with z.open("library/"+rel) as stream:
                    write_member(ctx,stream,tmp,dest,row["sha256"],row["bytes"])
                observed[dest]=identity(dest)
    changes=[rebase(ctx,r,c,destinations) for c,r in doc["receipts"].items()]
    # A previously read member can change while the rest of a large archive
    # is being restored. Check the entire set again before publishing bindings.
    ctx.report("确认恢复文件和版本",done=0,total=len(observed),unit="files")
    for i,(path,expected) in enumerate(observed.items(),1):
        ctx.cancel()
        if identity(path)!=expected:
            raise Fault("source_changed","恢复文件在接入前发生变化，原版本已保留。")
        if i%128==0 or i==len(observed):
            ctx.report("确认恢复文件和版本",done=i,total=len(observed),unit="files")
    if before!=identity(source) or stamp(ctx.service,ctx.key)[0]!=args["token"]:
        raise Fault("version_conflict")
    # Save the baseline atomically with activation. A failed restore cannot
    # supersede the previous baseline and receipts contain no file locations.
    from receiver_v2 import inventory
    _,digest=inventory(doc["receipts"])
    if inventory({c["component"]:c["receipt"] for c in changes})[1]!=digest:
        raise Fault("archive_format","恢复后的组件或文件摘要与备份清单不符。")
    # Restored revision IDs change with the new directory. Retain the source
    # version digest separately, never the source names or document paths.
    origin=dict(version=doc["software"],archive_bytes=archive_bytes,
                versions_sha256=signature(doc["versions"]))
    transfer=dict(session=ctx.service.session,sha256=sha,files=len(destinations),backup_origin=origin,
                  bytes=sum(r["bytes"] for r in doc["files"]),inventory_sha256=digest,
                  handoff_checked=args.get("review",{}).get("via")=="handoff",
                  versions={c["component"]:c["revision"] for c in changes})
    note="检测到异常副本，已单独恢复，异常文件和原有版本均已保留。" if separate else "原有版本已保留。"
    return dict(message=f"核对并恢复 {len(changes)} 组资料，共 {len(destinations):,} 个文件。{note}",
                reused=reused,preserved_damaged_copy=separate,transfer=transfer),changes
