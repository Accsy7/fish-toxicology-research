"""Persistent, bounded-memory export tasks. Publication follows independent readback."""
import csv
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import zipfile
from xml.sax.saxutils import escape

from assets_v2 import member
from catalogue_v2 import Snapshot, ident, request_int, request_text
from diagnostics import Fault
from store_v2 import VERSION, pack, safe
from transport import check_room, digests, publish, MIB


FORMATS={"csv","sql","xlsx","zip","sqlite3","schema","dictionary","manifest","documents"}
SUFFIX={"schema":"sql","dictionary":"csv","manifest":"json","documents":"zip"}
FIELDS=("collection","record_id","name","value","unit","species","support_type","version","example","part","record_json")
MIMES={"sql":"application/sql","csv":"text/csv; charset=utf-8","xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
       "json":"application/json","zip":"application/zip","sqlite3":"application/vnd.sqlite3"}
MAX_EXCEL=1048575


def clean(x):
    v="" if x is None else str(x)
    return "'"+v if v.lstrip().startswith(("=","-","+","@")) or v.startswith(("\t","\r","\n")) else v


def export_root(snap):
    return safe(snap.root/".fish-v2"/"exports")


def tables_for(snap,args):
    scope=args.get("scope")
    if scope=="all":
        rows=[t for t in snap.discover().values() if not t.get("derived")]
    elif scope in ("filtered","page"):
        rows=[snap.table(args["query"].get("table"))]
    elif scope=="selection":
        names=args.get("tables",[])
        if not isinstance(names,list) or len(names)>256 or not all(isinstance(n,str) for n in names):
            raise Fault("invalid_request")
        rows=[snap.table(k) for k in dict.fromkeys(names)]
    else:
        raise Fault("invalid_request")
    if not rows:
        raise Fault("missing","请先接入可读取的资料，或选择至少一张表。")
    return rows


def selected_files(snap,args):
    files=list(snap.files())
    if args.get("scope")=="files":
        selected=args["query"].get("files")
        if (args.get("format")!="zip" or not isinstance(selected,list) or not selected
                or not all(isinstance(n,str) for n in selected)):
            raise Fault("invalid_request")
        keep=set(selected)
        files=[r for r in files if r[1] in keep]
        if len(files)!=len(keep):
            raise Fault("version_conflict","所选文件已改变，请刷新并重新选择。")
    return files


def metadata(snap,args):
    fmt=args.get("format")
    if fmt not in FORMATS or not isinstance(args.get("query"),dict) or args.get("scope") not in ("all","selection","page","filtered","files"):
        raise Fault("invalid_request")
    if (fmt in ("zip","documents","sqlite3","manifest") and args["scope"] not in ("all","files")):
        raise Fault("invalid_request")
    tables=[]
    files=selected_files(snap,args)
    if fmt=="sqlite3":
        path=request_text(args["query"].get("path"),2048)
        files=[f for f in files if f[1]==path and path.lower().endswith((".sqlite3",".sqlite",".db"))]
        if len(files)!=1:
            raise Fault("missing","请先选择已登记的数据库文件。")
    elif fmt=="documents":
        files=list(snap.files({"personal"}))
    elif fmt not in ("zip","manifest"):
        tables=tables_for(snap,args)
        paths={r for t in tables for r in t["paths"]}
        files=[f for f in files if f[1] in paths]
    if not files:
        raise Fault("missing","此范围内没有已核验的资料。")
    if args["scope"] in ("filtered","page") and tables:
        snap.select(tables[0],args["query"])
    size=sum(member(snap.root,rel).stat().st_size for _,rel,_ in files)
    return dict(token=snap.token,files=len(files),tables=len(tables),input_bytes=size,
                free=shutil.disk_usage(snap.root).free,example=snap.example,output=str(export_root(snap)),
                personal=any(c in ("personal","documents") or c.startswith("legacy-") for c,_,_ in files))


def source_files(snap,args):
    for c,rel,sha in selected_files(snap,args or {}):
        yield dict(component=c,path=rel,bytes=member(snap.root,rel).stat().st_size,sha256=sha)


def manifest(snap,args=None):
    return dict(format="FishToxicology.library.v2",software=VERSION,example=snap.example,
                versions={k:p.g["revision"] for k,p in snap.pins.items()},files=list(source_files(snap,args)),
                scope=(args or {}).get("scope","all"))


