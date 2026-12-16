"""Version-bound, read-only page queries and independently readable exports."""
from collections import OrderedDict
from contextlib import closing
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time

import current_synonyms as syn
import public_ecotox
import current_pathways
import current_sdf_reader as sdf
from components import current_bioassay as bio
from software.toolkit.tools.export_jobs import ExportJobs, native, safe_cell

from assets_v2 import member, relative, signature, LEDGER
from diagnostics import Fault, classify
from library_v2 import scoped
from store_v2 import VERSION, identity, read_object, safe
from transport import check_room, MIB

KINDS={"species":"base","names":"names","ecotox":"ecotox","pubchem":"pubchem","aid":"bioassay",
       "cid":"bioassay","reactome":"pathways","hierarchy":"pathways","goa":"pathways"}
MAX_PAGE=200
ATTRIBUTION={"base":"FishToxicology · species","names":"Source synonym claims",
             "ecotox":"U.S. EPA · ECOTOX Knowledgebase","bioassay":"PubChem BioAssay · NCBI",
             "pubchem":"PubChem Compound · NCBI","pathways":"Reactome / EMBL-EBI GOA"}
NOTICES="https://github.com/Accsy7/fish-toxicology-research/blob/main/THIRD_PARTY_NOTICES.md"


def rdonly(path):
    db=sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def integer(term):
    if not re.fullmatch("[1-9][0-9]{0,11}",term):
        raise Fault("invalid_request","请输入正整数编号。")
    return int(term)


def parse_args(args):
    kind=args.get("kind")
    term=args.get("term","")
    limit=args.get("limit",25)
    offset=args.get("offset",0)
    if (kind not in KINDS or not isinstance(term,str) or len(term)>512 or "\x00" in term
            or type(limit) is not int or not 1<=limit<=MAX_PAGE or type(offset) is not int or not 0<=offset<=10**8):
        raise Fault("invalid_request")
    term=term.strip()
    if kind=="names" and not term:
        raise Fault("invalid_request","请输入需要精确匹配的名称。")
    return kind,term,limit,offset


class Pin:
    """Validate only files read by the requested partition, including cache hits."""
    def __init__(self,service,key,component,expected,*,active=None):
        self.service=service
        self.store=service.store
        self.key=key
        self.component=component
        if active is None:
            record,self.g=self.store.selected_binding(key,component)
            self.root=scoped(service,record)
        else:
            self.root,self.g=active
            if self.g["library"]!=key or self.g["component"]!=component:
                raise Fault("version_conflict")
        if not self.g:
            raise Fault("missing","请先在「资料库」中接入对应组件。")
        if expected is not None and expected!=self.g["id"]:
            raise Fault("version_conflict")
        self.data=self.g["receipt"]
        if signature([component,self.data])!=self.g["revision"]:
            raise Fault("damaged_state")
        self.seen={}

    def file(self,path,cancel=lambda:None):
        path=safe(path,file=True)
        rel=relative(self.root,path)
        sha=self.data["files"].get(rel)
        stamp=identity(path)
        if not sha or self.store.hash(path,cancel)!=sha or stamp!=identity(path):
            raise Fault("hash_mismatch",path.name)
        self.seen[path]=stamp
        return path

    def get(self,key):
        return self.file(member(self.root,self.data[key]))

    def ensure(self):
        for path,stamp in self.seen.items():
            if identity(path)!=stamp:
                raise Fault("source_changed",path.name)
        record,now=self.store.selected_binding(self.key,self.component,metadata=False)
        if (not now or now["id"]!=self.g["id"] or now["revision"]!=self.g["revision"]
                or scoped(self.service,record)!=self.root):
            raise Fault("version_conflict")


def species(pin,term,limit,offset):
    with closing(rdonly(pin.get("database"))) as db:
        sql="""SELECT taxon_id,ncbi_taxid,scientific_name,common_name FROM taxa
          WHERE instr(lower(scientific_name),lower(?)) OR instr(lower(common_name),lower(?))
          OR CAST(ncbi_taxid AS TEXT)=? OR CAST(taxon_id AS TEXT)=?
          ORDER BY scientific_name,taxon_id LIMIT ? OFFSET ?"""
        return [dict(row) for row in db.execute(sql,(term,term,term,term,limit,offset))]


def pathway(pin,kind,term,limit,offset):
    folder=member(pin.root,pin.data["folder"])
    db_path=pin.file(folder/("goa/data.sqlite3" if kind=="goa" else "reactome/component.sqlite3"))
    sql,values=current_pathways._query(kind,term)
    with closing(rdonly(db_path)) as db:
        return [dict(row) for row in db.execute(sql+" LIMIT ? OFFSET ?",(*values,limit,offset))]


