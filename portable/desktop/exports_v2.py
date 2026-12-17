"""Persistent, bounded-memory export tasks. Publication follows independent readback."""
import base64
import csv
import gzip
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

from assets_v2 import member, signature
from catalogue_v2 import Snapshot, ident, request_int, request_text
from diagnostics import Fault
from store_v2 import VERSION, pack, safe, uid
from transport import check_room, digests, publish, MIB


FORMATS={"csv","sql","xlsx","zip","sqlite3","schema","dictionary","manifest","documents"}
SUFFIX={"schema":"sql","dictionary":"csv","manifest":"json","documents":"zip"}
FIELDS=("collection","record_id","name","value","unit","species","support_type","version","example","part","record_json")
MIMES={"sql":"application/sql","csv":"text/csv; charset=utf-8","xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
       "json":"application/json","zip":"application/zip","sqlite3":"application/vnd.sqlite3"}
MAX_EXCEL=1048575
# 15,000 Unicode scalars still fit in one cell even if all need surrogate pairs.
CELL_CHARS=15000
# Keep a wrapped detail row readable even in a CJK fallback font.
DETAIL_CHARS=400
LONG_KEY=":details"
LONG_PREFIX="长记录 "
LONG_HEADER=("明细编号","原始编号","分段序号","原始记录 JSON")


def clean(x):
    v="" if x is None else str(x)
    return "'"+v if v.lstrip().startswith(("=","-","+","@")) or v.startswith(("\t","\r","\n")) else v


def export_root(snap):
    return safe(snap.root/".fish-v2"/"exports")


def destination(snap,args):
    """An explicit backup destination must already exist outside managed data."""
    folder=request_text(args["query"].get("backup_folder",""),2048)
    if not folder:
        return export_root(snap)
    if snap.example or args["format"] not in ("zip","documents") or args["scope"]!="all":
        raise Fault("invalid_request","仅个人资料库的完整备份可以另选存放位置。")
    return external_folder(snap,folder)


def external_folder(snap,folder):
    root=safe(folder)
    if not root.is_dir():
        raise Fault("missing","请选择已存在的文件夹。")
    root=safe(root.resolve(strict=True))
    from library_v2 import APP_ROOT,recognized
    protected=[snap.root,snap.service.home,APP_ROOT]
    protected.extend(Path(lib["location"]) for lib in snap.service.store.libraries())
    if (any(root.is_relative_to(p) for p in protected) or ".fish-v2" in {p.casefold() for p in root.parts}
            or any(recognized(p) for p in (root,*root.parents) if p!=p.parent)):
        raise Fault("unsafe_path","请选择资料库和程序管理目录之外的文件夹。")
    return root


def backup_id(folder):
    # Drive letters and paths can be reused while a backup waits in the queue.
    # Return an opaque identity, never the native volume or directory number.
    st=safe(folder).stat()
    return signature([os.path.normcase(str(folder)),str(st.st_dev),str(st.st_ino),
                      getattr(st,"st_birthtime_ns",None)])