def copy_verified(src,dst,sha,cancel):
    digest=hashlib.sha256()
    with src.open("rb") as f:
        while block:=f.read(2*MIB):
            cancel()
            digest.update(block)
            dst.write(block)
    if digest.hexdigest()!=sha:
        raise Fault("hash_mismatch",src.name)


def save_archive(ctx,snap,path):
    doc=manifest(snap,ctx.args)
    files=doc["files"]
    if doc["scope"]=="all":
        # Include only digest-bound, relative data bindings, never management
        # history, download credentials, in-progress or retained version files.
        doc["receipts"]={k:p.data for k,p in snap.pins.items()}
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_STORED,allowZip64=True) as out:
        for i,f in enumerate(files):
            ctx.report("保存当前库原件",done=i,total=len(files),unit="files",label=f["component"])
            p=snap.path(f["component"],f["path"])
            with out.open("library/"+f["path"],"w",force_zip64=True) as stream:
                copy_verified(p,stream,f["sha256"],ctx.cancel)
        out.writestr("library-manifest.json",pack(doc).encode("utf8"))
    with zipfile.ZipFile(path) as check:
        if len(check.infolist())!=len(files)+1 or json.loads(check.read("library-manifest.json"))!=doc:
            raise Fault("export")
        for i,f in enumerate(files):
            ctx.report("回读归档并核对摘要",done=i,total=len(files),unit="files")
            with check.open("library/"+f["path"]) as src:
                digest=hashlib.sha256()
                while block:=src.read(2*MIB):
                    ctx.cancel()
                    digest.update(block)
                if digest.hexdigest()!=f["sha256"]:
                    raise Fault("export","归档回读摘要不一致。")


def save_reference(ctx,snap,fmt,path):
    if fmt=="manifest":
        doc=manifest(snap)
        path.write_text(pack(doc),"utf8")
        if json.loads(path.read_bytes())!=doc:
            raise Fault("export")
        return
    tables=tables_for(snap,ctx.args)
    if fmt=="dictionary":
        with path.open("x",encoding="utf-8-sig",newline="") as dest:
            w=csv.writer(dest)
            w.writerow(["component","table","field","type","primary_key","source","version"])
            for t in tables:
                ctx.cancel()
                for field,typ in zip(t["columns"],t["types"]):
                    w.writerow([clean(x) for x in (t["component"],t["name"],field,typ,field in t["primary"],
                               t["paths"][0],snap.pins[t["component"]].g["revision"])])
        with path.open(encoding="utf-8-sig",newline="") as src:
            if sum(1 for _ in csv.reader(src))!=1+sum(len(t["columns"]) for t in tables):
                raise Fault("export")
    else:
        # Only synthesize data columns. Never replay user-supplied triggers, views or extensions.
        with path.open("x",encoding="utf8") as dest,closing(sqlite3.connect(":memory:")) as check:
            for t in tables:
                ctx.cancel()
                def affinity(name):
                    if "INT" in name.upper():return "INTEGER"
                    if any(t in name.upper() for t in ("REAL","DOUBLE","FLOAT")):return "REAL"
                    return "BLOB" if "BLOB" in name.upper() else "TEXT"
                fields=[ident(k)+" "+affinity(v) for k,v in zip(t["columns"],t["types"])]
                if t["primary"]:
                    fields.append("PRIMARY KEY ("+",".join(ident(key) for key in t["primary"])+")")
                sql="CREATE TABLE "+ident(t["component"]+"_"+t["name"]+"_"+t["id"][:10])+" ("+", ".join(fields)+");"
                check.execute(sql)
                dest.write(sql+"\n")


def record_line(t,pin,example,row):
    def first(*keys):
        return next((row[k] for k in keys if row.get(k) is not None),"")
    source=t["component"]+"/"+t["name"]+"@"+t["id"]
    prefix=[source,first("record_id","source_id","taxon_id","gene_id","protein_id","pathway_id","cid","id"),
            first("name","synonym","property_name","chemical_name","title","symbol"),first("value","value_text"),
            first("unit"),first("species","scientific_name"),first("support_type"),pin.g["revision"],int(example)]
    data=dict(collection=source,version=pin.g["revision"],example=example,software=VERSION,
              source=t["paths"][0] if len(t["paths"])==1 else t["component"]+"/"+t["name"],record=row)
    return [str(v) for v in prefix],pack(data)


