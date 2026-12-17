"""Copy active files and portable checkpoints into a separate, initially empty library."""
import os
from pathlib import Path
import re
import shutil
import tempfile

from assets_v2 import member, signature, verify
from catalogue_v2 import Snapshot, request_text
from diagnostics import Fault
from exports_v2 import external_folder
from library_v2 import LEAF, MARKER, OWNER, lease, scoped
from restore_v2 import data_path, write_member
from store_v2 import VERSION, atomic, identity, pack, read_object, safe, uid
from transport import MIB, check_room

MARGIN=128*MIB
PENDING=".fish-migration.json"
PART=re.compile(r"\.ft-[a-f0-9]{24}\.part")


def checkpoints(snap):
    # Only the transfer engine's digest-pinned .part/.ranges pairs travel.
    # Validator-only downloads, legacy files, task arguments and logs stay put.
    for area in ("sources","archives","versions","repairs"):
        root=member(snap.root,".fish-v2/"+area)
        if not root.is_dir():
            continue
        for folder,dirs,files in os.walk(root):
            snap.cancel()
            base=safe(folder)
            for child in dirs:
                safe(base/child)
            for name in files:
                if not PART.fullmatch(name):
                    continue
                part=safe(base/name,file=True)
                ledger=safe(part.with_suffix(".ranges"))
                valid=ledger.is_file() and 36<=ledger.stat().st_size<=64*MIB
                if valid:
                    with ledger.open("rb") as handle:
                        valid=handle.read(4)==b"FTR2"
                yield (part,ledger) if valid else ()


def folder_id(folder):
    stat=safe(folder).stat()
    return [str(stat.st_dev),str(stat.st_ino)]


def inventory(snap,path):
    if snap.example:
        raise Fault("invalid_request","示例资料与个人资料分开管理。")
    folder=external_folder(snap,request_text(path,2048))
    disk=folder_id(folder)
    root=safe(folder/LEAF)
    rows={}
    seen=set()
    def add(rel,source,sha):
        snap.cancel()
        name=data_path(rel).casefold()
        if (name in seen or name in {MARKER,PENDING,".fish-intake.lock",".fish-v2/library.json"}
                or name.startswith(".fish-v2/exports/")):
            raise Fault("unsafe_path","资料清单含重复或保留的路径。")
        seen.add(name)
        size=safe(source,file=True).stat().st_size
        rows[rel]=(size,sha,None if sha else identity(source))
    for _,rel,sha in snap.files():
        add(rel,member(snap.root,rel),sha)
    active=len(rows)
    partial=skipped=0
    for pair in checkpoints(snap):
        if not pair:
            skipped+=1
            continue
        partial+=1
        for src in pair:
            add(src.relative_to(snap.root).as_posix(),src,None)
    if not rows:
        raise Fault("no_library","没有可迁移的启用资料或支持跨盘续传的断点。")
    snap.ensure()
    total=sum(row[0] for row in rows.values())
    quote=signature([snap.token,disk,str(root),rows])
    if folder_id(folder)!=disk:
        raise Fault("version_conflict","清点过程中目标位置已变化，请重新预览。")
    return root,rows,disk,dict(token=snap.token,path=str(folder),quote=quote,files=active,partial=partial,
                         skipped=skipped,total=total,budget=total+MARGIN,free=shutil.disk_usage(folder).free,
                         same_volume=folder.stat().st_dev==snap.root.stat().st_dev)


def plan(service,key,path,cancel=lambda:None):
    root,_,_,details=inventory(Snapshot(service,key,cancel=cancel),path)
    if root.exists():
        raise Fault("version_conflict","目标已有同名目录。换一个文件夹，或从原任务继续未完成的迁移。")
    return details


