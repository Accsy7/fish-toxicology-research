"""Restore a complete, verified data ZIP without replacing existing files or registrations."""
import hashlib
import json
from pathlib import PurePosixPath
import re
import stat
import tempfile
import zipfile

from assets_v2 import generation,member,relative,signature,verify,BASE_SHA
from catalogue_v2 import Snapshot,stamp
from diagnostics import Fault
from documents_v2 import unique
from store_v2 import COMPONENTS,safe,identity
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
                body["example"] is not False or not body["files"] or not body["receipts"]):
            raise bad
        if len(members)!=len(body["files"])+1 or len({m.filename.casefold() for m in members})!=len(members):
            raise bad
        declared={}
        for row in body["files"]:
            rel=data_path(row["path"])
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


def plan(service,key,args):
    source=safe(args["path"],file=True)
    snap=Snapshot(service,key)
    if snap.example:
        raise Fault("invalid_request","请在个人资料库恢复。")
    try:
        with zipfile.ZipFile(source) as z:
            doc=header(z)
    except zipfile.BadZipFile as exc:
        raise Fault("archive_format") from exc
    return dict(token=snap.token,files=len(doc["files"]),total=sum(r["bytes"] for r in doc["files"]),
        retained=sorted(set(snap.ids)-set(doc["receipts"])),
        sources=[dict(component=k,count=len(v["files"]),active=k in snap.ids,
                      current=snap.pins[k].g["revision"] if k in snap.pins else None,
                      incoming=doc["versions"][k]) for k,v in doc["receipts"].items()])


def rebase(ctx,receipt,component,destinations):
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
    if "folder" in attrs:
        attrs["folder"]=directory(attrs["folder"])
    if "origins" in attrs:
        attrs["origins"]={k:directory(v) for k,v in attrs["origins"].items()}
    if component in ("documents","personal"):
        attrs["items"]=[dict(item,path=rel(item["path"])) for item in attrs["items"]]
        # A restored archive cannot authorize using another computer's local model.
        attrs.pop("semantic",None)
    if component=="names":
        from assets_v2 import names_receipt
        # Validate the index ledger and read a real bucket before switching the binding.
        names_receipt(ctx,member(ctx.root,attrs["binding"]))
    return generation(ctx,component,links,**attrs)


def restore(ctx):
    args=ctx.args
    source=safe(args["path"],file=True)
    sha=args["sha256"]
    if not SHA.fullmatch(sha):
        raise Fault("invalid_request","请提供导出时生成的 SHA-256。")
    if stamp(ctx.service,ctx.key)[0]!=args["token"]:
        raise Fault("version_conflict")
    before=identity(source)
    ctx.report("核对整库 ZIP 的 SHA-256")
    verify(ctx,source,sha,force=True)
    root=member(ctx.private,"restored/"+sha[:24])
    root.mkdir(parents=True,exist_ok=True)
    destinations={}
    with zipfile.ZipFile(source) as z:
        doc=header(z)
        needed=0
        for row in doc["files"]:
            rel=row["path"]
            # Avoid repeatedly nesting prior restore prefixes on successive moves.
            short=re.sub(r"^\.fish-v2/restored/[0-9a-f]{24}/","",rel)
            path=member(root,short)
            if path.exists():
                verify(ctx,path,row["sha256"],row["bytes"])
            else:
                needed+=row["bytes"]
            destinations[rel]=path
        if len(set(destinations.values()))!=len(destinations):
            raise Fault("archive_format","还原相对路径冲突。")
        check_room(root,needed,floor=128*MIB)
        with tempfile.TemporaryDirectory(dir=root,prefix="preparing-") as td:
            for i,row in enumerate(doc["files"]):
                ctx.report("恢复并核验归档资料",done=i,total=len(doc["files"]),unit="files",label=row["component"])
                rel=row["path"]
                dest=destinations[rel]
                if dest.exists():
                    verify(ctx,dest,row["sha256"],row["bytes"])
                    continue
                tmp=member(safe(td),"incoming")
                digest=hashlib.sha256()
                with z.open("library/"+rel) as source_file,tmp.open("xb") as out:
                    while block:=source_file.read(4*MIB):
                        ctx.cancel()
                        digest.update(block)
                        out.write(block)
                if digest.hexdigest()!=row["sha256"] or tmp.stat().st_size!=row["bytes"]:
                    raise Fault("hash_mismatch","原件与归档清单不符。")
                dest.parent.mkdir(parents=True,exist_ok=True)
                publish(tmp,dest)
                verify(ctx,dest,row["sha256"],row["bytes"])
    if before!=identity(source) or stamp(ctx.service,ctx.key)[0]!=args["token"]:
        raise Fault("version_conflict")
    changes=[rebase(ctx,r,c,destinations) for c,r in doc["receipts"].items()]
    # Save the baseline atomically with activation. A failed restore cannot
    # supersede the previous baseline and receipts contain no file locations.
    transfer=dict(session=ctx.service.session,sha256=sha,files=len(destinations),
                  versions={c["component"]:c["revision"] for c in changes})
    return dict(message=f"核对并恢复 {len(changes)} 组资料，共 {len(destinations):,} 个文件。原有版本已保留。",
                transfer=transfer),changes
