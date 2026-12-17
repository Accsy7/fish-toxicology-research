"""A snapshot of verified, active generations. No paths or SQL accepted from the UI."""
from collections import defaultdict
from contextlib import closing, contextmanager
from copy import copy
import base64
import datetime
import decimal
import gzip
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import sqlite3
import time
import threading
import zlib

from assets_v2 import member, signature
from diagnostics import Fault
from library_v2 import scoped
from queries_v2 import Pin, rdonly
from store_v2 import identity, pack, safe


TITLES={
    "taxa":"物种与实验体系","sources":"研究文献","chemicals":"化合物","chemical_identifiers":"物质标识",
    "chemical_categories":"化学家族","chemical_category_memberships":"家族成员",
    "observations":"实验与性质","identifiers":"原始记录标识","genes":"基因","proteins":"蛋白质",
    "pathways":"通路","pathway_members":"通路成员","pathway_member_links":"通路成员对应关系",
    "mechanism_evidence":"机制证据","assertions":"功能注释","existence":"存在证据",
    "pathway_directory":"通路目录","pathway_hierarchy":"上下级关系","result":"试验结果","test":"试验",
    "chemical":"化学品","paper":"参考文献","species":"物种","records":"记录","entities":"实体",
    "activities":"活性记录","assays":"测定目录","revoked":"撤销清单","synonyms":"同义词",
    "molecules":"分子属性","endpoints":"效应指标","sequences":"序列","documents":"文档",
    "kegg_rows":"KEGG 原始行","passages":"文档片段","toxicity":"毒性","properties":"理化性质","environment":"环境行为",
    "gene_annotations":"基因注释","protein_annotations":"蛋白质注释","molecular_records":"分子原始记录",
    "pathway_source_members":"通路来源成员","pathway_graphs":"参考通路图","DSSToxCCDdump":"DSSTox 物质",
    "molecule_locators":"结构定位索引","bioactivity":"生物活性","annotations":"注释","pathway_annotations":"通路注释"
}
DOMAIN=("toxicity","properties","environment","bioactivity")
LABELS={"base":"基础库","names":"PubChem 同义词","documents":"原件","pathways":"Reactome / GOA",
        "bioassay":"BioAssay","pubchem":"PubChem","ecotox":"EPA ECOTOX","archive":"归档",
        "personal":"个人文档","supplement":"其他来源"}
ID_FIELDS=("record_id","observation_id","taxon_id","ncbi_taxid","chemical_id","source_id","cid","aid",
           "gene_id","protein_id","pathway_id","entity_id","id","test_id","result_id","document_id")
NAME_FIELDS=("scientific_name","common_name","name","name_zh","chemical_name","preferred_name","label","synonym","chemical","title",
             "species","formula","molecular_formula","smiles","inchikey","dtxsid","source_url","reference","external_id",
             "symbol","bioassay name","activity name","activity outcome","property_name","endpoint","key","term","text","passage","description")
MAX_RECORD=16*1024*1024


def search_fields(columns):
    """Describe the same fields used by keyword search, including fallback schemas."""
    lookup={k.lower():k for k in columns}
    fields=[lookup[k] for k in dict.fromkeys(NAME_FIELDS+ID_FIELDS) if k in lookup]
    fields.extend(k for k in columns if k not in fields and re.search(
        r"cas|identifier|taxon|accession|doi|^sid$|gene|subject|object|provider|author|abstract|family|evidence",k,re.I))
    return fields or columns[:16]


def ident(s):
    return '"'+s.replace('"','""')+'"'


def portable(value):
    if isinstance(value,bytes):
        return {"_base64":base64.b64encode(value).decode("ascii")}
    if isinstance(value,(datetime.date,datetime.time,datetime.timedelta,decimal.Decimal)):
        return str(value)
    if isinstance(value,float) and not math.isfinite(value):
        return str(value)
    if isinstance(value,list):
        return [portable(v) for v in value]
    if isinstance(value,dict):
        return {str(k):portable(v) for k,v in value.items()}
    return value


def unpack_record(fields,values):
    record={k:portable(v) for k,v in zip(fields,values)}
    # Preserve the stored bytes on malformed/unknown compressed rows.
    if "raw_zlib" in fields:
        data=values[fields.index("raw_zlib")]
        if isinstance(data,bytes):
            try:
                decoder=zlib.decompressobj()
                raw=decoder.decompress(data,MAX_RECORD)
                if decoder.eof and not decoder.unused_data:
                    record["original_record"]=json.loads(raw)
                    record.pop("raw_zlib")
            except (ValueError,UnicodeError,zlib.error,RecursionError):
                pass
    return record