def activity(pin,kind,value,limit,offset):
    import duckdb
    info=pin.get("proof")
    data=read_object(info,64*1024**2)
    base="activities/" if kind=="aid" else f"activities/cid_bucket={value%bio.BUCKETS}/"
    names=[k for k in data["indexes"] if k.startswith(base)]
    if not names:
        names=[next(k for k in data["indexes"] if k.startswith("activities/"))]
    for rel in names+["assays.parquet","revoked.parquet"]:
        p=pin.file(member(info.parent,rel))
        data["indexes"][rel]["identity"]=bio.identity(p)
    with duckdb.connect(config={"threads":2,"memory_limit":"512MB","autoinstall_known_extensions":False,
                                "autoload_known_extensions":False,"temp_directory":""}) as db:
        cursor=bio.query(db,info.parent,data,kind,value,offset,limit)
        fields=[d[0] for d in cursor.description]
        return [dict(zip(fields,row)) for row in cursor.fetchall()]


def molecule(pin,cid,raw=False):
    d=member(pin.root,pin.data["folder"])
    for stem in pin.data["bands"]:
        start,end=map(int,sdf.STEM.fullmatch(stem).groups())
        if start<=cid<=end:
            break
    else:
        return None
    snapshot=d.name
    if stem in pin.data.get("origins",{}):
        d=member(pin.root,pin.data["origins"][stem])
    items={}
    for kind in (("raw","locator","gzidx") if raw else ("projection","raw")):
        path=sdf.member(d,stem,kind)
        digest=pin.data["files"][relative(pin.root,path)]
        if not raw and kind=="raw":
            items[kind]=dict(sha256=digest)
        else:
            items[kind]=dict(sha256=digest,identity=sdf.stamp(pin.file(path)))
    conf=dict(schema=1,snapshot=d.name,root=str(d),shards={stem:items})
    item=sdf.read_entry(conf,cid,raw)
    if item is not None and not raw:
        item["snapshot"]=snapshot
        item["stored_snapshot"]=d.name
    return item


def match_names(pin,term,limit,offset):
    bp=pin.get("binding")
    pin.file(bp.parent/LEDGER)
    bucket=hashlib.md5(term.lower().encode()).hexdigest()[:2]
    prefix=relative(pin.root,bp.parent/"index"/("bucket="+bucket))+"/"
    for rel in pin.data["files"]:
        if rel.startswith(prefix):
            pin.file(member(pin.root,rel))
    answer=syn.invoke(bp,"query",dict(term=term,limit=limit,offset=offset),interpreter=sys.executable)
    return answer["matches"],answer["total_matching_derived_rows"]


def _execute(pin,kind,term,limit,offset):
    total=None
    if kind=="species":
        rows=species(pin,term,limit+1,offset)
    elif kind=="names":
        rows,total=match_names(pin,term,limit,offset)
    elif kind in ("goa","reactome","hierarchy"):
        rows=pathway(pin,kind,term,limit+1,offset)
    elif kind=="ecotox":
        answer=public_ecotox.search(pin.get("database"),term,offset=offset,limit=limit)
        rows,total=answer["items"],answer["total"]
    elif kind=="pubchem":
        item=molecule(pin,integer(term))
        rows=[item] if item and not offset else []
        total=int(bool(item))
    else:
        rows=activity(pin,kind,integer(term),limit+1,offset)
    more=len(rows)>limit if total is None else offset+len(rows)<total
    if total is None and not more and (rows or not offset):
        total=offset+len(rows)
    return dict(kind=kind,term=term,rows=rows[:limit],total=total,offset=offset,has_more=more,
                limit=limit,generation=pin.g["id"],version=pin.g["revision"][:12],
                revision=pin.g["revision"],source_label=pin.data["label"],
                example=bool(pin.data.get("example")))


