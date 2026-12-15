"""Adopt data-only rows in the original verified catalogue, preserving source groups."""
from contextlib import closing
import gzip
import json
from pathlib import Path,PurePosixPath
import shutil
import sqlite3
import tempfile

import assets_v2 as assets
from assets_v2 import member,verify,relative,generation,copy_verified
from diagnostics import Fault
from library_v2 import scoped
from queries_v2 import rdonly
from store_v2 import safe,identity
from transport import MIB,check_room,publish

# Group names do not resolve to executable adapters or external URLs.
GROUPS={
    "base":"基础分发库", "epa-toxval":"EPA ToxVal", "fulltext":"全文资料",
    "kegg-local":"本地 KEGG","molecular-sources":"分子来源","originals":"原始资料",
    "rebuilt-sources":"重建来源","source-catalogs":"来源目录","toxref":"ToxRef",
    "ecotox":"ECOTOX 快照","reactome-goa":"Reactome 与 GOA 快照",
    "activity-source":"活性记录快照","bioassay-snapshots":"BioAssay 原件","synonym-source":"同义词原件"
}
EXTENSIONS={".sqlite3",".sqlite",".db",".parquet",".u8",".u32",".json",".csv",".tsv",
            ".xlsx",".dat",".gz",".gzidx",".pdf",".xml",".html",".zip",".png",".txt",
            ".bin",".jsonl",".dump"}


def component(group):
    return "base" if group=="base" else "legacy-"+group


def manifest(service,root,owner,override,cancel=lambda:None):
    path=safe(root/".fish-v2/catalog/reader-files.json.gz")
    if not path.exists():
        base=override or owner
        if not base:
            raise Fault("missing","请选择原版 .21 软件目录以核对 reader-files 清单。")
        path=member(safe(base),"software/app/reader-files.json.gz")
    if not path.is_file() or service.store.hash(path,cancel)!=assets.BASE_LIST:
        raise Fault("hash_mismatch","请使用匹配的 .21 版 reader-files 清单。")
    with gzip.open(path,"rb") as src:
        data=json.loads(src.read(64*MIB))
    if len(data)!=14760 or sum("base" in r[3] for r in data)!=400:
        raise Fault("source_invalid")
    return path,data


def entries(service,key,args,cancel=lambda:None):
    record=service.store.get("library",key)
    if key!=service.store.selected() or record["mode"]=="example":
        raise Fault("version_conflict")
    root=scoped(service,record)
    src=safe(args["path"])
    if not src.is_dir():
        raise Fault("missing","请选择旧资料所在的文件夹。")
    listing,rows=manifest(service,root,record.get("owner"),args.get("owner"),cancel)
    # Inspect only exact paths declared by the pinned list. Never walk a whole disk.
    roots=[src]+[p for prefix in ("current","public-base-data","base-data","prepared-materials","software/app")
                 if (p=member(src,prefix)).is_dir()]
    sources={name:[] for name in GROUPS}
    skipped={name:0 for name in GROUPS}
    for i,row in enumerate(rows):
        if i%128==0:
            cancel()
        rel,groups,size,sha=row[1],row[3],row[4],row[5]
        group=next((name for name in GROUPS if name in groups),None)
        if not group:
            continue
        if PurePosixPath(rel).suffix.lower() not in EXTENSIONS:
            skipped[group]+=1
            continue
        dest=member(root,".fish-v2/legacy/"+group+"/"+rel)
        local=None
        status="missing"
        for base in roots:
            p=base/rel
            if not p.is_file():
                continue
            p=member(base,rel)
            if p.stat().st_size!=size:
                status="changed"
                continue
            local=p
            status="present"
            if p.is_relative_to(root):
                dest=p
            break
        if local and dest.exists():
            if dest.stat().st_size!=size:
                status="changed"
                local=None
            elif dest!=local:
                local=dest
        sources[group].append((rel,local,dest,size,sha,status))
    return listing,sources,skipped