def virtual_name(component,rel):
    p=PurePosixPath(rel)
    if component=="names" and "/index/bucket=" in "/"+rel:
        return "synonyms"
    if component=="pubchem":
        return "molecule_locators" if "locators" in p.parts else "molecules"
    if component in ("bioassay","legacy-activity-source") and "activities" in p.parts:
        return "activities"
    if component in ("base","legacy-originals") and "sdf" in p.parts:
        return "molecules"
    return p.stem


def read_active(service,key,*,receipts=False):
    """One read transaction for the selection, all versions and optional bindings."""
    with service.store.connection() as db:
        db.execute("BEGIN")
        library=db.execute("""SELECT l.* FROM library l JOIN settings s ON l.id=s.value
                             WHERE s.key='selected' AND l.id=?""",(key,)).fetchone()
        if not key or library is None:
            raise Fault("version_conflict")
        ids=dict(db.execute("SELECT component,generation FROM current WHERE library=? ORDER BY component",(key,)))
        rows={}
        if receipts:
            rows={row["component"]:dict(row) for row in db.execute("""
                SELECT g.* FROM current c JOIN generation g
                  ON c.generation=g.id AND g.component=c.component AND g.library=c.library
                WHERE c.library=?""",(key,))}
            if rows.keys()!=ids.keys():
                raise Fault("damaged_state","资料库版本登记不完整。")
    return signature([key,ids]),ids,dict(library),rows


def stamp(service,key):
    return read_active(service,key)[:2]


def request_int(value,low,high):
    if type(value) is not int or not low<=value<=high:
        raise Fault("invalid_request")
    return value


def request_text(text,maximum=512):
    if not isinstance(text,str) or len(text)>maximum or "\x00" in text:
        raise Fault("invalid_request")
    return text.strip()


@contextmanager
def parquet():
    import duckdb
    with duckdb.connect(config={"threads":2,"memory_limit":"512MB","autoinstall_known_extensions":False,
                               "autoload_known_extensions":False,"temp_directory":""}) as db:
        db.execute("SET preserve_insertion_order=true")
        yield db


