"""Read-only adoption of legacy assets and generation receipts for Desktop 2."""
import contextlib
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from diagnostics import Fault
from store_v2 import atomic, pack, read_object, safe, uid
from transport import GIB, check_room, digests, publish

BASE_SHA="728ee8a7b5ef8ced02ce2ba0ca3d0b29697b2e1019b8f41af49b1aa3870a3bbf"
BASE_SIZE=20434247680
BASE_LIST="7f21ceb12eddeb4555f440cc336a4210343363350115c52ed2effe4442eae13e"
DOC_LIST="419b5a7cd127b4ea03afcdfad9e1a84c209c5d45108ce88016302e28031e60b9"
BINDING="synonym-binding.json"
LEDGER="synonym-index-ledger.jsonl.gz"
SCIENTIFIC="Oryzias melastigma"


def signature(obj):
    return hashlib.sha256(pack(obj).encode()).hexdigest()


def member(root,relative):
    if (not isinstance(relative,str) or not relative or relative.startswith(("/","\\"))
            or ":" in relative or "\\" in relative or ".." in relative.split("/")):
        raise Fault("unsafe_path")
    result=safe(root/PurePosixPath(relative))
    if not result.is_relative_to(root):
        raise Fault("unsafe_path")
    return result


def relative(root,path):
    return safe(path).relative_to(root).as_posix()


def verify(ctx,path,sha,size=None,*,force=False):
    ctx.cancel()
    path=safe(path,file=True)
    if ((size is not None and size!=path.stat().st_size)
            or ctx.store.hash(path,ctx.cancel,force=force,report=ctx.report)!=sha):
        raise Fault("hash_mismatch",path.name)
    return sha


def generation(ctx,component,files,*,label,count,**meta):
    # Only relative, digest-bound file references survive a drive-letter change.
    pinned={relative(ctx.root,p):v for p,v in files.items()}
    if not pinned or any(not re.fullmatch("[0-9a-f]{64}",v) for v in pinned.values()):
        raise Fault("source_invalid")
    receipt=dict(label=label,count=count,files=pinned,**meta)
    rev=signature([component,receipt])
    current=ctx.store.current(ctx.key,component)
    change=dict(component=component,revision=rev,receipt=receipt,expected=current["id"] if current else None)
    return change


def recheck(ctx,component,revision,receipt,*,force=True):
    if signature([component,receipt])!=revision:
        raise Fault("source_invalid","版本登记和文件摘要不匹配。")
    files=receipt["files"]
    for i,(rel,sha) in enumerate(files.items()):
        ctx.report("核对已登记文件",done=i,total=len(files),unit="files",label=component)
        verify(ctx,member(ctx.root,rel),sha,force=force)
    return len(files)


def catalog(ctx,name,sha):
    # Store a verified data-only manifest with the user's library so that
    # personal sources can still be checked after the old software is removed.
    dest=member(ctx.private/"catalog",name)
    if dest.is_file():
        verify(ctx,dest,sha)
        return dest
    if not ctx.owner:
        return None
    original=member(ctx.owner/"software/app",name)
    if not original.is_file():
        return None
    verify(ctx,original,sha)
    return copy_verified(ctx,original,dest,sha)