class PageWriter(ExportJobs):
    """Reuse the shipped SQL/XLSX writers without a second task database."""
    def __init__(self,folder,page):
        self.root=native(folder)
        self.page=page
        self.page_fields=list(dict.fromkeys(k for row in page["rows"] for k in row if k!="record_json"))
        credit=ATTRIBUTION[KINDS[page["kind"]]]
        if page["example"]:
            credit="Synthetic example · for demonstration only"
        elif page["kind"]=="names" and page["source_label"].startswith("PubChem"):
            credit="PubChem · NCBI · source synonym claims"
        self.metadata_fields=dict(_version=page["revision"],_example=page["example"],
                                  _credit=credit,_dataset=page["source_label"],_software=VERSION,
                                  _offset=page["offset"],_notices=NOTICES)
        self.page_fields+=list(self.metadata_fields)
        self.reserve=lambda n:dict(used_upper_bytes=0,limit_bytes=128*MIB,peak_headroom_factor=2)

    def _rows(self,job):
        for r in self.page["rows"]:
            row={**r,**self.metadata_fields}
            yield self.page["kind"],row
            job["records"]+=1

    def render(self,fmt):
        job=dict(format=fmt,records=0)
        path=self.root/("records."+fmt)
        if fmt=="csv":
            stream=io.StringIO(newline="")
            rows=[r for kind,r in self._rows(job)]
            fields=list(dict.fromkeys(k for row in rows for k in row))
            writer=csv.DictWriter(stream,fields,lineterminator="\r\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({k:protect(v) for k,v in row.items()})
            data=stream.getvalue().encode("utf-8-sig")
            if len(list(csv.DictReader(io.StringIO(data.decode("utf-8-sig")))))!=len(rows):
                raise Fault("export")
            return data
        if fmt not in ("sql","xlsx"):
            raise Fault("invalid_request")
        getattr(self,"_write_"+fmt)(job,path)
        self._verify(job,path)
        if job["records"]!=len(self.page["rows"]) or path.stat().st_size>64*MIB:
            raise Fault("export")
        return path.read_bytes()


def protect(value):
    if isinstance(value,str) and (value.lstrip().startswith(("=","+","-","@")) or
                                  value.startswith(("\t","\r","\n"))):
        return "'"+value
    return safe_cell(value)


def readback(data,fmt):
    if fmt=="sql":
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(data.decode())
            return [json.loads(r[0]) for r in db.execute("SELECT record_json FROM catalog_records")]
    if fmt=="xlsx":
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(data),read_only=True)
        try:
            return [json.loads(row[-1]) for row in list(book.active.values)[1:]]
        finally:
            book.close()
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


