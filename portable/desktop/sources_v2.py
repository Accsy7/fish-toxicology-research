"""Desktop source adapters. Publishers' metadata stays separate from the transfer queue."""
import datetime
import hashlib
import json
from pathlib import Path
import re
import tempfile

from assets_v2 import copy_verified, generation, member, relative, signature, verify
from diagnostics import Fault
from store_v2 import read_object, safe
from transport import allowed, digests, GIB, check_room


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


def sdf_receipt(ctx,d,rows=None):
    from components import current_pubchem_sdf as sdf
    import current_sdf_reader as reader
    info=safe(d/"snapshot.json",file=True)
    snap=read_object(info,64*1024**2)
    entries=snap["entries"]
    if snap["snapshot_id"]!=d.name or sdf._identity(entries)!=d.name:
        raise Fault("source_invalid")
    files={info:ctx.store.hash(info,ctx.cancel)}
    if rows is None:
        rows=[]
        for i,entry in enumerate(entries):
            ctx.report("核对本机 PubChem 分片",done=i,total=len(entries),unit="files")
            if not re.fullmatch(sdf.NAME,entry["name"]):
                raise Fault("source_invalid")
            proof=read_object(d/"receipts"/(entry["name"]+".json"))
            if proof["snapshot_id"]!=d.name:
                raise Fault("source_changed")
            paths=sdf._paths(d,entry["name"])
            for k in sdf.TYPES:
                verify(ctx,paths[k],proof[k]["sha256"],proof[k]["bytes"])
            rows.extend(sdf._rows(d,entry,proof,paths))
    # Require all projections and raw locators, disjoint CID ranges and the
    # exact original snapshot. The temporary legacy pointer is never active.
    with tempfile.TemporaryDirectory(dir=ctx.store.home) as temp:
        count=reader.activate(Path(temp),d.parent.parent,rows)
    bands={}
    for row in rows:
        files[Path(row["path"])]=row["sha256"]
        if row["kind"]=="raw":
            stem=row["name"].removesuffix(".sdf.gz")
            bands[stem]=int(row["records"])
    return generation(ctx,"pubchem",files,folder=relative(ctx.root,d),bands=bands,
                      count=sum(bands.values()),label=f"PubChem · {count:,} 个 SDF 分片")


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
            rows=sdf.run(target,ctx.cancel,ctx.emit,snapshot=plan,fetch=pubchem_fetch)
            return sdf_receipt(ctx,final,rows)
    return index_receipt(ctx,final,kind)


FOLDERS={"pubchem":"current-pubchem-sdf","bioassay":"current-bioassay",
         "ecotox":"current-ecotox","pathways":"current-pathways"}