def plan(service,key,args):
    _,sources,skipped=entries(service,key,args)
    rows=[]
    for group,items in sources.items():
        found=[r for r in items if r[1]]
        size=sum(r[3] for r in found if r[1]!=r[2])
        valid=bool(found) and (group!="base" or any(r[0]=="data/fish.sqlite3" for r in found))
        rows.append(dict(group=group,label=GROUPS[group],required=len(items),found=len(found),
                         changed=sum(1 for r in items if r[5]=="changed"),skipped=skipped[group],
                         copy_bytes=size,can_import=valid))
    return dict(groups=rows)


def kegg(ctx,files):
    sources=[path for path in files if path.suffix.lower()==".tsv"]
    if not sources:
        return
    folder=safe(ctx.private/"tables")
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder,prefix="tsv-") as d:
        tmp=Path(d)/"rows.sqlite3"
        with closing(sqlite3.connect(tmp)) as db:
            db.execute("CREATE TABLE kegg_rows(source_file TEXT,line_number INTEGER,field_1 TEXT,field_2 TEXT,text TEXT,PRIMARY KEY(source_file,line_number))")
            for p in sorted(sources):
                ctx.cancel()
                with p.open("rt",encoding="utf-8-sig") as f:
                    for i,line in enumerate(f,1):
                        if i%1024==0:
                            ctx.cancel()
                        value=line.rstrip("\r\n")
                        fields=value.split("\t",2)+[""]
                        db.execute("INSERT INTO kegg_rows VALUES(?,?,?,?,?)",(p.name,i,fields[0],fields[1],value))
                verify(ctx,p,files[p])
            db.commit()
        sha=ctx.store.hash(tmp,ctx.cancel)
        dest=member(folder,sha+".sqlite3")
        if not dest.exists():
            publish(tmp,dest)
        files[dest]=verify(ctx,dest,sha)


def adopt(ctx):
    selection=ctx.args["groups"]
    if not isinstance(selection,list) or not selection or not all(k in GROUPS for k in selection):
        raise Fault("invalid_request")
    selection=list(dict.fromkeys(selection))
    path,groups,skipped=entries(ctx.service,ctx.key,ctx.args,ctx.cancel)
    copy_verified(ctx,path,member(ctx.private,"catalog/reader-files.json.gz"),assets.BASE_LIST)
    needed=sum(r[3] for group in selection for r in groups[group] if r[1] and r[1]!=r[2])
    if needed>ctx.args["max_copy"]:
        raise Fault("source_changed","文件范围发生变化，需要复制的总量超过预览。请重新选择。")
    check_room(ctx.root,needed,floor=128*MIB)
    results=[]
    changes=[]
    for group in selection:
        group_files=groups[group]
        files={}
        main=None
        for i,(rel,p,dest,size,sha,status) in enumerate(group_files):
            if not p:
                continue
            ctx.report("核对旧资料",label=GROUPS[group],done=i,total=len(group_files),unit="files")
            verify(ctx,p,sha,size)
            if dest!=p:
                copy_verified(ctx,p,dest,sha)
            files[dest]=sha
            if rel=="data/fish.sqlite3":
                main=dest
        if not files:
            raise Fault("missing","未找到所选组别的有效原件。")
        extra={}
        if group=="base":
            if not main or files[main]!=assets.BASE_SHA:
                raise Fault("missing","基础库缺少与原清单相符的 data/fish.sqlite3。")
            with closing(rdonly(main)) as db:
                if not db.execute("SELECT 1 FROM taxa WHERE scientific_name=? LIMIT 1",(assets.SCIENTIFIC,)).fetchone():
                    raise Fault("bad_index")
            extra.update(database=relative(ctx.root,main),example=False)
        count=len(files)
        if group=="kegg-local":
            kegg(ctx,files)
        c=component(group)
        old=ctx.store.current(ctx.key,c)
        if old and count<old["receipt"].get("count",0):
            raise Fault("version_conflict","所选资料比在用版本更少，已保留当前版本。")
        label=f"{GROUPS[group]} · {count:,} / {len(group_files):,} 个资料文件"
        results.append(dict(component=c,label=label,partial=count<len(group_files)))
        changes.append(generation(ctx,c,files,count=count,required=len(group_files),label=label,
                                  legacy_group=group,skipped=skipped[group],**extra))
    return dict(message=f"已核对并接入 {len(changes)} 组资料，未执行旧版程序。",checked=results),changes
