"""Desktop bridge for the fixed, local Dataverse release reader. No browser credentials."""
import hashlib
import json
from pathlib import Path
import tempfile

from assets_v2 import BASE_LIST,base,member,copy_verified
from diagnostics import Fault
from library_v2 import scoped
from store_v2 import read_object,safe
from transport import check_room,GIB

HISTORIC="base-media-recovery.json"
HISTORIC_RELEASE="a07b7e98272207ea5bd29675960c0c029cebb7db815ff0572dd71477bb984cb3"
NOTES_SHA="c3f16ef41809ea44fb52bac8ef408d7295131349c18524a9bbf37b4b09628dea"
PINS={
    HISTORIC:"78825487fc7341446fe90f4d16d471ef9d90026a7e5660884dccafe7c4789dde",
    "public-base-recovery.json":"ddb7e25e50bf323777408bfc9a58f2350dbd48008fcb4e7b83d971c562e2b91f",
    "public-base-parts.json":"eee18c90042f5cbf80e8220d4855620caf6221ceecbf081c345794005590dc89",
    "dataverse-files.json":"d069e6fc866cf4e7ef5b033afee1eaf1fe253da5295dfb7d2d8996531ec7b45c",
    "reader-files.json.gz":BASE_LIST,
}


# Browser media is sufficient for the public edition. No registry of private
# attachment ids, file lists or per-user material is bundled with the program.
FRAGMENT_BYTES=128*1024**2


