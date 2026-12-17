"""Desktop source adapters. Publishers' metadata stays separate from the transfer queue."""
import datetime
import hashlib
import json
from pathlib import Path
import re
import tempfile

from assets_v2 import copy_verified, generation, member, relative, signature, verify
from diagnostics import Fault
from store_v2 import atomic, identity, pack, read_object, safe
from transport import allowed, digests, GIB, check_room


def source_version(kind,info):
    """Use exactly the publication identity that the installer will freeze."""
    invalid="清单缺少有效的版本标识。请重新核对来源，原有文件和断点已保留。"
    if not isinstance(info,dict):
        raise Fault("source_invalid",invalid)
    if kind=="names_online":
        if not re.fullmatch("[a-f0-9]{32}",str(info.get("md5",""))) or type(info.get("bytes")) is not int:
            raise Fault("source_invalid",invalid)
        return signature([kind,info["md5"],info["bytes"]])
    if kind=="ecotox":
        if not info.get("name") or not info.get("validator"):
            raise Fault("source_invalid",invalid)
        return hashlib.sha256(json.dumps(info,sort_keys=True).encode()).hexdigest()
    value=info.get("listing_id" if kind=="pubchem" else "snapshot_id")
    if not isinstance(value,str) or not re.fullmatch("[a-f0-9]{64}",value):
        raise Fault("source_invalid",invalid)
    return value


def reusable_version(kind,info,root,current,store,cancel):
    """Only reserve a verification-only task if the installed generation still matches.

    No network files or new hash-cache records are created during an estimate.
    Missing cache entries deliberately fall back to the fresh-install budget.
    """
    if not current:
        return None
    rec=current["receipt"]
    if (signature([current["component"],rec])!=current["revision"] or
            rec.get("count",0)<rec.get("required",1)):
        return None
    try:
        entries=rec["files"]
        if kind=="names_online":
            import current_synonyms as synonyms
            suffix="/"+info["md5"]+"/"+synonyms.net.SYNONYM_NAME
            if not any(name.endswith(suffix) and member(root,name).stat().st_size==info["bytes"]
                       for name in entries):
                return None
        elif kind=="pubchem":
            path=rec["folder"]+"/snapshot.json"
            if path not in entries or len(rec["bands"])!=info["files"]:
                return None
        else:
            folder=(Path(rec["proof"]).parents[1] if kind=="bioassay" else
                    Path(rec["database"]).parent if kind=="ecotox" else Path(rec["folder"]))
            if folder.name!=source_version(kind,info) or folder.parent.name!=FOLDERS[kind]:
                return None
        with store.connection() as con:
            for name,sha in entries.items():
                cancel()
                path=member(root,name)
                row=con.execute("SELECT sha FROM verified WHERE path=? AND identity=?",(str(path),identity(path))).fetchone()
                if not row or row[0]!=sha:
                    return None
        if kind=="pubchem":
            snapshot=read_object(member(root,rec["folder"]+"/snapshot.json"),64*1024**2)
            if snapshot.get("listing_id")!=info["listing_id"]:
                return None
    except Fault as exc:
        if exc.code in ("cancelled","interrupted","version_conflict"):
            raise
        return None
    except (KeyError,IndexError,TypeError,ValueError,OSError):
        return None
    return current["id"]