def run(ctx):
    snap=Snapshot(ctx.service,ctx.key,ctx.args["token"],ctx.cancel)
    ctx.report("重新核对迁移范围和目标磁盘")
    root,rows,disk,info=inventory(snap,ctx.args["path"])
    if info["quote"]!=ctx.args["quote"]:
        raise Fault("version_conflict","资料、断点或目标位置已变化，请重新预览。")
    def check_target():
        if folder_id(root.parent)!=disk:
            raise Fault("version_conflict","目标磁盘或目录已变化，请重新预览。")
    check_target()
    intent=dict(format=1,job=ctx.family,quote=info["quote"])
    marker=member(root,PENDING)
    if root.exists():
        if not ctx.row.get("parent_id") or not marker.is_file() or read_object(marker,4096)!=intent:
            raise Fault("version_conflict","同名目录已存在，未写入已有资料。")
    else:
        check_room(root.parent,info["total"],floor=MARGIN)
        check_target()
        root.mkdir()
        atomic(marker,pack(intent).encode())
    check_target()
    destination_id=folder_id(root)
    ctx.holds.enter_context(lease(root/".fish-intake.lock"))
    def guard():
        ctx.cancel()
        check_target()
        if folder_id(root)!=destination_id or read_object(marker,4096)!=intent:
            raise Fault("version_conflict","目标磁盘或迁移记录已变化。")
        scoped(ctx.service,ctx.library)
    guard()
    # An interrupted copy may reuse only independently rehashed targets.
    pending=[]
    copied={}
    required=0
    reused=0
    for rel,(size,sha,stamp) in rows.items():
        ctx.cancel()
        src=member(snap.root,rel)
        dest=member(root,rel)
        if stamp is not None:
            if identity(src)!=stamp:
                raise Fault("source_changed")
            sha=ctx.store.hash(src,ctx.cancel,force=True)
        if dest.exists():
            verify(ctx,dest,sha,size,force=True)
            copied[dest]=identity(dest)
            reused+=size
        else:
            required+=size
            pending.append((src,dest,size,sha,stamp))
    check_room(root,required,floor=MARGIN)
    if reused:
        ctx.event("reused",dict(bytes=reused))
    last=required
    with tempfile.TemporaryDirectory(dir=root,prefix=".incoming-") as tmp:
        for src,dest,size,sha,stamp in pending:
            ctx.report("复制并回读新资料库",done=len(copied),total=len(rows),unit="files")
            if last-required>=64*MIB or size>=64*MIB:
                guard()
                check_room(root,required,floor=MARGIN)
                last=required
            before=identity(src)
            if stamp is not None and stamp!=before:
                raise Fault("source_changed")
            with src.open("rb") as stream:
                write_member(ctx,stream,member(Path(tmp),"incoming"),dest,sha,size)
            if identity(src)!=before:
                raise Fault("source_changed")
            copied[dest]=identity(dest)
            required-=size
    guard()
    snap.ensure()
    for path,expected in copied.items():
        ctx.cancel()
        if identity(path)!=expected:
            raise Fault("source_changed","副本在登记前发生变化。")
    changes=[]
    for component,pin in snap.pins.items():
        receipt=dict(pin.data)
        receipt.pop("semantic",None)
        changes.append(dict(component=component,receipt=receipt,expected=None,
                            revision=signature([component,receipt])))
    # A cancelled or damaged copy is never registered. The current library
    # stays selected even after the target has been committed successfully.
    guard()
    for rel,content in [(".fish-v2/library.json",dict(format=1,id=ctx.family)),
                        (MARKER,dict(schema=OWNER,desktop=VERSION,example=False))]:
        path=member(root,rel)
        if path.exists():
            if read_object(path,4096)!=content:
                raise Fault("version_conflict")
        else:
            atomic(path,pack(content).encode())
    guard()
    ctx.migration=dict(key=uid(),root=str(root),stamp=ctx.family)
    return dict(message=f"已复制并回读 {info['files']:,} 份文件、{info['partial']:,} 组断点。原库仍在使用。",
                destination=ctx.migration["key"],files=info["files"],partial=info["partial"],
                skipped=info["skipped"],bytes=info["total"],reused=reused),changes