class Snapshot:
    def __init__(self,service,key,expected=None,cancel=lambda:None):
        self.service=service
        self.key=key
        self.cancel=cancel
        self.token,self.ids,self.lib,rows=read_active(service,key,receipts=True)
        if expected is not None and self.token!=expected:
            raise Fault("version_conflict","资料库或版本已变化，请刷新后重选。")
        self.root=scoped(service,self.lib)
        self.pins={}
        for component,expected_id in self.ids.items():
            self.cancel()
            self.pins[component]=Pin(service,key,component,expected_id,active=(self.root,rows[component]))
        self.file_generation=None
        self.example=self.lib["mode"]=="example"
        self.tables={}
        self._catalogued=False

    def file_view(self,generation):
        """Isolate a historical file selection without switching query versions."""
        if self.file_generation==generation:
            return self
        store=self.service.store
        row=store.get("generation",request_text(generation,80))
        if row["library"]!=self.key or store.registration(row["id"])!="enabled":
            raise Fault("version_conflict","该副本的管理入口已停用或移除。")
        view=copy(self)
        component=row["component"]
        view.file_generation=generation
        view.pins={component:Pin(self.service,self.key,component,generation,active=(self.root,row))}
        return view

    def ensure(self):
        self.cancel()
        if self.file_generation and self.service.store.registration(self.file_generation)!="enabled":
            raise Fault("version_conflict","副本登记状态已改变，请重新选择。")
        # The stamp covers every active component in a single transaction.
        for pin in self.pins.values():
            for path,expected in pin.seen.items():
                self.cancel()
                if identity(path)!=expected:
                    raise Fault("source_changed",path.name)
        if stamp(self.service,self.key)[0]!=self.token or scoped(self.service,self.lib)!=self.root:
            raise Fault("version_conflict")

    def path(self,component,rel):
        self.cancel()
        pin=self.pins[component]
        path=member(self.root,rel)
        if path in pin.seen:
            if identity(path)!=pin.seen[path]:
                raise Fault("source_changed",path.name)
            return path
        return pin.file(path,self.cancel)

    def files(self,selected=None):
        # Multiple components may share a source. Never choose a digest by
        # enumeration order if those components disagree about the bytes.
        seen={}
        for component,pin in self.pins.items():
            if selected is not None and component not in selected:
                continue
            for rel,sha in pin.data["files"].items():
                self.cancel()
                if rel in seen:
                    if seen[rel]!=sha:
                        raise Fault("hash_mismatch","同一文件在不同组件中的登记不一致。")
                    continue
                seen[rel]=sha
                yield component,rel,sha

    def add(self,component,rel,table,engine,columns,types,pk,**extra):
        names=[str(c) for c in columns]
        if not names or len(names)>2048:
            raise Fault("bad_index","字段清单无效。")
        token=signature([component,rel[0],table,extra.get("domain")])[:24]
        title=TITLES.get(extra.get("domain") or table,table.replace("_"," "))
        self.tables[token]=dict(id=token,component=component,name=table,title=title,engine=engine,
            columns=names,types=types,primary=pk,paths=rel,**extra)

    def discover(self,*,refresh=False):
        if refresh:
            self.tables={}
            self._catalogued=False
        if self._catalogued:
            return self.tables
        cached=getattr(self.service,"table_cache",None)
        if not refresh and cached and cached[0]==self.token:
            # Cached descriptors contain no data rows. stream() pins the actual files again.
            self.tables=cached[1]
            self._catalogued=True
            return self.tables
        groups=defaultdict(list)
        for component,rel,_ in self.files():
            if component=="archive":
                continue
            path=PurePosixPath(rel)
            if path.suffix.lower()==".parquet":
                groups[(component,virtual_name(component,rel))].append(rel)
            elif path.suffix.lower() in (".sqlite3",".sqlite",".db"):
                with closing(rdonly(self.path(component,rel))) as db:
                    tables=db.execute("PRAGMA table_list").fetchall()
                    for item in sorted(tables,key=lambda r:r["name"]):
                        name=item["name"]
                        if component=="personal" and name.startswith("_personal_"):
                            continue
                        if item["schema"]!="main" or item["type"]!="table" or name.startswith("sqlite_"):
                            continue
                        cols=db.execute("PRAGMA table_info("+ident(name)+")").fetchall()
                        fields=[x["name"] for x in cols]
                        types=[x["type"] for x in cols]
                        pk=[x["name"] for x in sorted(cols,key=lambda x:x["pk"]) if x["pk"]]
                        args=(component,[rel],name,"sqlite",fields,types,pk)
                        self.add(*args,derived=rel.endswith("/network-data/graph.sqlite3"),sql=db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name=?",(name,)).fetchone()[0])
                        if name=="observations" and "domain" in fields:
                            for domain in DOMAIN:
                                self.add(*args,domain=domain,derived=True)
                            if "property_name" in fields:
                                self.add(component,[rel],"endpoints","sqlite",["domain","property_name","records"],
                                         ["TEXT","TEXT","INTEGER"],["domain","property_name"],derived=True)
        for (component,name),paths in sorted(groups.items()):
            # The physical order of the parts is fixed for paging and export.
            paths.sort()
            with parquet() as db:
                result=db.execute("SELECT * FROM read_parquet(?,hive_partitioning=false) LIMIT 0",
                                  [str(self.path(component,paths[0]))])
                self.add(component,paths,name,"parquet",[x[0] for x in result.description],
                         [str(x[1]) for x in result.description],[])
        self.ensure()
        self.service.table_cache=(self.token,self.tables)
        self._catalogued=True
        return self.tables

    def info(self):
        from profiles_v2 import comparison_key
        from reader_links_v2 import sections
        result=[]
        for t in self.discover().values():
            out={k:v for k,v in t.items() if k not in ("paths","sql")}
            out.update(source=PurePosixPath(t["paths"][0]).name,parts=len(t["paths"]),compare=comparison_key(t),
                       search_fields=search_fields(t["columns"]))
            if t["component"]=="base" and t["name"]=="entities" and t["paths"][0].endswith("/network-data/graph.sqlite3"):
                from network_v2 import ATLAS_FILES
                parent=PurePosixPath(t["paths"][0]).parent
                complete=all(str(parent/n) in self.pins["base"].data["files"] for n in ATLAS_FILES)
                out.update(indexed=True,title="Network · 关系索引",complete=complete)
            if t["name"] in ("chemicals","pathways","genes","proteins") and not t.get("derived"):
                out["links"]={section:target["id"] for section,target in sections(self,t).items()}
            result.append(out)
        self.ensure()
        from legacy_v2 import GROUPS
        names={**LABELS,**{"legacy-"+k:v for k,v in GROUPS.items()}}
        return dict(token=self.token,example=self.example,tables=result,
                    components=[dict(key=k,label=names.get(k,k),revision=p.g["revision"],
                                     count=len(p.data["files"])) for k,p in self.pins.items()])

    def table(self,key):
        t=self.discover().get(request_text(key,40))
        if not t:
            raise Fault("missing","当前版本没有这份资料，请检查组件。")
        return t

    def select(self,t,params,*,summary=False,links=None):
        columns=t["columns"]
        sql=[]
        values=[]
        if "domain" in t:
            sql.append('"domain"=?')
            values.append(t["domain"])
        term=request_text(params.get("term",""))
        if term:
            fields=search_fields(columns)
            choices=["instr(lower(CAST("+ident(k)+" AS VARCHAR)),lower(?))>0" for k in fields]
            values.extend([term]*len(fields))
            if t["engine"]=="sqlite" and t["name"] in ("chemicals","observations"):
                from profiles_v2 import related
                key,index=(("chemical_id","chemical_identifiers") if t["name"]=="chemicals" else ("record_id","identifiers"))
                if key in columns and related(self,t,index,[key,"namespace","identifier"]):
                    choices.append(ident(key)+" IN (SELECT "+ident(key)+" FROM "+ident(index)+" WHERE identifier=?)")
                    values.append(term)
            sql.append("("+" OR ".join(choices)+")")
        filters=params.get("filters",[])
        if not isinstance(filters,list) or len(filters)>12:
            raise Fault("invalid_request")
        for item in filters:
            if not isinstance(item,dict) or item.get("field") not in columns:
                raise Fault("invalid_request","请选择当前表中的字段。")
            field=ident(item["field"])
            op=item.get("op","eq")
            value=request_text(item.get("value",""),1024)
            if op=="empty":
                sql.append("("+field+" IS NULL OR CAST("+field+" AS VARCHAR)='')")
            elif op=="stage" and item["field"]=="exposure_conditions" and t["engine"]=="sqlite" and value:
                sql.append("(CASE WHEN json_valid("+field+") THEN json_extract("+field+",'$.life_stage') END)=?")
                values.append(value)
            elif op in ("eq","contains","prefix") and value:
                if op=="eq":
                    sql.append(field+"=?")
                    values.append(value)
                else:
                    sql.append("instr(lower(CAST("+field+" AS VARCHAR)),lower(?))"+("=1" if op=="prefix" else ">0"))
                    values.append(value)
            elif op in ("ge","le") and value:
                if not re.match(r"^(INT|U?BIG|DOUBLE|FLOAT|REAL|SMALL|DECIMAL|NUMERIC|HUGE|TINY)",t["types"][columns.index(item["field"])],re.I):
                    raise Fault("invalid_request","范围筛选只接受声明为数值的字段，原文浓度保持不变。")
                try:
                    number=float(value)
                except ValueError:
                    number=float("nan")
                if not math.isfinite(number):
                    raise Fault("invalid_request","请输入有限数值。")
                sql.append(field+(">=" if op=="ge" else "<=")+"?")
                values.append(number)
            else:
                raise Fault("invalid_request","过滤条件不完整。")
        if "facets" in params:
            if t["engine"]!="sqlite":
                raise Fault("invalid_request","当前来源不支持此类跨表筛选。")
            if links is None:
                from research_v2 import Relations
                links=Relations(self,t)
            conditions,extra=links.conditions(params["facets"])
            sql.extend(conditions)
            values.extend(extra)
        sort=params.get("sort","")
        if sort and sort not in columns:
            raise Fault("invalid_request")
        order=[ident(sort)+(" DESC" if params.get("desc") is True else " ASC")] if sort else []
        if order or not summary or params.get("filters") or params.get("term"):
            order.extend(ident(k) for k in t["primary"] if k!=sort)
        if sort and t["engine"]=="sqlite" and not t["primary"]:
            # Ordinary tables without a declared key still have a stable
            # row identifier within the pinned database.
            names={name.casefold() for name in columns}
            for alias in ("_rowid_","rowid","oid"):
                if alias not in names:
                    order.append(alias)
                    break
        clause=" WHERE "+" AND ".join(sql) if sql else ""
        return clause,values,(" ORDER BY "+",".join(order)) if order else ""

    def verified_parts(self,t,parts):
        """Open the verification cache once for a batch, never trust it by name."""
        pin=self.pins[t["component"]]
        result=[]
        with self.service.store.connection() as db:
            for rel in parts:
                self.cancel()
                path=member(self.root,rel)
                stamp_now=identity(path)
                if path in pin.seen:
                    if pin.seen[path]!=stamp_now:
                        raise Fault("source_changed",path.name)
                else:
                    digest=pin.data["files"].get(rel)
                    cached=db.execute("SELECT sha FROM verified WHERE path=? AND identity=?",
                                      (str(path),stamp_now)).fetchone()
                    actual=cached[0] if cached else pin.store.hash(path,self.cancel)
                    if not digest or digest!=actual:
                        raise Fault("hash_mismatch",path.name)
                    if not cached and identity(path)!=stamp_now:
                        raise Fault("source_changed",path.name)
                    pin.seen[path]=stamp_now
                result.append(str(path))
        return result

    def partition_rows(self,db,t,clause,values,order,limit,offset,sorted_query):
        # A projection-only page should not open every file in a multi-TB
        # collection. A global sort, by contrast, must consider every part.
        parts=t["paths"]
        pos=0
        remaining=limit
        width=len(parts) if sorted_query else (1 if limit is not None else 64)
        # Batches differ between a short page and a streaming export. Preserve
        # the pinned input order, including ties in a parallel top-N sort.
        db.execute("SET preserve_insertion_order=true")
        if sorted_query:
            order+=",row_number() OVER ()"
        source=" FROM read_parquet(?,union_by_name=true,hive_partitioning=false)"
        while pos<len(parts):
            paths=self.verified_parts(t,parts[pos:pos+width])
            pos+=len(paths)
            width=min(64,width*4)
            args=[paths,*values]
            if offset and not sorted_query and pos<len(parts):
                count=db.execute("SELECT count(*)"+source+clause,args).fetchone()[0]
                self.cancel()
                if count<=offset:
                    offset-=count
                    continue
            sql="SELECT *"+source+clause+order
            if remaining is not None:
                sql+=" LIMIT ? OFFSET ?"
                args.extend((remaining,offset))
            cursor=db.execute(sql,args)
            offset=0
            fields=[d[0] for d in cursor.description]
            while True:
                self.cancel()
                batch=cursor.fetchmany(256)
                if not batch:
                    break
                for row in batch:
                    yield unpack_record(fields,row)
                    if remaining is not None:
                        remaining-=1
                        if not remaining:
                            return

    @staticmethod
    def source(t):
        if t.get("derived") and t["name"]=="endpoints":
            return "(SELECT domain,property_name,count(*) AS records FROM observations GROUP BY domain,property_name)"
        return ident(t["name"])

    @contextmanager
    def stream(self,t,params,limit=None,offset=0):
        links=None
        if "facets" in params:
            from research_v2 import Relations
            links=Relations(self,t)
        clause,values,order=self.select(t,params,summary=limit is None,links=links)
        engine=t["engine"]
        part=t["paths"]
        if engine=="sqlite":
            source=self.source(t)
            handle=links.open() if links else closing(rdonly(self.path(t["component"],part[0])))
        else:
            with parquet() as db:
                # The driver can hold control throughout a sort or a no-match
                # scan. Interrupt that call too, not just the next result page.
                finished=threading.Event()
                def abort():
                    while not finished.wait(.12):
                        try:
                            self.cancel()
                        except Fault:
                            db.interrupt()
                            return
                watcher=threading.Thread(target=abort,daemon=True)
                watcher.start()
                try:
                    yield self.partition_rows(db,t,clause,values,order,limit,offset,bool(params.get("sort")))
                except Exception:
                    self.cancel()
                    raise
                finally:
                    finished.set()
                    watcher.join()
            return
        query="SELECT * FROM "+source+clause+order
        if limit is not None:
            query+=" LIMIT ? OFFSET ?"
            values.extend((limit,offset))
        with self.sqlite_rows(handle,query,values) as rows:
            yield rows

    @contextmanager
    def sqlite_rows(self,handle,query,values):
        with handle as db:
            stopped=[]
            def check():
                try:
                    self.cancel()
                except Fault as exc:
                    stopped.append(exc)
                    return 1
                return 0
            db.set_progress_handler(check,20000)
            try:
                cursor=db.execute(query,values)
                fields=[d[0] for d in cursor.description]
                def iterator():
                    while True:
                        self.cancel()
                        batch=cursor.fetchmany(256)
                        if not batch:
                            break
                        for row in batch:
                            yield unpack_record(fields,row)
                yield iterator()
            except sqlite3.OperationalError:
                if stopped:
                    raise stopped[0]
                raise

    def query(self,params):
        t=self.table(params.get("table"))
        n=request_int(params.get("limit",25),1,200)
        begin=request_int(params.get("offset",0),0,10**12)
        start=time.monotonic()
        with self.stream(t,params,n+1,begin) as it:
            rows=[]
            size=0
            for row in it:
                size+=len(pack(row).encode())
                if size>24*1024**2:
                    raise Fault("invalid_request","本页记录过大，请减小每页条数或使用完整导出。")
                rows.append(row)
        extra={}
        if params.get("with_total") is True:
            from research_v2 import row_count
            extra["total"]=(begin+len(rows) if len(rows)<=n and (rows or not begin)
                            else row_count(self,t,params))
        self.ensure()
        return dict(rows=rows[:n],more=len(rows)>n,offset=begin,limit=n,token=self.token,**extra,
                    version=self.pins[t["component"]].g["revision"][:12],example=self.example,
                    elapsed_ms=round((time.monotonic()-start)*1000,1))

    def file_selection_key(self):
        return signature(["file-selection-by-path-v1",self.token,self.file_generation])

    def inventory(self,params):
        term=request_text(params.get("term","")).lower()
        status=params.get("status","")
        order=params.get("sort","path")
        minimum=request_int(params.get("minimum",0),0,10**16)
        maximum=request_int(params.get("maximum",10**16),0,10**16)
        limit=request_int(params.get("limit",25),1,100)
        begin=request_int(params.get("offset",0),0,10**10)
        if order not in ("path","component","size","status") or status not in ("","present","missing","changed","verified"):
            raise Fault("invalid_request")
        result=[]
        view=self.file_view(params.get("generation"))
        # Positions belong to the entire immutable selection, not a filtered
        # page. The same canonical order is used when reading the ZIP request.
        files=sorted(view.files(),key=lambda row:row[1])
        reverse=params.get("desc") is True
        page_only=(params.get("page_only") is True and order in ("path","component")
                   and not status and not minimum and maximum==10**16)
        # Paths and component names come from the pinned receipt. Resolve only
        # visible paths on ordinary pages. Never cache sizes or on-disk status
        # across requests, even if the selection and library token are stable.
        def matches():
            for number,(component,rel,sha) in enumerate(files):
                self.cancel()
                if params.get("databases") is True and not rel.lower().endswith((".sqlite3",".sqlite",".db")):
                    continue
                if term in rel.lower() and (not params.get("component") or component==params["component"]):
                    yield number,component,rel,sha
        rows=matches()
        if page_only:
            rows=list(rows)
            total=len(rows)
            if order=="component":
                rows.sort(key=lambda r:(r[1],r[2]),reverse=reverse)
            elif reverse:
                rows.reverse()
            rows=rows[begin:begin+limit]
        with self.service.store.connection() as con:
            for number,component,rel,sha in rows:
                self.cancel()
                path=member(self.root,rel)
                size=0
                state="missing"
                if path.is_file():
                    size=path.stat().st_size
                    cached=con.execute("SELECT identity,sha FROM verified WHERE path=?",(str(path),)).fetchone()
                    state="present"
                    if cached:
                        state="verified" if cached[0]==identity(path) and cached[1]==sha else "changed"
                if (status and status!=state) or not minimum<=size<=maximum:
                    continue
                result.append(dict(component=component,path=rel,location=str(path),size=size,status=state,sha=sha,number=number))
        if not page_only:
            total=len(result)
            result.sort(key=lambda r:(r[order],r["path"]),reverse=reverse)
        items=result if page_only else result[begin:begin+limit]
        view.ensure()
        return dict(items=items,offset=begin,limit=limit,total=total,
                    bytes=sum(x["size"] for x in result) if len(result)==total else None,
                    page_bytes=sum(x["size"] for x in items),
                    token=self.token,selection_key=view.file_selection_key())