def estimate(kind,cancel,*,root=None,current=None,store=None):
    """Read only publication metadata and already verified local identities."""
    import current_pathways as paths
    import current_synonyms as synonyms
    import public_ecotox as eco
    from components import current_pubchem_sdf as sdf, current_bioassay as bio
    inspectors={"pubchem":sdf.preview,"bioassay":bio.inspect,"pathways":paths.inspect,
                "ecotox":eco.inspect,"names_online":synonyms.inspect}
    if kind not in inspectors:
        raise Fault("invalid_request")
    info=inspectors[kind](cancel)
    version=source_version(kind,info)
    size=info.get("estimated_bytes",info.get("bytes"))
    count=info.get("files",1)
    if type(size) is not int or not 0<size<2**55 or type(count) is not int or count<1:
        raise Fault("source_invalid","清单没有提供有效的文件数量或大小。请重新核对来源。")
    # Follow the installers' free-space checks. For SDF the listing is rounded,
    # and building/retaining projections and locators needs additional space.
    scratch=info.get("index_workspace") if kind=="pubchem" else 0
    if type(scratch) is not int or (kind=="pubchem" and not 0<scratch<=8*sdf.MAX_SHARD):
        raise Fault("source_invalid","分片索引空间未能估算，请重新核对来源。")
    work={"names_online":size*7,"bioassay":size*6,"ecotox":size*10,
          "pathways":GIB,"pubchem":size+scratch}[kind]
    reuse=reusable_version(kind,info,root,current,store,cancel)
    return dict(bytes=size,files=count,budget=0 if reuse else work+15*GIB,reserve=0 if reuse else 15*GIB,
                reusable_bytes=size if reuse else 0,transfer_bytes=0 if reuse else size,source_version=version,
                reuse_generation=reuse,index_workspace=0 if reuse else scratch,
                indexes_extra=kind=="pubchem" and not reuse,rounded=kind=="pubchem")


def archive(ctx):
    sha=ctx.args.get("sha256","").lower().strip()
    urls=ctx.args.get("urls")
    if not re.fullmatch("[0-9a-f]{64}",sha) or not isinstance(urls,list) or not 1<=len(urls)<=3:
        raise Fault("invalid_request","请提供 SHA-256 和一至三个同版来源。")
    for url in urls:
        if not isinstance(url,str) or "?" in url:
            raise Fault("source_invalid","归档地址不可含临时授权参数。")
        allowed(url)
    target=ctx.private/"archives"/sha/"source.bin"
    path,got=ctx.transfer.fetch(target,urls,sha256=sha)
    return generation(ctx,"archive",{path:got},label="已校验的资料文件 · 尚未建库",
                      count=1,path=relative(ctx.root,path))


def index_receipt(ctx,d,kind):
    if kind=="ecotox":
        import public_ecotox as eco
        info=safe(d/"receipt.json",file=True)
        data=read_object(info)
        release=data["release"]
        name=release["name"]
        if (not eco.NAME.fullmatch(name) or release["url"]!=eco.INDEX+name or
                data.get("format")!=eco.FORMAT or data["generation"]!=d.name or
                hashlib.sha256(json.dumps(release,sort_keys=True).encode()).hexdigest()!=d.name):
            raise Fault("source_invalid")
        arc=safe(d/name,file=True)
        db=safe(d/"fish-results.sqlite3",file=True)
        pin=eco.KNOWN.get((name,release["estimated_bytes"],release["validator"]))
        if release.get("local_sha256"):
            pin=release["local_sha256"]
        if pin and pin!=data["archive_sha256"]:
            raise Fault("hash_mismatch")
        files={arc:verify(ctx,arc,data["archive_sha256"],release["estimated_bytes"]),
               db:verify(ctx,db,data["db_sha256"],data["db_bytes"]),info:ctx.store.hash(info,ctx.cancel)}
        n=data["counts"]["result"]
        if not n or not eco.search(db,limit=1)["items"]:
            raise Fault("bad_index")
        return generation(ctx,kind,files,count=n,database=relative(ctx.root,db),
                          label=("本地 " if release.get("local_sha256") else "")+
                          f"ECOTOX · {release['date']} · {n:,} 条鱼类结果")
    if kind=="pathways":
        info=safe(d/"generation.json",file=True)
        data=read_object(info)
        plan=data["plan"]
        if plan["snapshot_id"]!=d.name or signature(plan["inputs"])!=d.name:
            raise Fault("source_invalid")
        files={info:ctx.store.hash(info,ctx.cancel)}
        for rel,rec in data["files"].items():
            p=member(d,rel)
            files[p]=verify(ctx,p,rec["sha256"],rec["bytes"])
        if d/"reactome/component.sqlite3" not in files or d/"goa/data.sqlite3" not in files:
            raise Fault("missing")
        return generation(ctx,kind,files,label=f"Reactome v{plan['release']} · {data['pathways']:,} 条通路",
                          count=data["pathways"],source_rows=data["source_rows"],folder=relative(ctx.root,d))
    if kind=="bioassay":
        from components import current_pubchem_sdf as net
        info=safe(d/"query-v1/receipt.json",file=True)
        data=read_object(info,64*1024**2)
        snapshot=data["snapshot"]
        if (snapshot["snapshot_id"]!=d.name or net._identity(snapshot["entries"])!=d.name
                or set(data["originals"])!=set(net.BIO_NAMES)):
            raise Fault("source_invalid")
        files={info:ctx.store.hash(info,ctx.cancel)}
        for group,sub in (("originals","raw"),("indexes","query-v1")):
            for rel,rec in data[group].items():
                p=member(d/sub,rel)
                files[p]=verify(ctx,p,rec["sha256"],rec["identity"][2])
        n=data["rows"]["activities"]
        if not n or not {"assays.parquet","revoked.parquet"}.issubset(data["indexes"]):
            raise Fault("bad_index")
        return generation(ctx,kind,files,label=f"BioAssay · {n:,} 条活性记录",
                          count=n,proof=relative(ctx.root,info))
    if kind=="pubchem":
        return sdf_receipt(ctx,d)
    raise Fault("unsupported")