def check_backup(folder,expected):
    if not expected or backup_id(folder)!=expected:
        raise Fault("version_conflict","备份目标盘或文件夹已变化，请重新选择保存位置。")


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
        query=args["query"]
        if "file_bits" in query:
            encoded=query["file_bits"]
            if (args.get("format")!="zip" or not isinstance(encoded,str) or not 0<len(encoded)<=50000
                    or "files" in query or query.get("selection_key")!=snap.file_selection_key()):
                raise Fault("version_conflict","所选资料版本已变化，请重新选择文件。")
            try:
                bits=base64.b64decode(encoded,validate=True)
            except (ValueError,TypeError) as exc:
                raise Fault("invalid_request") from exc
            if not bits or not bits[-1] or (len(bits)-1)*8+bits[-1].bit_length()>len(files):
                raise Fault("invalid_request","文件选集含无效编号。")
            files.sort(key=lambda row:row[1])
            return [row for i,row in enumerate(files[:len(bits)*8]) if bits[i//8]&(1<<(i%8))]
        selected=query.get("files")
        if (args.get("format")!="zip" or not isinstance(selected,list) or not selected
                or not all(isinstance(n,str) for n in selected)):
            raise Fault("invalid_request")
        keep=set(selected)
        files=[r for r in files if r[1] in keep]
        if len(files)!=len(keep):
            raise Fault("version_conflict","所选文件已改变，请刷新并重新选择。")
    return files


def output_name(fmt,query,example,job):
    if not isinstance(fmt,str) or fmt not in FORMATS:
        raise Fault("invalid_request")
    suffix="."+SUFFIX.get(fmt,fmt)
    name=request_text(query.get("filename",""),100)
    if name:
        if name.lower().endswith(suffix):
            name=name[:-len(suffix)]
        if (not name or name[0]=="." or name[-1] in ". "
                or re.search(r'[\\/:*?"<>|\x00-\x1f]',name)
                or re.fullmatch(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?",name,re.I)):
            raise Fault("invalid_request","请填写文件名，不能包含路径或 Windows 保留名称。")
    else:
        name="FishToxicology-"+fmt+"-"+job[:12]
    return ("Sample-" if example else "")+name+suffix


def file_scope(snap,args):
    query=args.get("query")
    if not isinstance(query,dict) or "file_generation" not in query:
        return snap
    if args.get("scope")!="files" or args.get("format")!="zip" or not query["file_generation"]:
        raise Fault("invalid_request")
    return snap.file_view(query["file_generation"])


def metadata(snap,args):
    snap=file_scope(snap,args)
    fmt=args.get("format")
    if fmt not in FORMATS or not isinstance(args.get("query"),dict) or args.get("scope") not in ("all","selection","page","filtered","files"):
        raise Fault("invalid_request")
    if (fmt in ("zip","documents","sqlite3","manifest") and args["scope"] not in ("all","files")):
        raise Fault("invalid_request")
    proposed=output_name(fmt,args["query"],False,uid())
    target=destination(snap,args)
    external=target!=export_root(snap)
    volume=target if external else snap.root
    folder_key=backup_id(target) if external else None
    tables=[]
    files=selected_files(snap,args)
    if fmt=="sqlite3":
        path=request_text(args["query"].get("path"),2048)
        files=[f for f in files if f[1]==path and path.lower().endswith((".sqlite3",".sqlite",".db"))]
        if len(files)!=1:
            raise Fault("missing","请先选择已登记的数据库文件。")
    elif fmt=="documents":
        originals={item["path"] for item in snap.pins["personal"].data["items"]} if "personal" in snap.pins else set()
        files=[f for f in snap.files({"personal"}) if f[1] in originals]
        if len(files)!=len(originals):
            raise Fault("bad_index","个人文档登记不完整，请核对原件。")
    elif fmt not in ("zip","manifest"):
        tables=tables_for(snap,args)
        paths={r for t in tables for r in t["paths"]}
        files=[f for f in files if f[1] in paths]
    if not files:
        raise Fault("missing","此范围内没有已核验的资料。")
    if args["scope"] in ("filtered","page") and tables:
        snap.select(tables[0],args["query"])
    size=sum(member(snap.root,rel).stat().st_size for _,rel,_ in files)
    free=shutil.disk_usage(volume).free
    same_volume=volume.stat().st_dev==snap.root.stat().st_dev
    if external:
        check_backup(target,folder_key)
    snap.ensure()
    return dict(extension=SUFFIX.get(fmt,fmt),token=snap.token,files=len(files),tables=len(tables),input_bytes=size,
                free=free,example=snap.example,output=str(target),suggested_filename=proposed,
                same_volume=same_volume,backup_id=folder_key,
                historical_files=bool(snap.file_generation and snap.file_generation not in snap.ids.values()),
                versions={k:snap.pins[k].g["revision"] for k in sorted({c for c,_,_ in files})},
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
            ctx.report("保存所选文件" if doc["scope"]=="files" else "保存当前库原件",
                       done=i,total=len(files),unit="files",label=f["component"])
            p=snap.path(f["component"],f["path"])
            with out.open("library/"+f["path"],"w",force_zip64=True) as stream:
                copy_verified(p,stream,f["sha256"],ctx.cancel)
        out.writestr("library-manifest.json",pack(doc).encode("utf8"))
    with zipfile.ZipFile(path) as check:
        if doc["scope"]=="all" and not snap.example:
            # Do not publish a whole-library backup the installed restore
            # reader rejects, even if all member bytes were copied intact.
            from restore_v2 import header
            actual=header(check)
        else:
            actual=json.loads(check.read("library-manifest.json"))
        if len(check.infolist())!=len(files)+1 or actual!=doc:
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
    if doc["scope"]=="all" and not snap.example:
        return actual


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


def record_line(t,pin,example,row,selection=None):
    def first(*keys):
        return next((row[k] for k in keys if row.get(k) is not None),"")
    source=t["component"]+"/"+t["name"]+"@"+t["id"]
    prefix=[source,first("record_id","chemical_id","source_id","taxon_id","gene_id","protein_id","pathway_id","cid","id"),
            first("name","preferred_name","synonym","property_name","chemical_name","title","symbol"),first("value","value_text"),
            first("unit"),first("species","scientific_name"),first("support_type"),pin.g["revision"],int(example)]
    data=dict(collection=source,version=pin.g["revision"],example=example,software=VERSION,
              source=t["paths"][0] if len(t["paths"])==1 else t["component"]+"/"+t["name"],record=row)
    if selection is not None:
        data["selection"]=selection
    return [str(v) for v in prefix],pack(data)


def iter_records(ctx,snap,tables,stats):
    q=ctx.args["query"]
    scope=ctx.args["scope"]
    opts=q if scope in ("filtered","page") else {}
    cap=request_int(q.get("take",0),0,10**12)
    limit=request_int(q.get("limit",25),1,200) if scope=="page" else cap or None
    begin=request_int(q.get("offset",0),0,10**12) if scope=="page" else 0
    if scope=="filtered" or (scope!="page" and len(tables)==1):
        begin=request_int(q.get("start",1),1,10**12)-1
        if begin and limit is None:
            limit=10**15
    # Only include applied query fields. Paths, task IDs and local tokens never leave the application.
    selection={"scope":scope,"start":begin+1,"take":None if limit==10**15 else limit}
    if opts:
        for key in ("term","filters","facets","sort","desc"):
            if key in opts and opts[key] not in (None,"",[],{}):
                selection[key]=opts[key]
    if scope=="selection":
        selection["tables"]=[t["id"] for t in tables]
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
                prefix,line=record_line(t,snap.pins[t["component"]],snap.example,row,selection)
                stats["digest"].update((line+"\n").encode())
                stats["rows"]+=1
                count+=1
                yield prefix,line,t,row
                if cap and stats["rows"]>=cap:
                    break
        stats["tables"]+=1

def source_columns(t):
    # Keep the original names wherever possible. Added provenance columns have
    # reserved names and the lossless JSON value remains independently readable.
    reserved={"_collection","_revision","_example","明细编号","part","record_json"}
    out=[]
    for key in t["columns"]:
        name=key
        while name.casefold() in reserved:
            name="source_"+name
        reserved.add(name.casefold())
        out.append((name,key))
    if "raw_zlib" in t["columns"] and "original_record" not in t["columns"]:
        out.append(("original_record","original_record"))
    return out


def native_cells(row,columns):
    for _,key in columns:
        value=row.get(key)
        yield pack(value) if isinstance(value,(dict,list)) else value


def workbook(path,records,tables=()):
    """Single pass, one or more sheets per table, no temporary uncompressed XML."""
    from xml.sax.saxutils import quoteattr
    ns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    office="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package="http://schemas.openxmlformats.org/package/2006/relationships"
    content="application/vnd.openxmlformats-officedocument.spreadsheetml."
    layouts={t["id"]:source_columns(t) for t in tables}
    headers={k:tuple(name for name,_ in cols)+("_collection","_revision","_example","明细编号","part","record_json")
             for k,cols in layouts.items()}
    headers[""]=FIELDS[:-2]+("明细编号",)+FIELDS[-2:]
    headers[LONG_KEY]=LONG_HEADER
    if any(len(h)>16384 for h in headers.values()):
        raise Fault("export","字段数量超过 Excel 每张表的列数限制，请选择 CSV 或 SQL。")
    column_names=[]
    for col in range(1,max(map(len,headers.values()))+1):
        v=col
        name=""
        while v:
            v,i=divmod(v-1,26)
            name=chr(65+i)+name
        column_names.append(name)
    def width(k):
        if k==LONG_HEADER[-1]:
            return 96
        # Allow space for CJK field names and the Excel filter affordance.
        wide={"name","chemical_name","species","scientific_name","preferred_name","synonym","property_name","support_type"}
        prose={"text","title","note","description","original_record","exposure_conditions","abstract"}
        minimum=44 if k.casefold() in prose else 26 if k.casefold() in wide else 15
        return max(minimum,min(46,5+sum(2 if ord(c)>255 else 1 for c in k)))
    def cell(col,idx,value,detail,label):
        addr=column_names[col]+str(idx)
        if idx!=1 and type(value) in (float,int) and (type(value) is float or abs(value)<10**15):
            style=' s="4"' if detail and col==2 else ""
            return f'<c r="{addr}"{style}><v>{value}</v></c>'
        if value is None:
            return f'<c r="{addr}"/>'
        text=str(value)
        overflow=len(text)>CELL_CHARS
        if overflow:
            text=(f"[长记录 {label}] "+" ".join(text[:14].split()) if label else text[:CELL_CHARS-1])+"…"
        text=escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]"," ",text)).replace("\r","&#13;")
        style=' s="1"' if idx==1 else ' s="3"' if detail else ' s="2"' if overflow else ""
        return f'<c r="{addr}"{style} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
    def cells(row,idx,detail=False,widths=()):
        label=row[-3] if idx>1 and not detail and row[-2]>1 else None
        points=25 if idx==1 else 0
        if label:
            # Reserve lines only for actual previews. Numeric values and their
            # previews share a baseline, even in narrow source columns.
            narrowest=min((w for w,v in zip(widths,row)
                           if isinstance(v,str) and len(v)>CELL_CHARS),default=None)
            if narrowest:
                points=34 if narrowest>=32 else 51 if narrowest>=22 else 85
        if detail and idx>1:
            # Roughly two cells per CJK character and one for plain ASCII.
            # Leave extra room for wide Latin letters and mixed-script wraps.
            part=row[-1]
            units=(len(part)+len(part.encode("utf8"))+1)//2+part.count("W")+part.count("M")
            points=min(378,max(44,6+17*((units+89)//90)))
        height=f' ht="{points}" customHeight="1"' if points else ""
        values="".join(cell(col,idx,x,detail,label) for col,x in enumerate(row))
        return f'<row r="{idx}"{height}>{values}</row>'.encode()
    def chunks(long_records):
        # Record keys are independent of identifiers (often absent or repeated).
        # The normal case neither duplicates JSON nor allocates a scratch file.
        for index,(pre,line,*extra) in enumerate(records,1):
            if extra:
                t,row=extra
                key=t["id"]
                values=[*native_cells(row,layouts[key]),pre[0],pre[7],pre[8]]
            else:
                key=""
                values=pre
            label=f"R{index}"
            if len(line)<=CELL_CHARS:
                yield key,[*values,label,1,line]
                continue
            count=(len(line)+DETAIL_CHARS-1)//DETAIL_CHARS
            for i in range(count):
                segment=line[i*DETAIL_CHARS:(i+1)*DETAIL_CHARS]
                long_records.write((pack([label,pre[1],i+1,segment])+"\n").encode("utf8"))
            yield key,[*values,label,count,hashlib.sha256(line.encode()).hexdigest()]

    def details(storage):
        storage.seek(0)
        with gzip.GzipFile(fileobj=storage,mode="rb") as src:
            for line in src:
                yield LONG_KEY,json.loads(line)

    # OpenXML order requires the primary sheets to close before opening the
    # detail sheet. Only oversized values are spooled, compressed, in this job.
    with tempfile.SpooledTemporaryFile(max_size=MIB,dir=Path(path).parent) as storage, \
            zipfile.ZipFile(path,"x",zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z, \
            gzip.GzipFile(fileobj=storage,mode="wb",compresslevel=1,mtime=0) as long_records:
        def write(name,doc):
            z.writestr(name,'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+doc)
        parts=iter(chunks(long_records))
        first=next(parts,None)
        titles={t["id"]:t["title"] for t in tables}
        pages=[]
        def page(key):
            nonlocal first
            idx=len(pages)+1
            name=re.sub(r"[\[\]:*?/\\\x00-\x1f]"," ",titles.get(key,"Records")).strip(" '") or "Records"
            name=(str(idx)+" "+name).encode("utf-16-le")[:62].decode("utf-16-le","ignore").rstrip(" '")
            if key==LONG_KEY:
                name=LONG_PREFIX+str(idx-detail_start)
            pages.append(name)
            head=headers[key]
            widths=tuple(width(k) for k in head)
            last=column_names[len(head)-1]
            with z.open(f"xl/worksheets/sheet{idx}.xml","w",force_zip64=True) as target:
                cols="".join(f'<col min="{i}" max="{i}" width="{widths[i-1]}" customWidth="1"'+
                             (' hidden="1"' if key!=LONG_KEY and k in ("_revision","_collection","part","record_json") else "")+
                             '/>' for i,k in enumerate(head,1))
                target.write((f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0" showGridLines="1">'
                    '<pane xSplit="1" ySplit="1" topLeftCell="B2" activePane="bottomRight" state="frozen"/></sheetView></sheetViews>'
                    '<sheetFormatPr defaultRowHeight="18"/><cols>'+cols+'</cols><sheetData>').encode())
                target.write(cells(head,1))
                i=1
                while first is not None and first[0]==key and i<=MAX_EXCEL:
                    i+=1
                    target.write(cells(first[1],i,key==LONG_KEY,widths))
                    first=next(parts,None)
                target.write(f'</sheetData><autoFilter ref="A1:{last}{i}"/></worksheet>'.encode())
        if tables:
            for t in tables:
                page(t["id"])
                while first and first[0]==t["id"]:
                    page(t["id"])
        else:
            page("")
            while first:
                page("")
        if first:
            raise Fault("export","工作表顺序与读取顺序不一致。")
        long_records.close()
        detail_start=len(pages)
        parts=iter(details(storage))
        first=next(parts,None)
        while first:
            page(LONG_KEY)
        ids=range(1,len(pages)+1)
        write("xl/styles.xml",f'<styleSheet xmlns="{ns}">'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FF24546B"/></patternFill></fill></fills>'
              '<borders count="2"><border/><border><bottom style="thin"><color rgb="FFDCE7EC"/></bottom></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="5"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1" applyFont="1" applyFill="1"><alignment vertical="center"/></xf>'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="bottom"/></xf>'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1" applyBorder="1"><alignment wrapText="1" vertical="top"/></xf>'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        write("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              f'<Override PartName="/xl/workbook.xml" ContentType="{content}sheet.main+xml"/>'
              f'<Override PartName="/xl/styles.xml" ContentType="{content}styles+xml"/>'+
              "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{content}worksheet+xml"/>' for i in ids)+'</Types>')
        write("_rels/.rels",f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        write("xl/workbook.xml",f'<workbook xmlns="{ns}" xmlns:r="{office}"><sheets>'+
              "".join(f'<sheet name={quoteattr(pages[i-1])} sheetId="{i}" r:id="rId{i}"/>' for i in ids)+'</sheets></workbook>')
        write("xl/_rels/workbook.xml.rels",f'<Relationships xmlns="{package}">'+
              f'<Relationship Id="rStyle" Type="{office}/styles" Target="styles.xml"/>'+
              "".join(f'<Relationship Id="rId{i}" Type="{office}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in ids)+'</Relationships>')


def read_excel(path):
    """Stream long records by key and part. Also read earlier inline continuation rows."""
    from openpyxl import load_workbook
    book=load_workbook(path,read_only=True)
    def detail_rows():
        for sheet in book:
            if sheet.title.startswith(LONG_PREFIX):
                rows=sheet.iter_rows(values_only=True)
                if tuple(next(rows,()))!=LONG_HEADER:
                    raise Fault("export","长记录表头不完整。")
                yield from rows
    detail=detail_rows()
    parts=[]
    try:
        for sheet in book:
            if sheet.title.startswith(LONG_PREFIX):
                continue
            rows=sheet.iter_rows(values_only=True)
            header=tuple(next(rows,()))
            if header[-2:]!=("part","record_json"):
                raise Fault("export","缺少原始记录列。")
            current=header[-3:]==("明细编号","part","record_json")
            for row in rows:
                if len(row)!=len(header):
                    raise Fault("export","记录字段数不一致。")
                if current:
                    label,count,value=row[-3:]
                    if not label or type(count) is not int or count<1 or not isinstance(value,str):
                        raise Fault("export","记录编号或分段数有误。")
                    if count==1:
                        yield value
                        continue
                    chunks=[]
                    for index in range(1,count+1):
                        part=next(detail,None)
                        if (not part or len(part)!=4 or part[0]!=label or part[2]!=index
                                or not isinstance(part[3],str) or len(part[3])>CELL_CHARS):
                            raise Fault("export","长记录编号或分段顺序不一致。")
                        chunks.append(part[3])
                    raw="".join(chunks)
                    if hashlib.sha256(raw.encode()).hexdigest()!=value:
                        raise Fault("export","长记录原文与摘要不一致。")
                    yield raw
                else:
                    if str(row[-2])=="1" and parts:
                        yield "".join(parts)
                        parts.clear()
                    if int(row[-2])!=len(parts)+1:
                        raise Fault("export")
                    parts.append(row[-1])
        if parts:
            yield "".join(parts)
        if next(detail,None) is not None:
            raise Fault("export","存在无法对应的长记录。")
    finally:
        detail.close()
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
                pos=len(prefix)
                while True:
                    pos=line.find("'",pos)
                    if pos<0:
                        raise Fault("export")
                    if line[pos+1:pos+2]!="'":
                        break
                    pos+=2
                if line[pos:pos+3]!="','":
                    raise Fault("export")
                text=line[pos+3:-4]
                decoded=text.replace("''","'")
                if decoded.replace("'","''")!=text:
                    raise Fault("export")
                yield decoded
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
            workbook(path,records,tables)
        elif fmt=="sql":
            with path.open("x",encoding="utf8",newline="\n") as f:
                f.write(SQL_HEAD)
                for pre,line,t,row in records:
                    f.write("INSERT INTO catalog_records VALUES ('"+pre[0].replace("'","''")+"','"+line.replace("'","''")+"');\n")
                f.write("COMMIT;\n")
        else:
            with path.open("x",encoding="utf-8-sig",newline="") as f:
                w=csv.writer(f)
                columns=source_columns(tables[0]) if len(tables)==1 else None
                w.writerow([clean(k) for k,_ in columns]+["_collection","_revision","_example","part","record_json"]
                           if columns else FIELDS)
                for pre,line,t,row in records:
                    values=[*native_cells(row,columns),pre[0],pre[7],pre[8]] if columns else pre
                    w.writerow([v if type(v) in (int,float) else clean(v) for v in values]+[1,line])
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
    snap=file_scope(Snapshot(ctx.service,ctx.key,args["token"],ctx.cancel),args)
    meta=metadata(snap,args)
    root=safe(meta["output"])
    external=root!=export_root(snap)
    if not external:
        root.mkdir(parents=True,exist_ok=True)
    def guard():
        snap.ensure()
        if external:
            check_backup(root,args["query"].get("backup_id"))
    check_room(root,meta["input_bytes"] if fmt in ("zip","documents","sqlite3") else MIB,floor=128*MIB)
    guard()
    label=output_name(fmt,args["query"],snap.example,ctx.job)
    target=safe(root/label)
    if target.exists():
        label=target.stem+"-"+ctx.job[:12]+target.suffix
        target=safe(root/label)
    details={}
    with tempfile.TemporaryDirectory(prefix="preparing-",dir=root) as scratch:
        path=safe(Path(scratch)/label)
        archive=None
        if fmt=="zip":
            archive=save_archive(ctx,snap,path)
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
        # Flush the actual export, including ZIP directory records, before
        # publication. A failed flush leaves an existing destination intact.
        with path.open("r+b") as completed:
            os.fsync(completed.fileno())
        digest=digests(path,ctx.cancel)[0]
        size=path.stat().st_size
        if archive:
            from receiver_v2 import handoff
            details["handoff"]=handoff(archive,size,digest)
        guard()
        publish(path,target)
    amount=f' · {details["rows"]:,} 条' if "rows" in details else ""
    return dict(message=f"已保存并回读 {label}{amount}",file=label,bytes=size,sha256=digest,
                format=fmt,scope=args["scope"],example=snap.example,versions=meta["versions"],
                backup_folder=str(root) if external else None,**details),[]