def from_release(raw):
    import public_current_base as current
    if len(raw)!=current.RELEASE_BYTES or hashlib.sha256(raw).hexdigest()!=current.RELEASE_SHA:
        raise Fault("hash_mismatch","请使用同版原始基础发行清单。")
    release=json.loads(raw.decode("utf-8-sig"))
    if release["schema"]!="fish-base-exact-restore-v1":
        raise Fault("source_invalid")
    files=[]
    objects={}
    split={}
    for entry in release["objects"]:
        name=entry["name"]
        if name in objects:
            raise Fault("source_invalid")
        size=entry["bytes"]
        objects[name]=dict(bytes=size,sha256=entry["sha256"],
                           kind="zip" if name.endswith(".zip") else "tar-segments")
        if size>current.BUNDLE_LIMIT:
            n=(size+FRAGMENT_BYTES-1)//FRAGMENT_BYTES
            split[name]=[dict(name=f"{name}.part-{i+1:04d}-of-{n:04d}.bin",
                              bytes=min(size-i*FRAGMENT_BYTES,FRAGMENT_BYTES)) for i in range(n)]
    for item in release["files"]:
        route=item["route"].copy()
        route["object"]=route.pop("object_name")
        obj=objects[route["object"]]
        if obj["sha256"]!=route["object_sha256"] or obj["bytes"]!=route["object_bytes"]:
            raise Fault("source_invalid")
        files.append(dict(path=item["path"],bytes=item["bytes"],sha256=item["sha256"],route=route))
    # Keep the same field order and trailing LF as the earlier recovery journal.
    result=dict(schema="fish-full-recovery-manifest-v1",scope=release["revision"],files=files,objects=objects)
    return (json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n").encode(),split


def metadata(service,key,args,cancel):
    record=service.store.get("library",key)
    if record["mode"]=="example" or key!=service.store.selected():
        raise Fault("version_conflict")
    root=scoped(service,record)
    folder=args.get("owner") or record.get("owner")
    result={}
    for name,sha in PINS.items():
        p=member(root,".fish-v2/catalog/"+name)
        if not p.exists() and folder:
            p=member(safe(folder),"software/app/"+name)
        if not p.is_file():
            continue
        if service.store.hash(p,cancel)!=sha:
            raise Fault("hash_mismatch",name)
        result[name]=p
    return root,result


def prepare(service,key,args,cancel=lambda:None):
    import public_current_base as current
    import full_recovery as engine
    root,paths=metadata(service,key,args,cancel)
    src=safe(args["path"]) if args.get("path") else None
    if src and not src.is_dir():
        raise Fault("missing","请选择存放基础库下载文件的目录。")
    release=member(src,current.RELEASE) if src else None
    historical=bool(release and release.is_file() and release.stat().st_size<=4*1024**2
                    and service.store.hash(release,cancel)==HISTORIC_RELEASE)
    if historical and HISTORIC not in paths:
        raise Fault("missing","这是个人历史版介质，请先重新导入 .21 清单。")
    standalone=not historical and not (set(PINS)-{HISTORIC}).issubset(paths)
    raw=None
    if standalone:
        probe=current.BrowserMedia(src,{}, {})
        raw=probe.manifest_bytes
        saved=member(root,".fish-v2/catalog/"+current.RELEASE)
        if raw is None and saved.is_file() and saved.stat().st_size==current.RELEASE_BYTES:
            raw=saved.read_bytes()
        if raw is None:
            if release and release.is_file():
                raise Fault("hash_mismatch","发行清单版本不符。请核对同版清单和附件。")
            raise Fault("missing","请选择含 fish-base-current-release.json 的获准下载目录，或导入 .21 清单。")
        listing,split=from_release(raw)
    else:
        listing=paths[HISTORIC if historical else "public-base-recovery.json"]
    doc,_=engine.manifest(listing)
    if historical:
        # This edition uses a distinct set of 98 full archives plus a manifest.
        # Never mix in a Dataverse part or offer a public substitute.
        split={}
        media=current.BrowserMedia(None,doc["objects"],split)
        media.has_manifest=True
        for name,obj in doc["objects"].items():
            p=member(src,name)
            if p.is_file() and p.stat().st_size==obj["bytes"]:
                media.files[name]=(p,None)
    elif standalone:
        media=current.BrowserMedia(src,doc["objects"],split)
        media.has_manifest=True
        ids={}
    else:
        parts=read_object(paths["public-base-parts.json"])
        ids=read_object(paths["dataverse-files.json"])
        if parts["manifest_sha256"]!=current.RELEASE_SHA:
            raise Fault("hash_mismatch")
        split={row["name"]:row["parts"] for row in parts["archives"]}
        media=current.BrowserMedia(src,doc["objects"],split)
    target=member(root,"base-data" if historical else "public-base-data")
    remaining={row["path"] for row in doc["files"]}
    if target.exists():
        state=engine.status(listing,target)
        if state["changed_files"]:
            raise Fault("hash_mismatch","已恢复文件发生变化。请保留原件，换一个空资料库恢复。")
        remaining=set(state["missing_files"])
        media.verified_target=True
    needed={}
    size=0
    for row in doc["files"]:
        if row["path"] in remaining:
            needed.setdefault(row["route"]["object"],[]).append(row)
            size+=row["bytes"]
    layouts={}
    missing=[]
    if not (media.has_manifest or media.verified_target):
        missing.append((current.RELEASE,current.RELEASE_BYTES))
    largest=0
    for name in needed:
        cancel()
        obj=doc["objects"][name]
        paths_for_file=media.layout(name,obj)
        if paths_for_file:
            layouts[name]=paths_for_file
            if len(paths_for_file)>1 or paths_for_file[0][0][1] is not None:
                largest=max(largest,obj["bytes"])
        elif name not in media.files:
            for part in split.get(name,[dict(name=name,bytes=obj["bytes"])]):
                if part["name"] not in media.files:
                    missing.append((part["name"],part["bytes"]))
    # Only fixed, publicly documented file IDs. The default browser handles permissions.
    batches=[]
    for name,count in ([] if historical or standalone else missing):
        ident=ids.get(name)
        if type(ident) is not int or ident<=0:
            raise Fault("source_invalid","基础库清单缺少附件编号。")
        if not batches or batches[-1]["bytes"]+count>current.BUNDLE_LIMIT or len(batches[-1]["ids"])>=40:
            batches.append(dict(ids=[],bytes=0))
        batches[-1]["ids"].append(ident)
        batches[-1]["bytes"]+=count
    for group in batches:
        group["url"]="https://dataverse.harvard.edu/api/access/datafiles/"+",".join(map(str,group["ids"]))+"?format=original"
    info=dict(historical=historical,standalone=standalone,total=len(doc["files"]),restored=len(doc["files"])-len(remaining),archives=len(needed),
              ready=len(layouts),missing=[name for name,_ in missing],batches=batches,
              expanded=size,overhead=largest,budget=size+largest+16*GIB)
    return info,paths,root,target,doc,layouts,listing,raw


def inspect_media(service,key,args):
    try:
        return prepare(service,key,args)[0]
    except (ValueError,KeyError) as exc:
        raise Fault("source_invalid","无法读取基础库清单或恢复记录。") from exc


def recover(ctx):
    import full_recovery as engine
    from public_base_media import archive_path
    try:
        info,paths,root,target,doc,layouts,listing,raw=prepare(ctx.service,ctx.key,ctx.args,ctx.cancel)
        if info["missing"] or info["ready"]!=info["archives"]:
            raise Fault("missing","归档或分片尚不完整，请预览缺件并补齐。")
        for name,p in paths.items():
            copy_verified(ctx,p,member(ctx.private,"catalog/"+name),PINS[name])
        if raw is not None:
            import public_current_base as current
            with tempfile.TemporaryDirectory(dir=ctx.private,prefix="release-") as folder:
                source=Path(folder)/current.RELEASE
                source.write_bytes(raw)
                copy_verified(ctx,source,member(ctx.private,"catalog/"+current.RELEASE),current.RELEASE_SHA)
        else:
            listing=member(ctx.private,"catalog/"+(HISTORIC if info["historical"] else "public-base-recovery.json"))
        check_room(root,info["expanded"]+info["overhead"],floor=16*GIB)
        if not target.exists():
            engine.initialize(listing,target)
        for i,(name,layout) in enumerate(layouts.items()):
            ctx.report("恢复基础分发库",label=name,done=i,total=len(layouts),unit="files")
            with tempfile.TemporaryDirectory(dir=ctx.private,prefix="base-") as td:
                scratch=Path(td)
                with archive_path(layout,doc["objects"][name],scratch,ctx.cancel) as source:
                    mapping=scratch/"media.json"
                    engine.new_file(mapping,engine.encoded(dict(schema="fish-full-recovery-media-v1",
                                                                objects={name:str(source)})))
                    engine.apply_object(listing,target,mapping,name,checkpoint=lambda *_:ctx.cancel())
        state=engine.status(listing,target)
        if state["missing_files"] or state["changed_files"]:
            raise Fault("hash_mismatch","基础分发库仍有缺失或不相符的文件，原版本已保留。")
        change=base(ctx)
        if change["receipt"]["count"]<info["total"]:
            raise Fault("bad_index","恢复资料和查询清单未能完整绑定。")
        note="。已按个人历史版介质核对。" if info["historical"] else "。本地授权别名与其他来源另行核对。"
        return dict(message=change["receipt"]["label"]+note),[change]
    except (ValueError,KeyError) as exc:
        raise Fault("source_invalid","恢复清单、分片或目标记录不符。请保留原件并核对同一版本的附件。") from exc


REFERENCES={
    "data-dictionary.csv":("0c8379edeb0d727a306d23a6cd0b9863ff684d2a68c836865087d79823e6ab7e","text/csv"),
    "schema.sql":("144b78dc30402f0c2780595232b7224307bbf03e80d74647df1d76e37e2c52a3","application/sql"),
    "base-files.json":("f4d5d35ffaa597d3b34dca6b5ddbae6f2cc1d0b61ff3c5f683a5b2754429b762","application/json"),
    "fish-base-current-release.json":("acb930b5d6ea3fc7d3592fc13ac10b15a1839ff2202059f51cc460170571845b","application/json"),
}


def read_notes(source):
    """A read-only historic reference, kept outside the active evidence tables."""
    import json
    if not isinstance(source,str) or not source.strip():
        raise Fault("invalid_request","请选择 .21 换机 ZIP。")
    entry="release-reference/project-research-notes.json"
    body=catalog_members(source,{entry:NOTES_SHA})[entry]
    fields=("id","kind","title","evidence_kind","conditions","note","source","locator",
            "reviewed_access","subject","predicate","object","direction")
    try:
        doc=json.loads(body)
        if doc["schema"]!="fish-project-notes-v1" or not doc["records"]:
            raise ValueError()
        items=[]
        for row in doc["records"]:
            if row["kind"] not in ("study","gap","mechanism") or not row["note"] or not row["source"]:
                raise ValueError()
            items.append({k:str(row[k]) for k in fields if row.get(k) is not None})
        return dict(items=items,version=doc["source_version"],credits=doc["credits"],scope=doc["scope"])
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise Fault("archive_format","项目研究笔记与原版格式不符。") from exc


def reference(source,name):
    """Allow a release reference download even before attaching a library."""
    if not isinstance(name,str) or name not in REFERENCES or not isinstance(source,str) or not source.strip():
        raise Fault("invalid_request","请选择原版 .21 换机 ZIP 和参考文件。")
    digest,mime=REFERENCES[name]
    entry="release-reference/"+name
    return catalog_members(source,{entry:digest})[entry],mime,name


def catalog_members(source,pins):
    """Read just the requested, digest-pinned members, never extract a program."""
    import hashlib
    import zipfile
    prefix="FishToxicology/software/app/"
    found={}
    try:
        with zipfile.ZipFile(safe(source,file=True)) as z:
            allow={prefix+name:name for name in pins}
            for entry in z.infolist():
                name=allow.get(entry.filename)
                if not name:
                    continue
                if name in found or entry.is_dir() or not 0<entry.file_size<=4*1024**2 or entry.flag_bits&1:
                    raise Fault("source_invalid","换机包中的清单重复或格式异常。")
                data=z.read(entry)
                if hashlib.sha256(data).hexdigest()!=pins[name]:
                    raise Fault("hash_mismatch",name)
                found[name]=data
    except (ValueError,KeyError,RuntimeError,zipfile.BadZipFile,NotImplementedError) as exc:
        if isinstance(exc,Fault):
            raise
        raise Fault("source_invalid","无法读取换机包的清单，请选择原版 .21 ZIP。") from exc
    if set(found)!=set(pins):
        raise Fault("missing","未在此 ZIP 找到完整的 .21 换机清单。")
    return found


def import_catalog(ctx):
    from assets_v2 import DOC_LIST,verify
    from store_v2 import identity
    source=safe(ctx.args["path"],file=True)
    prior=identity(source)
    pins={**PINS,"sources/material_catalog.json":DOC_LIST}
    ctx.report("核对换机包清单")
    data=catalog_members(source,pins)
    if identity(source)!=prior:
        raise Fault("source_changed",source.name)
    destinations={k:member(ctx.private/"catalog",k) for k in pins}
    for k,p in destinations.items():
        if p.exists():
            verify(ctx,p,pins[k])
    with tempfile.TemporaryDirectory(dir=ctx.private,prefix="catalog-") as td:
        for i,(name,body) in enumerate(data.items()):
            ctx.cancel()
            path=safe(Path(td)/str(i))
            path.write_bytes(body)
            copy_verified(ctx,path,destinations[name],pins[name])
            verify(ctx,destinations[name],pins[name])
    receipt,changes=ctx.audit(check_documents=False)
    receipt.update(catalog_files=len(data),message=f"已导入 {len(data)} 份资料清单，未解压程序或文献。"+receipt["message"])
    return receipt,changes