def base(ctx):
    root=ctx.root
    main="data/fish.sqlite3"
    candidates=[d for d in (root/"base-data",root/"public-base-data",root/"prepared-materials",root)
                if safe(d/main).is_file()]
    if not candidates:
        raise Fault("missing","未找到 data/fish.sqlite3。基础库需要本人获准的原件。")
    rows={main:(BASE_SIZE,BASE_SHA)}
    manifest=catalog(ctx,"reader-files.json.gz",BASE_LIST)
    if manifest:
        with gzip.open(manifest,"rb") as f:
            records=json.loads(f.read(64*1024**2))
        rows={row[1]:(row[4],row[5]) for row in records if "base" in row[3]}
        if len(rows)!=400 or rows.get(main)!=(BASE_SIZE,BASE_SHA):
            raise Fault("source_invalid")
    best=None
    for d in candidates:
        try:
            verify(ctx,d/main,BASE_SHA,BASE_SIZE)
        except Fault as exc:
            if exc.code=="hash_mismatch":
                continue
            raise
        files={d/main:BASE_SHA}
        wrong=0
        for i,(rel,(n,sha)) in enumerate(rows.items()):
            if rel==main:
                continue
            ctx.report("对照基础库清单",done=i,total=len(rows),unit="files")
            p=member(d,rel)
            if (not p.is_file() and d.name=="public-base-data" and
                    rel=="data/molecular/identities/DSSTox-aliases.parquet"):
                p=member(root/"prepared-materials",rel)
            if p.is_file():
                try:
                    files[p]=verify(ctx,p,sha,n)
                except Fault as exc:
                    if exc.code!="hash_mismatch":
                        raise
                    wrong+=1
        if not best or len(files)>len(best[1]):
            best=d,files,wrong
        if len(files)==len(rows):
            break
    if not best:
        raise Fault("hash_mismatch","基础数据库版本不符，未更改原件。")
    d,files,wrong=best
    # A verified central database enables species lookup independently of the
    # 399 supporting files. Never call this a full-library acceptance.
    with contextlib.closing(sqlite3.connect((d/main).as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        record=db.execute("SELECT taxon_id,scientific_name FROM taxa WHERE scientific_name=? LIMIT 1",
                          (SCIENTIFIC,)).fetchone()
    if not record:
        raise Fault("bad_index","基础物种表未找到目标物种。")
    note=("基础库 400 项已核对" if len(files)==400 else
          f"可查物种，基础库已核对 {len(files)}/400 项"+("，缺少配套清单" if len(rows)==1 else ""))
    if wrong:
        note+=f"，{wrong} 项摘要不符"
    return generation(ctx,"base",files,label=note,count=len(files),required=400,
                      database=relative(root,d/main),example=False)


def documents(ctx,*,registered_only=False):
    manifest=catalog(ctx,"sources/material_catalog.json",DOC_LIST)
    if not manifest:
        raise Fault("missing","请先从 .21 换机 ZIP 导入清单，或选择本人已解压的 .21 软件目录。")
    rows=[r for r in read_object(manifest,32*1024**2)["objects"]
          if r["kind"] in ("pdf","html","xml") and not r.get("blocked_reason")
          and not r.get("optional") and r.get("required",True)]
    if len(rows)!=66:
        raise Fault("source_invalid")
    docs=[]
    files={}
    for i,row in enumerate(rows):
        ctx.report("核对个人资料",done=i,total=len(rows),unit="files")
        name=row["id"]
        sha=row["sha256"]
        dest=member(ctx.private/"documents",name)
        if not dest.exists():
            if registered_only:
                continue
            options=[member(ctx.root/"prepared-materials",p) for p in row["paths"]]
            options.append(member(ctx.root/"materials",name))
            if ctx.owner:
                options.append(member(ctx.owner/"software/app/recipient-materials",name))
            src=next((p for p in options if p.is_file()),None)
            if not src:
                continue
            verify(ctx,src,sha,row["bytes"])
            if src.is_relative_to(ctx.root):
                dest=src
            else:
                copy_verified(ctx,src,dest,sha)
        files[dest]=verify(ctx,dest,sha,row["bytes"])
        docs.append(dict(id=name,kind=row["kind"],name=row["filename"],path=relative(ctx.root,dest)))
    if not files:
        raise Fault("missing","未找到与清单匹配的个人资料。")
    return generation(ctx,"documents",files,label=f"已核对 {len(files)}/66 份个人资料",
                      count=len(files),required=66,items=docs)


def copy_verified(ctx,src,dest,sha):
    dest=safe(dest)
    if dest.exists():
        verify(ctx,dest,sha)
        return dest
    dest.parent.mkdir(parents=True,exist_ok=True)
    check_room(dest.parent,src.stat().st_size,64*1024**2)
    temporary=safe(dest.with_name(".copy-"+uid()))
    try:
        digest=hashlib.sha256()
        with safe(src,file=True).open("rb") as source,temporary.open("xb") as out:
            while block:=source.read(4*1024**2):
                ctx.cancel()
                out.write(block)
                digest.update(block)
                ctx.report("保留原件并建立副本",done=out.tell(),total=src.stat().st_size,unit="bytes")
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest()!=sha:
            raise Fault("source_changed")
        publish(temporary,dest)
        return dest
    finally:
        temporary.unlink(missing_ok=True)


def names_receipt(ctx,bp,*,source=None,source_sha=None,example=False):
    import current_synonyms as syn
    bp=safe(bp,file=True)
    doc=read_object(bp,8*1024**2)
    expected=doc.get("source_original_sha256","")
    if (doc.get("schema")!="rebuilt-source-synonym-index-binding-v1" or doc.get("index_root")!="index"
            or doc.get("file_ledger")!=LEDGER or not re.fullmatch("[0-9a-f]{64}",expected)
            or not 1<=doc["files"]<=131072 or not doc["source_rows"]>0
            or (source_sha is not None and source_sha!=expected)):
        raise Fault("bad_index","同义词原件与登记不一致。")
    ledger=safe(bp.parent/LEDGER,file=True)
    files={bp:ctx.store.hash(bp,ctx.cancel),ledger:verify(ctx,ledger,doc["file_ledger_sha256"])}
    total=0
    with gzip.open(ledger,"rb") as stream:
        while line:=stream.readline(4097):
            if len(line)>4096 or len(files)-2>=doc["files"]:
                raise Fault("bad_index")
            row=json.loads(line)
            rel=row["relative_path"]
            if not re.fullmatch(r"bucket=[0-9a-f]{2}/data_[0-9]+\.parquet",rel):
                raise Fault("bad_index")
            p=member(bp.parent/"index",rel)
            if p in files:
                raise Fault("bad_index","重复的分桶。")
            files[p]=verify(ctx,p,row["sha256"],row["bytes"])
            total+=row["bytes"]
    if total!=doc["bytes"] or len(files)-2!=doc["files"]:
        raise Fault("bad_index","索引分桶不完整。")
    if source is not None:
        files[source]=verify(ctx,source,expected)
    ctx.report("回读同义词索引")
    term=syn.first_term(bp)
    answer=syn.invoke(bp,"query",dict(term=term,normalization="index_duckdb_lower",limit=1),
                      interpreter=sys.executable)
    if not answer["matches"]:
        raise Fault("bad_index")
    origin="示例" if example else ("PubChem" if doc.get("public_source")==syn.net.SYNONYM_URL else "本地")
    return generation(ctx,"names",files,label=f"{origin}同义词 · {doc['source_rows']:,} 行",
                      count=doc["source_rows"],binding=relative(ctx.root,bp),example=example)


def build_names(ctx,source,sha,*,official=False,example=False):
    import current_synonyms as syn
    ctx.report("准备同义词索引")
    folder=safe(ctx.private/"indexes"/("public" if official else "local")/sha)
    folder.mkdir(parents=True,exist_ok=True)
    for d in sorted(folder.iterdir(),key=lambda p:p.name,reverse=True):
        if not re.fullmatch("[0-9a-f]{32}",d.name):
            continue
        try:
            return names_receipt(ctx,d/BINDING,source=source,source_sha=sha,example=example)
        except Fault as err:
            if err.code not in ("bad_index","hash_mismatch","missing","source_invalid"):
                raise
            ctx.event("old_index_retained",dict(code=err.code))
    check_room(folder,source.stat().st_size*6,15*GIB if official else 128*1024**2)
    ctx.report("重建同义词索引 · 分批写入并逐桶核验")
    with tempfile.TemporaryDirectory(prefix=".work-",dir=folder) as td:
        stage=Path(td)/"query"
        cmd=[sys.executable,"-I","-B","-X","utf8",str(syn.APP/"current_synonyms.py"),
             str(source),sha,str(stage)]
        if not official:
            cmd.append("--local")
        log=Path(td)/"output.txt"
        with log.open("xb") as out:
            worker=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=out,stderr=out,
                                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            try:
                while worker.poll() is None:
                    ctx.cancel()
                    try:
                        worker.wait(.3)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if worker.poll() is None:
                    worker.terminate()
                    worker.wait()
        if worker.returncode:
            with log.open("rb") as f:
                f.seek(max(0,log.stat().st_size-800))
                reason=f.read().decode("utf8","replace").strip()
            if "No space left" in reason or "disk full" in reason.lower() or "磁盘空间" in reason:
                raise Fault("space")
            raise Fault("bad_index",reason[-340:])
        ctx.cancel()
        final=folder/uid()
        stage.rename(final)
    return names_receipt(ctx,final/BINDING,source=source,source_sha=sha,example=example)


def names(ctx,online):
    import current_synonyms as syn
    filename=syn.net.SYNONYM_NAME
    if online:
        plan=ctx.plan(lambda:syn.inspect(ctx.cancel))
        version=plan["md5"]
        legacy=safe(ctx.root/"current-pubchem-synonyms"/version/filename)
        if legacy.is_file():
            sha,md5=digests(legacy,ctx.cancel,ctx.report)
            if md5!=version or legacy.stat().st_size!=plan["bytes"]:
                raise Fault("hash_mismatch","旧库同义词原件未通过核对，未覆盖。")
            src=legacy
        else:
            src,sha=ctx.transfer.fetch(ctx.private/"sources"/version/filename,[syn.net.SYNONYM_URL],
                            md5=version,size=plan["bytes"],legacy_part=legacy.with_name(filename+".part"))
    else:
        ctx.report("检查同义词原件格式")
        src=safe(ctx.args["path"],file=True)
        if src.suffix.lower()!=".gz":
            raise Fault("source_invalid","选择两列制表符分隔的 .gz 同义词文件。")
        try:
            with gzip.open(src,"rb") as stream:
                first=stream.readline(65537)
        except (EOFError,gzip.BadGzipFile) as ex:
            raise Fault("hash_mismatch","同义词压缩文件损坏或格式不匹配。") from ex
        if len(first)>65536 or not re.fullmatch(rb"[1-9][0-9]*\t[^\t\r\n]+",first.rstrip(b"\r\n")):
            raise Fault("source_invalid","首行应为正整数 CID、制表符和名称，无表头。")
        sha=ctx.store.hash(src,ctx.cancel,report=ctx.report)
        if not src.is_relative_to(ctx.root):
            src=copy_verified(ctx,src,safe(ctx.private/"sources"/sha/filename),sha)
    return build_names(ctx,src,sha,official=online)


def example_graph(ctx,folder):
    """Make the same data-only adjacency format used by the original reader."""
    import struct
    # Every edge is derived from the synthetic rows below.
    nodes=[(0,f"D0{i+1}","示例物质 "+chr(65+i)) for i in range(6)]+[
           (1,"1","Oryzias melastigma"),(1,"2","Oryzias latipes"),
           (2,"1","演示指标 1"),(2,"2","演示指标 2"),(2,"3","演示指标 3")]
    adj=[[] for _ in nodes]
    rows=[]
    for i in range(38):
        cells=((i//2)%6,6+i%2,8+i%3,0xffffffff)
        rows.append(cells)
        for n in cells[:-1]:
            adj[n].append(i)
    buffers=dict(entityKind=bytes(k for k,_,_ in nodes),domain=bytes(i%4 for i in range(38)))
    offsets=[0]
    for links in adj:
        offsets.append(offsets[-1]+len(links))
    for label,values in dict(adjOffsets=offsets,adjRecords=sum(adj,[]),
                            **dict(zip(("chemical","species","endpoint","target"),zip(*rows)))).items():
        buffers[label]=struct.pack("<"+"I"*len(values),*values)
    paths={}
    folder=safe(folder/"network-data")
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/"graph.sqlite3"
    with tempfile.TemporaryDirectory(dir=folder) as td:
        tmp=Path(td)/"index.sqlite3"
        with contextlib.closing(sqlite3.connect(tmp)) as con:
            con.executescript("""
                CREATE TABLE entities(node_id INTEGER PRIMARY KEY,kind INTEGER,entity_key TEXT,label TEXT,degree INTEGER);
                CREATE TABLE records(idx INTEGER PRIMARY KEY,record_id TEXT UNIQUE);
            """)
            con.executemany("INSERT INTO entities VALUES(?,?,?,?,?)",[(i,*node,len(adj[i])) for i,node in enumerate(nodes)])
            con.executemany("INSERT INTO records VALUES(?,?)",[(i,f"EX-{i+1:03}") for i in range(38)])
            con.commit()
        if not path.exists():
            publish(tmp,path)
        paths[path]=verify(ctx,path,ctx.store.hash(tmp if tmp.exists() else path,ctx.cancel))
    for name,raw in buffers.items():
        data=folder/(name+(".u8" if name in ("entityKind","domain") else ".u32"))
        if not data.exists():
            atomic(data,raw)
        paths[data]=verify(ctx,data,hashlib.sha256(raw).hexdigest())
    return paths


def example(ctx):
    if ctx.library["mode"]!="example":
        raise Fault("no_library")
    folder=safe(ctx.private/"example-2")
    folder.mkdir(parents=True,exist_ok=True)
    db=folder/"species.sqlite3"
    src=folder/"names.gz"
    if not db.exists():
        with tempfile.TemporaryDirectory(dir=folder) as td:
            path=Path(td)/"demo.sqlite3"
            with contextlib.closing(sqlite3.connect(path)) as con:
                con.execute("CREATE TABLE taxa(taxon_id INTEGER PRIMARY KEY,ncbi_taxid INTEGER,"
                            "scientific_name TEXT,common_name TEXT)")
                con.executemany("INSERT INTO taxa VALUES(?,?,?,?)",
                                [(1,None,SCIENTIFIC,"海水青鳉 · 示例"),(2,None,"Oryzias latipes","青鳉 · 示例")])
                # Synthetic links for the graph, paging and lossless full export.
                # These are deliberately fictitious records, never study results.
                con.executescript("""
                    CREATE TABLE observations(record_id TEXT PRIMARY KEY,domain TEXT,taxon_id INTEGER,
                        chemical_id TEXT,property_name TEXT,source_id TEXT,support_type TEXT,value REAL,unit TEXT);
                    CREATE TABLE chemicals(chemical_id TEXT PRIMARY KEY,name TEXT,category_id TEXT);
                    CREATE TABLE sources(source_id TEXT PRIMARY KEY,title TEXT,publication_year INTEGER);
                    CREATE TABLE pathways(pathway_id TEXT PRIMARY KEY,name TEXT);
                    CREATE TABLE pathway_members(pathway_id TEXT,gene_id TEXT,protein_id TEXT);
                    CREATE TABLE genes(gene_id TEXT PRIMARY KEY,symbol TEXT,taxon_id INTEGER);
                    CREATE TABLE proteins(protein_id TEXT PRIMARY KEY,name TEXT,gene_id TEXT);
                    CREATE TABLE mechanism_evidence(mechanism_id TEXT PRIMARY KEY,subject TEXT,predicate TEXT,object TEXT);
                    INSERT INTO chemicals VALUES ('D01','示例物质 A','Family A'),('D02','示例物质 B','Family B'),
                        ('D03','示例物质 C','Family A'),('D04','示例物质 D','Family C'),
                        ('D05','示例物质 E','Family B'),('D06','示例物质 F','Family A'),('D07','示例物质 G','Family C');
                    INSERT INTO sources VALUES ('S01','示例记录集 A',2025),('S02','示例记录集 B',2026);
                    INSERT INTO pathways VALUES ('P01','演示通路');
                    INSERT INTO pathway_members VALUES ('P01','G01','PR01');
                    INSERT INTO genes VALUES ('G01','DEMO1',1);
                    INSERT INTO proteins VALUES ('PR01','演示蛋白','G01');
                    INSERT INTO mechanism_evidence VALUES ('M01','演示节点一','示例关系','演示节点二');
                """)
                con.execute("ALTER TABLE chemicals ADD COLUMN smiles TEXT")
                con.executemany("UPDATE chemicals SET smiles=? WHERE chemical_id=?",[
                    (s,f"D0{i+1}") for i,s in enumerate(("CCO","CC(=O)O","CC(C)O","CCOC","CC(O)CO","C1CCCCC1"))])
                con.executemany("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",[
                    (f"EX-{i+1:03}",("toxicity","properties","environment","bioactivity")[i%4],1+i%2,
                     "D0"+str(1+(i//2)%6),"演示指标 "+str(i%3+1),"S0"+str(1+(i//3)%2),
                     "pending_verification",i+.25,"示例单位") for i in range(38)])
                con.commit()
            publish(path,db)
    if not src.exists():
        atomic(src,gzip.compress(b"4539\tNorfloxacin\n4539\tNORFLOXACIN\n1\t=demo\n",mtime=0))
    files={db:ctx.store.hash(db,ctx.cancel),**example_graph(ctx,folder)}
    first=generation(ctx,"base",files,count=2,
                     database=relative(ctx.root,db),label="示例物种 · 2 行",example=True)
    second=build_names(ctx,src,ctx.store.hash(src,ctx.cancel),example=True)
    return [first,second]