def iter_records(ctx,snap,tables,stats):
    q=ctx.args["query"]
    scope=ctx.args["scope"]
    opts=q if scope in ("filtered","page") else {}
    cap=request_int(q.get("take",0),0,10**12)
    limit=request_int(q.get("limit",25),1,200) if scope=="page" else cap or None
    begin=request_int(q.get("offset",0),0,10**12) if scope=="page" else 0
    for t in tables:
        if cap and stats["rows"]>=cap:
            break
        ctx.report("读取已核验的记录",done=stats["rows"],unit="rows",label=t["title"])
        count=0
        with snap.stream(t,opts,limit,begin) as rows:
            for row in rows:
                if stats["rows"]%1024==0:
                    ctx.report("写入导出文件",done=stats["rows"],unit="rows",label=t["title"])
                    check_room(snap.root,16*MIB,floor=128*MIB)
                prefix,line=record_line(t,snap.pins[t["component"]],snap.example,row)
                stats["digest"].update((line+"\n").encode())
                stats["rows"]+=1
                count+=1
                yield prefix,line
                if cap and stats["rows"]>=cap:
                    break
        stats["tables"]+=1

def workbook(path,records):
    """Stream worksheet XML straight into Zip64, including reversible long cells."""
    ns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    office="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package="http://schemas.openxmlformats.org/package/2006/relationships"
    content="application/vnd.openxmlformats-officedocument.spreadsheetml."
    with zipfile.ZipFile(path,"x",zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
        def write(name,doc):
            z.writestr(name,'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+doc)
        def strings(row,idx):
            cells=[]
            for col,x in enumerate(row):
                txt=escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]"," ",str(x)))
                cells.append(f'<c r="{chr(65+col)}{idx}" t="inlineStr"><is><t xml:space="preserve">{txt}</t></is></c>')
            return ('<row r="'+str(idx)+'">'+"".join(cells)+"</row>").encode()
        def chunks():
            for pre,line in records:
                # At most 30000 UTF-16 code units per fragment even with surrogate pairs.
                for start in range(0,len(line),15000):
                    yield [x[:15000] for x in pre]+[str(start//15000+1),line[start:start+15000]]
        parts=iter(chunks())
        first=next(parts,None)
        sheet=0
        while first is not None or sheet==0:
            sheet+=1
            with z.open(f"xl/worksheets/sheet{sheet}.xml","w",force_zip64=True) as target:
                target.write((f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0">'
                    '<pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews>'
                    '<cols><col min="1" max="11" width="24" customWidth="1"/></cols><sheetData>').encode())
                target.write(strings(FIELDS,1))
                i=1
                while first is not None and i<=MAX_EXCEL:
                    i+=1
                    target.write(strings(first,i))
                    first=next(parts,None)
                target.write(f'</sheetData><autoFilter ref="A1:K{i}"/></worksheet>'.encode())
        ids=range(1,sheet+1)
        write("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              f'<Override PartName="/xl/workbook.xml" ContentType="{content}sheet.main+xml"/>'+
              "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{content}worksheet+xml"/>' for i in ids)+'</Types>')
        write("_rels/.rels",f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        write("xl/workbook.xml",f'<workbook xmlns="{ns}" xmlns:r="{office}"><sheets>'+
              "".join(f'<sheet name="Records_{i}" sheetId="{i}" r:id="rId{i}"/>' for i in ids)+'</sheets></workbook>')
        write("xl/_rels/workbook.xml.rels",f'<Relationships xmlns="{package}">'+
              "".join(f'<Relationship Id="rId{i}" Type="{office}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in ids)+'</Relationships>')


def read_excel(path):
    from openpyxl import load_workbook
    book=load_workbook(path,read_only=True)
    parts=[]
    try:
        for sheet in book:
            rows=sheet.iter_rows(values_only=True)
            if tuple(next(rows))!=FIELDS:
                raise Fault("export")
            for row in rows:
                if row[-2]=="1" and parts:
                    yield "".join(parts)
                    parts.clear()
                if int(row[-2])!=len(parts)+1:
                    raise Fault("export")
                parts.append(row[-1])
        if parts:
            yield "".join(parts)
    finally:
        book.close()


SQL_HEAD="BEGIN;\nCREATE TABLE IF NOT EXISTS catalog_records(collection TEXT, record_json TEXT);\n"


def read_lines(path,fmt):
    if fmt=="xlsx":
        yield from read_excel(path)
    elif fmt=="sql":
        with path.open(encoding="utf8") as f,closing(sqlite3.connect(":memory:")) as db:
            if f.readline()+f.readline()!=SQL_HEAD:
                raise Fault("export")
            db.executescript(SQL_HEAD)
            for i,line in enumerate(f):
                if line=="COMMIT;\n":
                    if f.read(1):
                        raise Fault("export")
                    return
                prefix="INSERT INTO catalog_records VALUES ('"
                if not line.startswith(prefix) or not line.endswith("');\n"):
                    raise Fault("export")
                # Decode the literal pair, never execute text read from an export.
                values=re.fullmatch(r"'((?:[^']|'')*)','((?:[^']|'')*)'",line[len(prefix)-1:-3])
                if not values:
                    raise Fault("export")
                yield values[2].replace("''","'")
            raise Fault("export")
    else:
        with path.open(encoding="utf-8-sig",newline="") as f:
            for row in csv.DictReader(f):
                yield row["record_json"]


def records_export(ctx,snap,fmt,path):
    tables=tables_for(snap,ctx.args)
    stats={"rows":0,"tables":0,"digest":hashlib.sha256()}
    records=iter_records(ctx,snap,tables,stats)
    with closing(records):
        if fmt=="xlsx":
            workbook(path,records)
        elif fmt=="sql":
            with path.open("x",encoding="utf8",newline="\n") as f:
                f.write(SQL_HEAD)
                for pre,line in records:
                    f.write("INSERT INTO catalog_records VALUES ('"+pre[0].replace("'","''")+"','"+line.replace("'","''")+"');\n")
                f.write("COMMIT;\n")
        else:
            with path.open("x",encoding="utf-8-sig",newline="") as f:
                w=csv.writer(f)
                w.writerow(FIELDS)
                for pre,line in records:
                    w.writerow([clean(v) for v in pre]+[1,line])
    digest=hashlib.sha256()
    count=0
    csv.field_size_limit(128*MIB)
    for line in read_lines(path,fmt):
        if count%1024==0:
            ctx.report("回读导出记录",done=count,total=stats["rows"],unit="rows")
        digest.update((line+"\n").encode())
        count+=1
    if count!=stats["rows"] or digest.digest()!=stats["digest"].digest():
        raise Fault("export","导出记录与读取记录不一致。")
    return dict(rows=count,tables=stats["tables"],content=digest.hexdigest())


def run(ctx):
    args=ctx.args
    fmt=args["format"]
    snap=Snapshot(ctx.service,ctx.key,args["token"],ctx.cancel)
    meta=metadata(snap,args)
    root=export_root(snap)
    root.mkdir(parents=True,exist_ok=True)
    check_room(root,meta["input_bytes"] if fmt in ("zip","sqlite3") else MIB,floor=128*MIB)
    label=("Sample-" if snap.example else "")+"FishToxicology-"+fmt+"-"+ctx.job[:12]+"."+SUFFIX.get(fmt,fmt)
    target=safe(root/label)
    details={}
    with tempfile.TemporaryDirectory(prefix="preparing-",dir=root) as scratch:
        path=safe(Path(scratch)/label)
        if fmt=="zip":
            save_archive(ctx,snap,path)
        elif fmt=="documents":
            from documents_v2 import backup
            backup(ctx,snap,path)
        elif fmt=="sqlite3":
            rel=args["query"]["path"]
            component,_,sha=next(x for x in snap.files() if x[1]==rel)
            with path.open("xb") as out:
                copy_verified(snap.path(component,rel),out,sha,ctx.cancel)
            if digests(path,ctx.cancel)[0]!=sha:
                raise Fault("export")
        elif fmt in ("schema","dictionary","manifest"):
            save_reference(ctx,snap,fmt,path)
        else:
            details=records_export(ctx,snap,fmt,path)
        ctx.report("校验导出文件")
        digest=digests(path,ctx.cancel)[0]
        size=path.stat().st_size
        snap.ensure()
        publish(path,target)
    amount=f' · {details["rows"]:,} 条' if "rows" in details else ""
    return dict(message=f"已保存并回读 {label}{amount}",file=label,bytes=size,sha256=digest,
                format=fmt,scope=args["scope"],example=snap.example,**details),[]