def shard_rows(ctx,folder,entry,known=None):
    from components import current_pubchem_sdf as sdf
    name=entry["name"]
    if (not re.fullmatch(sdf.NAME,name) or not re.fullmatch("[a-f0-9]{32}",entry["md5"])
            or folder.parent.name!="current-pubchem-sdf" or not re.fullmatch("[0-9a-f]{64}",folder.name)):
        raise Fault("source_invalid")
    receipt=folder/"receipts"/(name+".json")
    if known is not None:
        verify(ctx,receipt,known[relative(ctx.root,receipt)])
    proof=read_object(receipt)
    if proof["snapshot_id"]!=folder.name:
        raise Fault("source_changed")
    paths=sdf._paths(folder,name)
    for k,p in paths.items():
        ctx.cancel()
        digest=proof[k]["sha256"]
        if known is not None and known[relative(ctx.root,p)]!=digest:
            raise Fault("hash_mismatch")
        if (safe(p,file=True).stat().st_size!=proof[k]["bytes"] or
                ctx.store.hash(p,ctx.cancel,report=ctx.report,md5=entry["md5"] if k=="raw" else None)!=digest):
            raise Fault("hash_mismatch",p.name)
    return sdf._rows(folder,entry,proof,paths)


def reusable_shards(ctx):
    # Check both the publisher identity for this exact name and the active
    # generation's SHA-256 receipts. A different snapshot ID alone does not
    # invalidate an unchanged shard. References always point to physical data.
    previous=ctx.store.current(ctx.key,"pubchem")
    if not previous:
        return None
    data=previous["receipt"]
    prior=data.get("md5",{})
    def get(entry):
        stem=entry["name"].removesuffix(".sdf.gz")
        if prior.get(stem)!=entry["md5"]:
            return None
        try:
            folder=member(ctx.root,data.get("origins",{}).get(stem,data["folder"]))
            rows=shard_rows(ctx,folder,entry,known=data["files"])
        except (ValueError,KeyError):
            return None
        except Fault as exc:
            if exc.code not in ("missing","hash_mismatch","bad_index","source_changed","source_invalid"):
                raise
            ctx.event("previous_retained",{"component":"pubchem","code":exc.code})
            return None
        ctx.event("shard_reused",{"bytes":sum(row["bytes"] for row in rows)})
        return rows
    return get