class Queries:
    def __init__(self,service):
        self.service=service
        self.cache=OrderedDict()
        self.lock=threading.RLock()
        self.slots=threading.BoundedSemaphore(2)

    def reset(self):
        with self.lock:
            self.cache.clear()

    def query(self,key,args):
        return self._page(key,args)[0]

    def _page(self,key,args):
        if not key:
            raise Fault("version_conflict")
        if not self.slots.acquire(timeout=2):
            raise Fault("busy")
        try:
            start=time.monotonic()
            kind,term,limit,offset=parse_args(args)
            pin=Pin(self.service,key,KINDS[kind],args.get("generation"))
            identity_key=(key,pin.g["id"],kind,term,limit,offset)
            with self.lock:
                old=self.cache.get(identity_key)
                if old:
                    self.cache.move_to_end(identity_key)
            if old:
                encoded,seen=old
                pin.seen=dict(seen)
                data=json.loads(encoded)
                try:
                    pin.ensure()
                except Fault:
                    with self.lock:
                        self.cache.pop(identity_key,None)
                    raise
            else:
                data=_execute(pin,kind,term,limit,offset)
                pin.ensure()
                # Preserve native column order and isolate future reads from
                # mutable rows returned to callers. Keep only the UTF-8 bytes.
                encoded=json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
                size=len(encoded)
                if size>8*MIB:
                    raise Fault("invalid_request","返回内容过大，请减少每页行数。")
                if size<=512*1024:
                    with self.lock:
                        self.cache[identity_key]=(encoded,tuple(pin.seen.items()))
                        while len(self.cache)>32:
                            self.cache.popitem(last=False)
            return dict(data,cached=bool(old),elapsed_ms=round((time.monotonic()-start)*1000,1)),pin
        finally:
            self.slots.release()

    def export(self,key,args,fmt):
        if not args.get("generation"):
            raise Fault("version_conflict","请先查询再导出。")
        result,pin=self._page(key,args)
        if not result["rows"]:
            raise Fault("missing","当前页没有记录。")
        check_room(self.service.home,64*MIB,64*MIB)
        with tempfile.TemporaryDirectory(dir=self.service.home,prefix=".export-") as folder:
            content=PageWriter(Path(folder),result).render(fmt)
            pin.ensure()
            return content

    def document(self,key,item):
        if not key or key!=self.service.store.selected():
            raise Fault("version_conflict")
        pin=Pin(self.service,key,"documents",None)
        doc=next((row for row in pin.data["items"] if row["id"]==item and row["kind"]=="pdf"),None)
        if not doc:
            raise Fault("missing")
        path=pin.file(member(pin.root,doc["path"]))
        if path.stat().st_size>128*MIB:
            raise Fault("invalid_request","PDF 过大，请直接从个人资料库打开。")
        content=path.read_bytes()
        pin.ensure()
        if not content.startswith(b"%PDF-"):
            raise Fault("source_invalid")
        return content

    def sdf(self,key,args):
        if not key or key!=self.service.store.selected() or not args.get("generation"):
            raise Fault("version_conflict")
        pin=Pin(self.service,key,"pubchem",args["generation"])
        result=molecule(pin,integer(args["term"]),raw=True)
        pin.ensure()
        if not result:
            raise Fault("missing")
        return result

    def acceptance(self,key,*,snapshot=None,cancel=lambda:None):
        """Read a bounded page from each enabled reader, then verify exported bytes.

        No hard-coded species, name or CID is a prerequisite for a user's backup.
        Fixed reference lookups are exercised separately on the hosted fixture.
        """
        from catalogue_v2 import Snapshot
        snap=snapshot if snapshot is not None else Snapshot(self.service,key,cancel=cancel)
        if snap.key!=key:
            raise Fault("version_conflict")
        checks=[]
        for kind,(fields,formats) in READBACK.items():
            component=KINDS[kind]
            if component not in snap.pins:
                continue
            cancel()
            try:
                term=probe_term(snap,kind)
                args=dict(kind=kind,term=term,generation=snap.ids[component],limit=5)
                page=self.query(key,args)
                rows=page["rows"]
                if not rows:
                    raise Fault("lookup_mismatch" if term else "no_probe")
                if kind=="names" and not any(str(row["synonym"]).casefold()==term.casefold() for row in rows):
                    raise Fault("lookup_mismatch")
                if kind in ("cid","pubchem") and not all(str(row[fields[0]])==term for row in rows):
                    raise Fault("lookup_mismatch")
                if any(row.get(fields[0]) in (None,"") for row in rows):
                    raise Fault("lookup_mismatch")
                for fmt in formats:
                    cancel()
                    restored=readback(self.export(key,args,fmt),fmt)
                    if len(restored)!=len(rows):
                        raise Fault("export")
                    for original,copy in zip(rows,restored):
                        for field in fields:
                            value=original[field]
                            if fmt=="csv":
                                value=protect(value)
                                value="" if value is None else str(value)
                            if field not in copy or copy[field]!=value:
                                raise Fault("export")
                checks.append(dict(kind=kind,ok=True,formats=formats,rows=len(rows),version=page["version"]))
            except Exception as exc:
                cancel()
                checks.append(dict(kind=kind,ok=False,error=classify(exc).public()))
        snap.ensure()
        return dict(checks=checks,passed=bool(checks) and all(x["ok"] for x in checks),
                    example=snap.example,full_library_accepted=False)


# Read back public identifiers without copying them to task history or receipts.
READBACK={
    "species":(("taxon_id","scientific_name"),("xlsx","sql")),
    "names":(("cid","synonym"),("csv",)),
    "ecotox":(("result_id","test_id"),("csv",)),
    "reactome":(("pathway_id",),("csv",)),
    "goa":(("assertion_key",),("csv",)),
    "cid":(("CID","AID"),("csv",)),
    "pubchem":(("cid",),("csv",)),
}


def probe_term(snap,kind):
    """Choose an actual query key from a pinned, addressable part of this generation."""
    if kind not in ("pubchem","names","cid"):
        return ""
    from catalogue_v2 import parquet
    component=KINDS[kind]
    info=snap.pins[component].data
    marker={"names":"/index/bucket=","pubchem":"/properties/","cid":"/activities/cid_bucket="}[kind]
    if kind=="names":
        sql="""SELECT synonym FROM read_parquet(?,hive_partitioning=false)
               WHERE length(synonym) BETWEEN 1 AND 512 AND synonym=trim(synonym) LIMIT 1"""
    else:
        sql="""SELECT try_cast(cid AS BIGINT) FROM read_parquet(?,hive_partitioning=false)
               WHERE try_cast(cid AS BIGINT) BETWEEN 1 AND 999999999999 LIMIT 1"""
    with parquet() as db:
        for rel in sorted(info["files"]):
            if marker not in "/"+rel or not rel.endswith(".parquet"):
                continue
            path=snap.path(component,rel)
            row=db.execute(sql,[str(path)]).fetchone()
            if row and row[0] and str(row[0]).strip()==str(row[0]) and "\0" not in str(row[0]):
                return str(row[0])
    raise Fault("no_probe")
