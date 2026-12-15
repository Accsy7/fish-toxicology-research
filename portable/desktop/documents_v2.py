"""Versioned local document originals and searchable passages. Never evaluate source content."""
from contextlib import closing
import csv
import hashlib
from html.parser import HTMLParser
from io import BytesIO, StringIO
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import tempfile
import zipfile

from assets_v2 import generation, member, relative, verify
from catalogue_v2 import request_int, request_text
from diagnostics import Fault
from queries_v2 import Pin, rdonly
from store_v2 import pack, safe
from transport import MIB, check_room, publish

LIMIT=32*MIB
TEXT_LIMIT=48*MIB
EXPANSION=192*MIB
STORE_LIMIT=8*1024*MIB
FORMATS={"txt","md","csv","tsv","xlsx","pdf"}
LEGACY={"html","xml"}
BACKUP="FishToxicology.documents.v2"
LEGACY_BACKUP="private-personal-workspace-archive-v1"
DDL="""
CREATE TABLE IF NOT EXISTS documents(
    document_id TEXT PRIMARY KEY, title TEXT NOT NULL, format TEXT NOT NULL, bytes INTEGER NOT NULL,
    passages INTEGER NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS passages(
    passage_id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(document_id),
    ordinal INTEGER NOT NULL, location TEXT NOT NULL, text TEXT NOT NULL, text_sha256 TEXT NOT NULL,
    UNIQUE(document_id,ordinal));
CREATE INDEX IF NOT EXISTS doc_parts ON passages(document_id,ordinal);
"""


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    if raw[:2] in (b"\xff\xfe",b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig","gb18030"):
        try:
            value=raw.decode(encoding)
            if "\0" in value:
                break
            return value
        except UnicodeError:
            pass
    raise Fault("document","无法确认文档编码，请先另存为 UTF-8 文本。")


class Plain(HTMLParser):
    """Ignore active content. Only extracted text ever reaches the viewer."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip=0
        self.blocks=[]

    def handle_starttag(self,tag,attrs):
        if tag in ("style","script","noscript","svg"):
            self.skip+=1

    def handle_endtag(self,tag):
        if tag in ("style","script","noscript","svg"):
            self.skip=max(0,self.skip-1)

    def handle_data(self,data):
        if not self.skip and data.strip():
            self.blocks.append(data.strip())


def worksheet(raw,cancel):
    import openpyxl
    with zipfile.ZipFile(BytesIO(raw)) as z:
        entries=z.infolist()
        if (len(entries)>8192 or sum(i.file_size for i in entries)>EXPANSION
                or len({i.filename for i in entries})!=len(entries)):
            raise Fault("document","工作簿解压内容超限或存在重复成员。")
        for item in entries:
            cancel()
            if item.flag_bits&1 or item.filename.lower().endswith(("vbaproject.bin",".xlsb")):
                raise Fault("document","不读取受密码保护或含宏的工作簿。")
            if item.filename.lower().endswith((".xml",".rels")):
                with z.open(item) as f:
                    tail=b""
                    while chunk:=f.read(131072):
                        part=(tail+chunk).upper().replace(b"\0",b"")
                        if b"<!DOCTYPE" in part or b"<!ENTITY" in part:
                            raise Fault("document","工作簿含不受支持的 XML 声明。")
                        tail=part[-24:]
    def book(cached):
        return openpyxl.load_workbook(BytesIO(raw),read_only=True,data_only=cached,keep_links=False)
    with closing(book(False)) as original,closing(book(True)) as values:
        seen=0
        for sheet,other in zip(original.worksheets,values.worksheets,strict=True):
            if (sheet.max_column or 1)>4096 or (sheet.max_row or 1)>1048576:
                raise Fault("document","工作表声明的范围过大。")
            # Use actual cells when exporters omitted dimension information.
            sheet.reset_dimensions()
            other.reset_dimensions()
            for row,cached in zip(sheet.iter_rows(),other.iter_rows(),strict=True):
                seen+=max(1,len(row))
                if seen>3000000:
                    raise Fault("document","工作簿单元格总数超限。")
                cancel()
                parts=[]
                line=None
                for cell,other_cell in zip(row,cached,strict=True):
                    if cell.value is None:
                        continue
                    line=cell.row
                    value=cell.value
                    if cell.data_type=="f":
                        raw_formula=getattr(value,"text",value)
                        value=str(raw_formula)+"　[缓存值 "+("未保存" if other_cell.value is None else str(other_cell.value))+"]"
                    parts.append(cell.coordinate+" "+str(value))
                if parts:
                    yield f"{sheet.title} · 第 {line} 行","\t".join(parts)


def extract(raw,fmt,cancel):
    if fmt=="pdf":
        from pypdf import PdfReader
        if not raw.startswith(b"%PDF-"):
            raise Fault("document","文件头与 PDF 不符。")
        with closing(PdfReader(BytesIO(raw))) as pdf:
            if pdf.is_encrypted:
                raise Fault("document","暂不解析加密 PDF。")
            if len(pdf.pages)>4096:
                raise Fault("document","PDF 页数超限。")
            for i,p in enumerate(pdf.pages,1):
                cancel()
                yield f"第 {i} 页",p.extract_text() or ""
    elif fmt=="xlsx":
        yield from worksheet(raw,cancel)
    elif fmt in ("csv","tsv"):
        reader=csv.reader(StringIO(decode(raw),newline=""),delimiter="," if fmt=="csv" else "\t",strict=True)
        header=next(reader,[])
        if header:
            yield f"表头 · 第 1–{reader.line_num} 行",pack(header)
        for i,row in enumerate(reader,1):
            cancel()
            if len(row)>16384:
                raise Fault("document","表格列数超限。")
            if row:
                yield f"记录 {i} · 截至第 {reader.line_num} 行",pack(row)
    elif fmt in LEGACY:
        parser=Plain()
        parser.feed(decode(raw))
        parser.close()
        for i,part in enumerate(parser.blocks,1):
            yield f"文本块 {i}",part
    elif fmt in ("md","txt"):
        for i,line in enumerate(StringIO(decode(raw),newline=None),1):
            yield f"第 {i} 行",line.rstrip("\n")
    else:
        raise Fault("document","不支持此文档类型。")


def segments(raw,fmt,cancel):
    size=0
    count=0
    try:
        for location,text in extract(raw,fmt,cancel):
            if not text.strip():
                continue
            size+=len(text.encode())
            if size>TEXT_LIMIT:
                raise Fault("document","单个文档提取的文字超过 48 MiB。")
            for start in range(0,len(text),2400):
                count+=1
                if count>200000:
                    raise Fault("document","单个文档提取的片段数超限。")
                if count%128==1:
                    cancel()
                part=text[start:start+2400]
                pos=location+(f" · 片段 {start//2400+1}" if len(text)>2400 else "")
                yield count,pos,part,digest(part.encode())
    except (Fault,MemoryError,PermissionError):
        raise
    except Exception as exc:
        raise Fault("document","无法读取文档原文。请检查格式、编码或是否加密。") from exc


def source(path,allow=FORMATS):
    path=safe(path,file=True)
    fmt=path.suffix.lower().lstrip(".")
    if fmt not in allow:
        raise Fault("document","请选择 PDF、TXT、MD、CSV、TSV 或 XLSX 文档。")
    if not 0<path.stat().st_size<=LIMIT:
        raise Fault("document","仅接收非空且不超过 32 MiB 的单个文档。")
    with path.open("rb") as f:
        raw=f.read(LIMIT+1)
    if not 0<len(raw)<=LIMIT:
        raise Fault("document","读取时文件大小发生变化。")
    return path.name,fmt,raw


def unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:
            raise Fault("document","备份清单中含有重名字段。")
        out[key]=value
    return out


def archive_sources(path,cancel):
    """Check the entire ZIP before reading originals, ignore foreign code and indexes."""
    if safe(path,file=True).stat().st_size>STORE_LIMIT:
        raise Fault("document","文档归档超过 8 GiB。")
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        names={i.filename for i in entries}
        invalid=Fault("document","备份目录或原件清单不完整，请检查备份版本和文件。")
        if (len(entries)>20001 or len(names)!=len(entries) or "workspace-manifest.json" not in names or
                sum(i.file_size for i in entries)>STORE_LIMIT or z.getinfo("workspace-manifest.json").file_size>12*MIB):
            raise invalid
        for item in entries:
            rel=PurePosixPath(item.filename)
            if (rel.is_absolute() or ".." in rel.parts or str(rel)!=item.filename or ":" in item.filename
                    or "\\" in item.filename or item.flag_bits&1 or stat.S_ISLNK(item.external_attr>>16)):
                raise invalid
        meta=json.loads(z.read("workspace-manifest.json"),object_pairs_hook=unique)
        if meta["schema"] not in (BACKUP,LEGACY_BACKUP):
            raise invalid
        declared={r["path"]:r for r in meta["files"]}
        if (len(declared)!=len(meta["files"]) or names!=set(declared)|{"workspace-manifest.json"}
                or "workspace-manifest.json" in declared or not 1<=len(meta["documents"])<=4096):
            raise invalid
        for name,item in declared.items():
            cancel()
            if z.getinfo(name).file_size!=item["bytes"]:
                raise invalid
            sha=hashlib.sha256()
            with z.open(name) as inp:
                while block:=inp.read(MIB):
                    cancel()
                    sha.update(block)
            if sha.hexdigest()!=item["sha256"]:
                raise Fault("hash_mismatch","备份成员的摘要不一致。")
        for key,row in meta["documents"].items():
            cancel()
            doc=row["metadata"]
            name=row["store"]+"/"+doc["original"]
            label=doc["label"]
            fmt=PurePosixPath(label).suffix.lower().lstrip(".")
            if (name not in declared or doc["source_sha256"]!=key.split(":")[-1]
                    or declared[name]["sha256"]!=doc["source_sha256"] or not 0<doc["source_bytes"]<=LIMIT
                    or declared[name]["bytes"]!=doc["source_bytes"] or fmt not in FORMATS|LEGACY
                    or not re.fullmatch(r'[^/\\:\x00-\x1f]{1,255}',label)):
                raise invalid
            raw=z.read(name)
            if digest(raw)!=doc["source_sha256"]:
                raise Fault("hash_mismatch","备份原件摘要不一致。")
            yield label,fmt,raw


def incoming(ctx):
    if ctx.kind=="personal_import":
        paths=ctx.args["paths"]
        if not isinstance(paths,list) or not 1<=len(paths)<=64:
            raise Fault("invalid_request","每次选择 1 至 64 个文档。")
        for path in paths:
            ctx.cancel()
            yield source(path)
    elif ctx.kind=="personal_restore":
        try:
            yield from archive_sources(safe(ctx.args["path"],file=True),ctx.cancel)
        except (KeyError,TypeError,AttributeError,ValueError,zipfile.BadZipFile,NotImplementedError,RuntimeError) as exc:
            raise Fault("document","备份清单无效或文件已损坏。") from exc
    elif ctx.kind=="personal_index":
        pin=Pin(ctx.service,ctx.key,"documents",ctx.args["generation"])
        for item in pin.data["items"]:
            path=pin.file(member(ctx.root,item["path"]))
            title=Path(item["name"]).name
            fmt=item["kind"]
            if fmt not in {"pdf","html","xml"} or path.stat().st_size>LIMIT:
                raise Fault("document","原件超出了单文档解析范围。")
            if not title.lower().endswith("."+fmt):
                title+="."+fmt
            yield title,fmt,path.read_bytes()
        pin.ensure()
    else:
        raise Fault("invalid_request")


def build(ctx):
    root=safe(ctx.private/"personal")
    root.mkdir(parents=True,exist_ok=True)
    current=ctx.store.current(ctx.key,"personal")
    files={}
    items={}
    previous=None
    old=None
    if current:
        old=Pin(ctx.service,ctx.key,"personal",current["id"])
        previous=old.get("database")
        for item in old.data["items"]:
            p=old.file(member(ctx.root,item["path"]))
            items[item["id"]]=item
            files[p]=item["id"]
    budget=sum(item["bytes"] for item in items.values())
    check_room(root,(previous.stat().st_size if previous else 0)+64*MIB,floor=128*MIB)
    added=duplicates=blank=0
    originals={}
    with tempfile.TemporaryDirectory(dir=root,prefix="preparing-") as td:
        target=Path(td)/"library.sqlite3"
        with closing(sqlite3.connect(target)) as out:
            if previous:
                with closing(rdonly(previous)) as src:
                    src.backup(out)
            out.execute("PRAGMA trusted_schema=OFF")
            out.execute("PRAGMA foreign_keys=ON")
            out.executescript(DDL)
            for title,fmt,raw in incoming(ctx):
                ctx.cancel()
                sha=digest(raw)
                if sha in items:
                    duplicates+=1
                    continue
                if len(items)>=4096 or budget+len(raw)>STORE_LIMIT:
                    raise Fault("document","个人文档已超过 4096 份或 8 GiB 原件容量。")
                budget+=len(raw)
                ctx.report("提取原文和出处",label=title,done=added,unit="files")
                check_room(root,len(raw)+TEXT_LIMIT,floor=128*MIB)
                dest=member(root,"objects/"+sha[:2]+"/"+sha)
                if dest.exists():
                    verify(ctx,dest,sha,len(raw))
                else:
                    tmp=Path(td)/sha
                    tmp.write_bytes(raw)
                    originals[tmp]=dest
                files[dest]=sha
                out.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)",(sha,title,fmt,len(raw),0,sha))
                count=0
                for count,loc,part,fragment in segments(raw,fmt,ctx.cancel):
                    out.execute("INSERT INTO passages(document_id,ordinal,location,text,text_sha256) VALUES(?,?,?,?,?)",
                                (sha,count,loc,part,fragment))
                if not count:
                    blank+=1
                out.execute("UPDATE documents SET passages=? WHERE document_id=?",(count,sha))
                items[sha]=dict(id=sha,name=title,kind=fmt,bytes=len(raw),passages=count,path=relative(ctx.root,dest))
                added+=1
            if not added:
                if not items:
                    raise Fault("document","未找到可以导入的文档。")
                return dict(message=f"{duplicates} 份原件已在文档库，不重复导入。",added=0,duplicates=duplicates),[]
            # A model index belongs to the exact text set on which it was built.
            out.execute("DROP TABLE IF EXISTS _personal_vectors")
            out.execute("DROP TABLE IF EXISTS _personal_model")
            out.commit()
            if (out.execute("PRAGMA quick_check").fetchone()[0]!="ok"
                or out.execute("SELECT count(*) FROM documents").fetchone()[0]!=len(items)
                or out.execute("SELECT count(*) FROM passages").fetchone()[0]!=sum(r["passages"] for r in items.values())):
                raise Fault("bad_index","个人资料索引回读不符。")
        if old:
            old.ensure()
        ctx.cancel()
        for tmp,dest in originals.items():
            ctx.cancel()
            dest.parent.mkdir(parents=True,exist_ok=True)
            publish(tmp,dest)
            verify(ctx,dest,files[dest])
        change=publish_db(ctx,root,files,target,list(items.values()))
        message=f"已加入 {added} 份文档，跳过 {duplicates} 份重复原件。"
        if blank:
            message+=f"其中 {blank} 份未提取到文字，仅保留原件。扫描页需要先做 OCR。"
        return dict(message=message,added=added,duplicates=duplicates,blank=blank),[change]


def publish_db(ctx,root,files,tmp,items,**extra):
    sha=ctx.store.hash(tmp,ctx.cancel,force=True)
    dest=member(root,"indexes/"+sha+".sqlite3")
    dest.parent.mkdir(parents=True,exist_ok=True)
    if not dest.exists():
        publish(tmp,dest)
    files[dest]=verify(ctx,dest,sha)
    count=sum(r["passages"] for r in items)
    label=f"个人文档 · {len(items)} 份原件，{count:,} 个片段"
    return generation(ctx,"personal",files,label=label,count=len(items),database=relative(ctx.root,dest),
                      items=items,**extra)


def backup(ctx,snap,path):
    pin=snap.pins.get("personal")
    if not pin:
        raise Fault("missing","尚无已导入的个人文档。")
    doc=dict(schema=BACKUP,documents={},files=[])
    items=pin.data["items"]
    for i,item in enumerate(items):
        folder="documents/"+item["id"]
        name="original."+item["kind"]
        doc["documents"][item["id"]]=dict(store=folder,metadata=dict(
            original=name,label=item["name"],source_sha256=item["id"],source_bytes=item["bytes"]))
        doc["files"].append(dict(path=folder+"/"+name,sha256=item["id"],bytes=item["bytes"]))
    check_room(path.parent,sum(i["bytes"] for i in items),floor=128*MIB)
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_STORED,allowZip64=True) as z:
        z.writestr("workspace-manifest.json",pack(doc).encode())
        for i,(row,item) in enumerate(zip(doc["files"],items)):
            ctx.report("保存个人文档备份",done=i,total=len(items),unit="files")
            data=snap.path("personal",item["path"]).read_bytes()
            if digest(data)!=item["id"]:
                raise Fault("hash_mismatch")
            z.writestr(row["path"],data)
    ctx.report("逐份核对备份原件")
    if sum(1 for _ in archive_sources(path,ctx.cancel))!=len(items):
        raise Fault("export")


def read(service,key,args,*,original=False):
    gen=request_text(args.get("generation"),80)
    if not gen:
        raise Fault("version_conflict")
    legacy=args.get("legacy") is True
    pin=Pin(service,key,"documents" if legacy else "personal",gen)
    item=next((v for v in pin.data["items"] if v["id"]==args.get("id")),None)
    if not item:
        raise Fault("missing","当前版本中没有此文档。")
    if original:
        path=pin.file(member(pin.root,item["path"]))
        if path.stat().st_size>128*MIB:
            raise Fault("invalid_request","大文件请从资料库打开。")
        raw=path.read_bytes()
        pin.ensure()
        if digest(raw)!=pin.data["files"][item["path"]]:
            raise Fault("hash_mismatch")
        # Do not serve arbitrary HTML/XML as a local web origin.
        return raw,"application/octet-stream","original.bin"
    if legacy:
        raise Fault("invalid_request","请先提取原文。")
    n=request_int(args.get("offset",0),0,200000)
    with closing(rdonly(pin.get("database"))) as db:
        rows=[dict(r) for r in db.execute("""SELECT ordinal,location,text FROM passages
            WHERE document_id=? AND ordinal>? ORDER BY ordinal LIMIT 20""",(item["id"],n))]
    pin.ensure()
    return dict(id=item["id"],title=item["name"],size=item["bytes"],format=item["kind"],
                total=item["passages"],offset=n,rows=rows)


def search(service,key,args):
    pin=Pin(service,key,"personal",request_text(args.get("generation"),80))
    term=request_text(args.get("term","")).strip()
    offset=request_int(args.get("offset",0),0,10**8)
    with closing(rdonly(pin.get("database"))) as db:
        if args.get("semantic") is True:
            from semantic_v2 import ranked
            rows=ranked(db,term,args)
        elif not term:
            rows=[dict(r) for r in db.execute("""SELECT * FROM documents ORDER BY title,document_id
                LIMIT 26 OFFSET ?""",(offset,))]
        else:
            rows=[dict(r) for r in db.execute("""SELECT d.*,p.ordinal,p.location,p.text FROM documents d
                LEFT JOIN passages p ON p.document_id=d.document_id
                WHERE instr(lower(p.text),lower(?)) OR (instr(lower(d.title),lower(?)) AND coalesce(p.ordinal,1)=1)
                ORDER BY d.title,d.document_id,p.ordinal LIMIT 26 OFFSET ?""",(term,term,offset))]
    pin.ensure()
    return dict(rows=rows[:25],offset=offset,more=len(rows)>25,term=term,generation=pin.g["id"])