def sdf_receipt(ctx,d,rows=None):
    from components import current_pubchem_sdf as sdf
    import current_sdf_reader as reader
    info=safe(d/"snapshot.json",file=True)
    snap=read_object(info,64*1024**2)
    entries=snap["entries"]
    if (not entries or snap["snapshot_id"]!=d.name or sdf._identity(entries)!=d.name or
            any(not re.fullmatch(sdf.NAME,e["name"]) or not re.fullmatch("[a-f0-9]{32}",e["md5"])
                for e in entries)):
        raise Fault("source_invalid")
    files={info:ctx.store.hash(info,ctx.cancel)}
    layout=safe(d/"inherited.json")
    md5={e["name"].removesuffix(".sdf.gz"):e["md5"] for e in entries}
    if rows is None:
        origins=read_object(layout,8*1024**2) if layout.is_file() else {}
        if set(origins)-set(md5):
            raise Fault("source_invalid")
        rows=[]
        for i,entry in enumerate(entries):
            ctx.report("核对本机 PubChem 分片",done=i,total=len(entries),unit="files")
            stem=entry["name"].removesuffix(".sdf.gz")
            origin=member(ctx.root,origins[stem]) if stem in origins else d
            rows.extend(shard_rows(ctx,origin,entry))
    bands={}
    found={}
    physical={}
    for row in rows:
        p=safe(row["path"],file=True)
        stem=row["name"].removesuffix(".sdf.gz")
        kind=row["kind"]
        source=p.parent.parent
        if (kind not in reader.TYPES or stem not in md5 or not reader.STEM.fullmatch(stem)
                or row["status"]!="verified" or p!=reader.member(source,stem,kind)
                or source.parent.name!="current-pubchem-sdf" or source.name!=row["snapshot_id"]
                or p.stat().st_size!=row["bytes"] or physical.setdefault(stem,source)!=source):
            raise Fault("source_invalid")
        bucket=found.setdefault(stem,set())
        if kind in bucket:
            raise Fault("source_invalid")
        bucket.add(kind)
        files[p]=row["sha256"]
        if kind=="raw":
            bands[stem]=int(row["records"])
            proof=source/"receipts"/(row["name"]+".json")
            files[proof]=ctx.store.hash(proof,ctx.cancel)
    reader.validate_coverage(snap,d.name,found)
    origins={stem:relative(ctx.root,path) for stem,path in physical.items() if path!=d}
    if origins:
        if not layout.exists():
            atomic(layout,pack(origins).encode())
        elif read_object(layout,8*1024**2)!=origins:
            raise Fault("source_changed","分片复用记录发生变化。")
        files[layout]=ctx.store.hash(layout,ctx.cancel)
    return generation(ctx,"pubchem",files,folder=relative(ctx.root,d),bands=bands,md5=md5,origins=origins,
                      count=sum(bands.values()),label=f"PubChem · {len(bands):,} 个 SDF 分片"+
                      (f" · 复用 {len(origins):,} 个" if origins else ""))


def local_eco_plan(ctx):
    import public_ecotox as eco
    src=safe(ctx.args["path"],file=True)
    match=eco.NAME.fullmatch(src.name)
    if not match:
        raise Fault("source_invalid","原归档名称应为 ecotox_ascii_MM_DD_YYYY.zip。")
    n=src.stat().st_size
    known={digest for (name,size,tag),digest in eco.KNOWN.items() if name==src.name and size==n}
    given=ctx.args.get("sha256","").strip().lower()
    if not given and len(known)==1:
        given=next(iter(known))
    if not re.fullmatch("[a-f0-9]{64}",given):
        raise Fault("invalid_request","该版本未内置摘要，请从可信记录提供同一文件的 SHA-256。")
    if known and given not in known:
        raise Fault("hash_mismatch","所填摘要与已登记的版本冲突。")
    day=datetime.datetime.strptime(match[1],"%m_%d_%Y").date().isoformat()
    return dict(name=src.name,url=eco.INDEX+src.name,date=day,estimated_bytes=n,
                validator=given,local_sha256=given)


def frozen_source(ctx,kind):
    import current_pathways as paths
    import public_ecotox as eco
    from components import current_bioassay as bio, current_pubchem_sdf as sdf
    inspectors={"pubchem":lambda:sdf.inspect(ctx.cancel,ctx.emit),"bioassay":lambda:bio.inspect(ctx.cancel),
                "pathways":lambda:paths.inspect(ctx.cancel),"ecotox":lambda:eco.inspect(ctx.cancel)}
    plan=ctx.plan((lambda:local_eco_plan(ctx)) if ctx.kind=="ecotox_local" else inspectors[kind])
    key=(hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()
         if kind=="ecotox" else plan["snapshot_id"])
    if not re.fullmatch("[0-9a-f]{64}",key):
        raise Fault("source_invalid")
    sub=FOLDERS[kind]
    previous=safe(ctx.root/sub/key)
    target=ctx.private/"versions"
    final=safe(target/sub/key)
    proof={"ecotox":"receipt.json","pathways":"generation.json",
           "bioassay":"query-v1/receipt.json","pubchem":"snapshot.json"}[kind]
    for installed in (previous,final):
        if safe(installed/proof).is_file():
            try:
                return index_receipt(ctx,installed,kind)
            except (Fault,KeyError,ValueError) as exc:
                if isinstance(exc,Fault) and exc.code not in (
                        "missing","hash_mismatch","bad_index","source_changed","source_invalid"):
                    raise
                if installed==final and not (kind=="pubchem" and isinstance(exc,Fault) and exc.code=="missing"):
                    # Never overwrite a damaged previously committed version.
                    target=safe(ctx.private/"repairs"/ctx.family)
                    final=safe(target/sub/key)
                ctx.event("previous_retained",{"component":kind})

    def pubchem_fetch(entry,folder):
        name=entry["name"]
        url=sdf._download_url(entry)
        old=safe(previous/"raw"/name)
        dest=safe(folder/name)
        if old.is_file() and not dest.exists():
            sha,md5=digests(old,ctx.cancel,ctx.report)
            if md5==entry["md5"]:
                copy_verified(ctx,old,dest,sha)
                ctx.event("reused",{"bytes":old.stat().st_size})
                return dest,sha
        return ctx.transfer.fetch(dest,[url],md5=entry["md5"],size=entry.get("bytes"),
                                  legacy_part=old.with_name(name+".part"),max_size=sdf._max_bytes(entry))

    def eco_fetch(release,folder):
        name=release["name"]
        size=release["estimated_bytes"]
        tag=release["validator"]
        if release.get("local_sha256"):
            path=safe(ctx.args["path"],file=True)
            verify(ctx,path,tag,size)
            return copy_verified(ctx,path,folder/name,tag),tag
        known=eco.KNOWN.get((name,size,tag))
        return ctx.transfer.fetch(folder/name,[release["url"]],size=size,sha256=known,validator=tag)

    def pathway_fetch(name,item,dest):
        if name not in ("goa","directory","hierarchy"):
            raise Fault("source_invalid")
        src,sha=ctx.transfer.fetch(target/"pathway-sources"/key/name,[item["url"]],
                      size=item["bytes"],validator=item.get("etag") or item["modified"])
        copy_verified(ctx,src,dest,sha)
        return sha

    target.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ctx.store.home) as tmp:
        sandbox=Path(tmp)
        if kind=="ecotox":
            eco.install(sandbox,target,ctx.cancel,ctx.emit,release=plan,fetch=eco_fetch)
        elif kind=="pathways":
            paths.install(sandbox,target,ctx.cancel,ctx.emit,plan=plan,fetch=pathway_fetch)
        elif kind=="bioassay":
            bio.install(sandbox,target,ctx.cancel,ctx.emit,plan=plan,fetch=pubchem_fetch)
        elif kind=="pubchem":
            # The legacy builder publishes a file only after its own full
            # readback. Reuse those digests, avoid reading all terabytes twice.
            rows=sdf.run(target,ctx.cancel,ctx.emit,snapshot=plan,fetch=pubchem_fetch,reuse=reusable_shards(ctx))
            return sdf_receipt(ctx,final,rows)
    return index_receipt(ctx,final,kind)


FOLDERS={"pubchem":"current-pubchem-sdf","bioassay":"current-bioassay",
         "ecotox":"current-ecotox","pathways":"current-pathways"}
