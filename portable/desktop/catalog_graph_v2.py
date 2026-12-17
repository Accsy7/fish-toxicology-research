"""The catalog canvas of the original browser, bound to one verified desktop snapshot.

Only data files registered to that snapshot are read. Overview sampling is separate
from the full observation adjacency reader and does not materialize an entire library.
"""
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import PurePosixPath
import json
import struct

from catalogue_v2 import DOMAIN, ident, rdonly, request_int, request_text
from diagnostics import Fault
from network_v2 import GRAPH_KINDS, words, extra_ids
from store_v2 import pack


MODULES={
    "identity":("身份与结构","来源身份","按来源编号核对身份。不同来源、盐型和制剂可能重叠。"),
    "chemical":("观测内物质","来源标识","保留观测索引中的来源编号及命名空间。"),
    "observation":("来源观测","条记录","按毒性、理化性质、环境与体内过程、生物作用分层。"),
    "endpoint":("测量指标","个指标","按记录索引区分指标。名称相同不代表实验等价。"),
    "species":("观测内物种","来源表述","保留原始物种名称，单独显示与目录的精确名称对应。"),
    "taxa":("物种目录","目录条目","一个外部分类编号可能有多条来源记录。"),
    "gene":("基因","目录条目","按目录编号与物种查看原始记录。"),
    "protein":("蛋白","目录条目","来源交叉引用与已核实的对应关系分开处理。"),
    "pathway":("通路与成员","条通路","成员注释保留来源编号，不表示因果作用。"),
    "assay":("BioAssay 测定","条测定","测定体系物种与靶点物种分开处理。"),
    "activity":("BioAssay 活性结果","条结果","活性行按测定和原始编号定位。"),
    "source":("原始记录与来源","条目录记录","按来源编号、文件、行号或网址追溯。"),
}
RELATIONS={
    "observation-chemical":"记录标识的物质","observation-species":"记录中的物种",
    "observation-endpoint":"测量指标","source":"来源定位","gene-taxon":"基因物种归属",
    "protein-taxon":"蛋白物种归属","pathway-gene":"通路成员注释",
    "pathway-protein":"通路成员注释","protein-gene":"同一分类编号的来源对应",
    "activity-assay":"结果所属测定","activity-cid":"结果中的 CID",
    "exact-id":"来源标识一致","exact-species":"学名精确对应",
    "observation-taxa":"记录中的物种目录编号","observation-identity":"来源物质标识对应",
}
DIRECT={
    "identity":("chemicals","chemical_id",("name","preferred_name","cas","name_zh","source_id")),
    "observation":("observations","record_id",("property_name","reference","provider")),
    "taxa":("taxa","taxon_id",("scientific_name","common_name","ncbi_taxid")),
    "gene":("genes","gene_id",("symbol","name","gene_label")),
    "protein":("proteins","protein_id",("name","accession","gene_label")),
    "pathway":("pathways","pathway_id",("name","label")),
    "source":("sources","source_id",("title","name","provider")),
    "assay":("assays","aid",("BioAssay Name","title","name")),
}
COLUMNS=("record_id","provider","domain","property_name","value","value_text","unit",
         "temperature_c","species","support_type","review_status","source_url","asset_path","source_row","doi",
         "reference","exposure_conditions","source_id","chemical_id","taxon_id","name",
         "scientific_name","common_name","ncbi_taxid","protein_id","gene_id","pathway_id",
         "symbol","gene_label","sequence_length","description","external_member_id","source_asset_id",
         "entity_id","entity_type","accession","title","label","preferred_name","name_zh","cas",
         "cid","dtxsid","formula","molecular_weight","source_version","publication_year","aid","sid")
INDEX_KINDS=GRAPH_KINDS[:3]
MISSING=0xffffffff


class CatalogGraph:
    def __init__(self,snap):
        self.snap=snap
        self.tables=list(snap.discover().values())
        self.nodes={}
        self.edges={}
        self.notes=[]
        self.direct={}
        for kind,(name,key,_) in DIRECT.items():
            t=self.table(name,key)
            if t:
                self.direct[kind]=(t,key)
        self.index=next((t for t in self.tables if t["component"]=="base" and
            t["paths"][0].endswith("/network-data/graph.sqlite3") and t["name"]=="entities"
            and {"node_id","kind","entity_key","label"}<=set(t["columns"])),None)
        self.folder=str(PurePosixPath(self.index["paths"][0]).parent) if self.index else ""
        self.files=snap.pins["base"].data["files"] if "base" in snap.pins else {}
        self.indexed=bool(self.index and all(self.folder+"/"+name in self.files for name in (
            "domain.u8","chemical.u32","species.u32","endpoint.u32","adjOffsets.u32","adjRecords.u32")))
        # Keep the spelling of the registered Parquet columns. Source exports
        # use AID, CID, BioAssay Name and Activity Outcome, including spaces.
        def source(name):
            t=self.table(name,component="bioassay",engine="parquet")
            aid=next((k for k in t["columns"] if k.casefold()=="aid"),None) if t else None
            return (t,aid) if aid else (None,None)
        self.activities,self.activity_aid=source("activities")
        self.revoked,self.revoked_aid=source("revoked")
        assays,aid=source("assays")
        if assays:
            self.direct["assay"]=(assays,aid)
        self.entity_counts={}

    def table(self,name,*required,component="base",engine="sqlite"):
        matches=[t for t in self.tables if t["name"]==name and t["component"]==component
                 and not t.get("derived") and t["engine"]==engine and set(required)<=set(t["columns"])]
        # Do not choose between two equally named tables in different databases.
        return matches[0] if len(matches)==1 else None

    def sql(self,t,query,values=()):
        handle=closing(rdonly(self.snap.path(t["component"],t["paths"][0])))
        with self.snap.sqlite_rows(handle,query,values) as rows:
            return list(rows)

    def fields(self,t):
        fields=[ident(k) for k in COLUMNS if k in t["columns"]]
        return ",".join(fields)

    def read(self,t,where="",args=(),tail=""):
        return self.sql(t,"SELECT "+self.fields(t)+" FROM "+ident(t["name"])+
                        (" WHERE "+where if where else "")+tail,args)

    def rows(self,t,key,ids):
        if not t or not ids:
            return []
        return self.read(t,ident(key)+" IN (SELECT value FROM json_each(?))",[pack(sorted(map(str,ids)))])

    def node(self,kind,key,label=None,detail=None,**extra):
        if key is None or str(key)=="":
            raise Fault("bad_index","关系记录缺少来源编号。")
        key=str(key)
        uid=kind+":"+key
        if uid not in self.nodes:
            self.nodes[uid]=dict(id=uid,key=key,kind=kind,label=str(label or key),detail=detail or {},**extra)
        elif detail:
            n=self.nodes[uid]
            n.update(extra)
            n["detail"].update(detail)
            if label:
                n["label"]=str(label)
        return uid

    def edge(self,a,b,rel):
        if a and b and a!=b:
            self.edges[a,b,rel]=dict(source=a,target=b,relation=rel,label=RELATIONS[rel])

    def direct_node(self,kind,r):
        t,key=self.direct[kind]
        label=next((r.get(f) for f in DIRECT[kind][2] if r.get(f)),None)
        return self.node(kind,r[key],label,r,table=t["id"],domain=r.get("domain"))

    def source(self,r):
        if r.get("source_id") not in (None,""):
            return self.node("source",r["source_id"],r.get("provider"),{"source_id":r["source_id"]})
        key=next((r[k] for k in ("asset_path","source_asset_id","provider") if r.get(k) not in (None,"")),None)
        if key is not None:
            return self.node("source","file:"+str(key),r.get("provider") or PurePosixPath(str(key)).name,
                             dict(source_file=key,provider=r.get("provider")))

    def enrich_sources(self):
        directory=self.direct.get("source")
        if directory:
            ids={n["key"] for n in self.nodes.values() if n["kind"]=="source" and not n["key"].startswith("file:")}
            for r in self.rows(*directory,ids):
                self.direct_node("source",r)

    def entity(self,r):
        kind=INDEX_KINDS[r["kind"]]
        return self.node(kind,r["entity_key"],r["label"],
                         dict(source_identifier=r["entity_key"],source_degree=r.get("degree")),graphId=r["node_id"])

    def binary(self,name):
        return self.snap.path("base",self.folder+"/"+name)

    def overview_ids(self):
        path=self.binary("domain.u8")
        if path.stat().st_size>64*1024**2:
            raise Fault("bad_index","观测关系索引过大。")
        domain=path.read_bytes()
        counts=[domain.count(k) for k in range(4)]
        if not domain or sum(counts)!=len(domain):
            raise Fault("bad_index","观测分类索引不完整。")
        self.n_records=len(domain)
        self.entity_counts={r["kind"]:r["n"] for r in self.sql(self.index,
            "SELECT kind,count(*) AS n FROM entities GROUP BY kind")}
        if self.sql(self.index,"SELECT count(*) AS n FROM records")[0]["n"]!=self.n_records:
            raise Fault("bad_index","观测索引与记录数量不符。")
        # Match the original four domain quotas. Space the chosen records across
        # each entire stratum, independent of the on-disk record order.
        quotas=(1800,1000,600,600)
        totals=[min(counts[d],cap) for d,cap in enumerate(quotas)]
        # Accumulate the numerator instead of doing two divisions for every row.
        remainder=[0]*4
        result=[]
        for start in range(0,len(domain),65536):
            self.snap.cancel()
            for i,d in enumerate(domain[start:start+65536],start):
                remainder[d]+=totals[d]
                if remainder[d]>=counts[d]:
                    remainder[d]-=counts[d]
                    result.append(i)
        return result

    def indexed_rows(self,ids,aliases=False):
        ids=sorted(set(ids))
        if not ids:
            return
        records=self.sql(self.index,"SELECT idx,record_id FROM records WHERE idx IN "
                         "(SELECT value FROM json_each(?)) ORDER BY idx",[pack(ids)])
        if len(records)!=len(ids):
            raise Fault("bad_index","关系索引缺少对应的来源记录。")
        keys=[r["record_id"] for r in records]
        obs=self.direct.get("observation")
        details={r["record_id"]:r for r in self.rows(*obs,keys)} if obs else {}
        if obs and len(details)!=len(keys):
            raise Fault("bad_index","关系索引与已启用的来源记录版本不一致。")
        by_row=defaultdict(list)
        for name in INDEX_KINDS:
            p=self.binary(name+".u32")
            if p.stat().st_size!=self.binary("domain.u8").stat().st_size*4:
                raise Fault("bad_index","关系文件与记录数不符。")
            with p.open("rb") as stream:
                for i in ids:
                    stream.seek(4*i)
                    raw=stream.read(4)
                    if len(raw)!=4:
                        raise Fault("bad_index")
                    n=struct.unpack("<I",raw)[0]
                    if n!=MISSING:
                        by_row[i].append(n)
        if aliases:
            for i in ids:
                self.snap.cancel()
                by_row[i].extend(extra_ids(self.snap,self.folder,i))
        wanted={n for v in by_row.values() for n in v}
        rows=self.sql(self.index,"SELECT * FROM entities WHERE node_id IN (SELECT value FROM json_each(?))",
                      [pack(sorted(wanted))])
        entities={r["node_id"]:r for r in rows}
        if len(entities)!=len(wanted) or any(r["kind"] not in (0,1,2) for r in rows):
            raise Fault("bad_index","有来源节点缺少匹配的目录对象。")
        for record in records:
            key=record["record_id"]
            detail=details.get(key,dict(record_id=key))
            origin=self.direct_node("observation",detail) if obs else self.node("observation",key,key,detail)
            self.nodes[origin]["recordIndex"]=record["idx"]
            for n in by_row[record["idx"]]:
                entity=entities[n]
                self.edge(origin,self.entity(entity),"observation-"+INDEX_KINDS[entity["kind"]])
            self.edge(origin,self.source(detail),"source")

    def raw_observations(self,rows):
        """Use explicit columns only when a distribution has no observation graph."""
        ids=set()
        for r in rows:
            origin=self.direct_node("observation",r)
            self.edge(origin,self.source(r),"source")
            if r.get("chemical_id") is not None:
                value=r["chemical_id"]
                ids.add(value)
                self.edge(origin,self.node("chemical",value),"observation-chemical")
            if r.get("taxon_id") is not None:
                self.edge(origin,self.node("taxa",r["taxon_id"]),"observation-taxa")
            if r.get("species"):
                self.edge(origin,self.node("species",r["species"]),"observation-species")
            if r.get("property_name"):
                key=pack([r.get("domain"),r["property_name"]])
                self.edge(origin,self.node("endpoint",key,r["property_name"],
                          dict(property_name=r["property_name"],domain=r.get("domain"))),"observation-endpoint")
        if ids and self.direct.get("identity"):
            for row in self.rows(*self.direct["identity"],ids):
                self.node("chemical",row["chemical_id"],row.get("name"),row)

    def species(self):
        if "taxa" not in self.direct:
            return
        t,key=self.direct["taxa"]
        keys={n["key"] for n in self.nodes.values() if n["kind"]=="taxa"}
        for r in self.rows(t,key,keys):
            self.direct_node("taxa",r)
        names=defaultdict(list)
        for n in self.nodes.values():
            if n["kind"]=="species" and n["label"]:
                names[n["label"]].append(n["id"])
        if "scientific_name" in t["columns"]:
            for r in self.rows(t,"scientific_name",names):
                for origin in names.get(r["scientific_name"],[]):
                    self.edge(origin,self.direct_node("taxa",r),"exact-species")

    def member(self,r):
        if r.get("pathway_id") is None:
            return
        pathway=self.node("pathway",r["pathway_id"])
        for kind in ("gene","protein"):
            value=r.get(kind+"_id") or (r.get("entity_id") if r.get("entity_type")==kind else None)
            if value is not None:
                self.edge(pathway,self.node(kind,value),"pathway-"+kind)
        self.edge(pathway,self.source(r),"source")

    def memberships(self,kind,keys,limit,offset=0):
        more=False
        for name in ("pathway_source_members","pathway_member_links","pathway_members"):
            t=self.table(name,"pathway_id")
            if not t:
                continue
            pair={"entity_type","entity_id"}<=set(t["columns"])
            if not pair and not {"gene_id","protein_id"}&set(t["columns"]):
                continue
            key=kind+"_id"
            if key not in t["columns"] and (kind=="pathway" or not pair):
                continue
            field=key if key in t["columns"] else "entity_id"
            order=next(k for k in ("external_member_id","gene_id","protein_id","entity_id","pathway_id")
                       if k in t["columns"])
            for value in keys:
                args=[value]
                where=ident(field)+"=?"
                if field=="entity_id":
                    args.append(kind)
                    where+=" AND entity_type=?"
                rows=self.read(t,where,args+[limit+1,offset]," ORDER BY "+ident(order)+" LIMIT ? OFFSET ?")
                for r in rows[:limit]:
                    self.member(r)
                more=more or len(rows)>limit
        return more

    def strict_links(self,kind=None,key=None,limit=1000,offset=0):
        # Honor the original resolution contract. Never join protein and gene
        # names, or fall back to unconstrained raw cross-references.
        meta=self.table("lookup_resolution_metadata","key","value")
        if meta:
            rows=self.sql(meta,"SELECT value FROM lookup_resolution_metadata WHERE key='contract'")
            try:
                contract=json.loads(rows[0]["value"]) if rows else {}
            except (TypeError,ValueError):
                contract={}
            if not isinstance(contract,dict) or contract.get("schema")!="protein-gene-resolution-v1":
                return False
            if not self.sql(meta,"SELECT 1 FROM sqlite_schema WHERE name='resolved_protein_gene_links'"):
                return False
            query="SELECT protein_id,gene_id,taxon_id FROM resolved_protein_gene_links"
        elif self.snap.example and (meta:=self.table("proteins","protein_id","gene_id","taxon_id")):
            query=("SELECT p.protein_id,p.gene_id,p.taxon_id FROM proteins p "
                   "JOIN genes g ON g.gene_id=p.gene_id AND g.taxon_id=p.taxon_id")
        else:
            return False
        args=[]
        if kind in ("protein","gene"):
            query="SELECT * FROM ("+query+") WHERE "+kind+"_id=?"
            args.append(key)
        for i,r in enumerate(self.sql(meta,query+" LIMIT ? OFFSET ?",args+[limit+1,offset])):
            if i==limit:
                return True
            if r.get("protein_id") and r.get("gene_id") and r.get("taxon_id") is not None:
                self.edge(self.node("protein",r["protein_id"]),self.node("gene",r["gene_id"]),"protein-gene")
        return False

    def complete(self):
        for kind in ("gene","protein","pathway"):
            if kind not in self.direct:
                continue
            ids={n["key"] for n in self.nodes.values() if n["kind"]==kind}
            for r in self.rows(*self.direct[kind],ids):
                uid=self.direct_node(kind,r)
                if kind!="pathway" and r.get("taxon_id") is not None:
                    self.edge(uid,self.node("taxa",r["taxon_id"]),kind+"-taxon")
        self.species()
        self.enrich_sources()

    def overview(self):
        if self.indexed:
            self.indexed_rows(self.overview_ids())
        elif "observation" in self.direct:
            t,_=self.direct["observation"]
            self.raw_observations(self.read(t,tail=" LIMIT 3400"))
            self.notes.append("当前未接入完整观测索引，先显示来源表中的记录。")
        if "pathway" in self.direct:
            t,key=self.direct["pathway"]
            where=""
            a=self.table("pathway_annotations","pathway_id","provider")
            if a and a["paths"]==t["paths"]:
                where="pathway_id IN (SELECT pathway_id FROM pathway_annotations WHERE provider='Reactome')"
            paths=self.read(t,where,tail=" ORDER BY pathway_id LIMIT 12")
            if not paths and where:
                paths=self.read(t,tail=" ORDER BY pathway_id LIMIT 12")
            for r in paths:
                self.direct_node("pathway",r)
            self.memberships("pathway",[r[key] for r in paths],65)
        self.strict_links()
        if not self.nodes and "taxa" in self.direct:
            for r in self.read(self.direct["taxa"][0],tail=" LIMIT 150"):
                self.direct_node("taxa",r)
        if not self.nodes and "identity" in self.direct:
            for r in self.read(self.direct["identity"][0],tail=" LIMIT 150"):
                self.direct_node("identity",r)
        self.complete()
        if not self.edges:
            self.notes.append("暂未读取到可关联的记录。可在资料范围中查看已接入的表，或按表查找。")
        return self.response(modules=self.modules(),examples=[],scope="active-source-slice",
                             catalogVersion=self.snap.token,example=self.snap.example,
                             revisions={k:p.g["revision"] for k,p in self.snap.pins.items()
                                        if k in ("base","pubchem","bioassay","pathways","ecotox","names")},
                             displayVersion="示例库" if self.snap.example else
                                self.snap.pins["base"].g["revision"][:10] if "base" in self.snap.pins else "当前资料库",
                             indexed=self.indexed,notes=self.notes)

    def modules(self):
        out=[]
        local=Counter(n["kind"] for n in self.nodes.values())
        for kind,(name,unit,note) in MODULES.items():
            count=None
            mode="画布检索" if local[kind] else "未接入"
            if kind in INDEX_KINDS and self.indexed:
                count=self.entity_counts.get(INDEX_KINDS.index(kind),0)
                mode="目录检索"
            elif kind in self.direct:
                t,key=self.direct[kind]
                mode="目录检索"
                if kind=="observation" and self.indexed:
                    count=self.n_records
                elif t["engine"]=="sqlite":
                    # Counting large identity and protein databases should not block first paint.
                    path=self.snap.path(t["component"],t["paths"][0])
                    if path.stat().st_size<128*1024**2:
                        count=self.sql(t,"SELECT count(*) AS n FROM "+ident(t["name"]))[0]["n"]
            elif kind=="activity" and self.activities:
                mode="按测定定位"
            elif kind=="observation" and self.indexed:
                count=self.n_records
                mode="按编号检索"
            out.append(dict(id=kind,label=name,unit=unit,count=f"{count:,}" if count is not None else None,
                            status=mode,available=mode!="未接入",note=note))
        return out

    def direct_search(self,kind,term,offset,limit):
        t,key=self.direct[kind]
        if t["engine"]=="parquet":
            params=dict(term=term)
            if kind=="assay" and term.isdecimal():
                params=dict(filters=[dict(field=key,op="eq",value=term)])
            with self.snap.stream(t,params,limit,offset) as rows:
                items=list(rows)
            if kind=="assay" and items and self.revoked:
                # These are the small, current revoked-ID lists, not the activity partitions.
                with self.snap.stream(self.revoked,{}) as rows:
                    withdrawn={str(row[self.revoked_aid]) for row in rows}
                for row in items:
                    row["revoked"]=str(row[key]) in withdrawn
            return items
        fields=[k for k in DIRECT[kind][2] if k in t["columns"]]
        if not term:
            return self.read(t,tail=" LIMIT ? OFFSET ?",args=[limit,offset])
        exact=self.read(t,ident(key)+"=?",[term]," LIMIT 1")
        if exact:
            return [] if offset else exact
        criteria=" OR ".join("instr(lower("+ident(k)+"),lower(?))>0" for k in [key]+fields)
        return self.read(t,criteria,[term]*(1+len(fields))+[limit,offset]," LIMIT ? OFFSET ?")

    def search(self,kind,term,offset,limit):
        if self.indexed and kind in INDEX_KINDS:
            k=INDEX_KINDS.index(kind)
            rows=self.sql(self.index,"SELECT * FROM entities WHERE kind=? AND "
                          "(?='' OR entity_key=? OR instr(lower(label),lower(?))) "
                          "ORDER BY node_id LIMIT ? OFFSET ?",[k,term,term,term,limit+1,offset])
            for r in rows[:limit]:
                self.entity(r)
        elif kind in self.direct:
            rows=self.direct_search(kind,term,offset,limit+1)
            for r in rows[:limit]:
                self.direct_node(kind,r)
        elif kind=="observation" and self.indexed:
            rows=self.sql(self.index,"SELECT idx FROM records WHERE (?='' OR record_id=?) "
                          "ORDER BY idx LIMIT ? OFFSET ?",[term,term,limit+1,offset])
            self.indexed_rows([r["idx"] for r in rows[:limit]])
        else:
            raise Fault("missing","此类别尚无可单独检索的目录，请在当前画布检索或接入对应组件。")
        self.snap.ensure()
        return dict(matches=[n for n in self.nodes.values() if n["kind"]==kind],hasMore=len(rows)>limit,
                    scope="已接入的"+MODULES[kind][0]+"目录",module=kind)

    def observation_slice(self,rows):
        """Reference the same indexed nodes as the overview, even from a file or identity."""
        pending={r["record_id"]:r for r in rows}
        if self.indexed and pending:
            refs=self.sql(self.index,"SELECT idx,record_id FROM records WHERE record_id IN "
                          "(SELECT value FROM json_each(?))",[pack(list(pending))])
            self.indexed_rows([r["idx"] for r in refs],True)
            for r in refs:
                pending.pop(r["record_id"],None)
        if pending:
            self.raw_observations(pending.values())

    def expand_observations(self,origin,kind,key,offset,limit):
        t,_=self.direct["observation"]
        col={"chemical":"chemical_id","identity":"chemical_id","source":"source_id",
             "observation":"record_id","species":"species","endpoint":"property_name"}[kind]
        absent="当前来源只提供已加载的直接关系。可在详情核对标识和原始记录。"
        if kind=="identity" and col not in t["columns"]:
            if not ("identity" in self.direct and self.table("chemical_identifiers","chemical_id","namespace","identifier")
                    and self.table("identifiers","record_id","namespace","identifier")):
                return False,absent
            # Reuse the reader's two-key join. A bare identifier may be shared
            # by an unrelated registry, and several matching keys still mean one row.
            params=dict(facets={"chemical":[key]},sort="record_id")
            with self.snap.stream(t,params,limit+1,offset) as stream:
                rows=[{k:r[k] for k in COLUMNS if k in r} for r in stream]
        else:
            args=[key]
            if kind=="source" and key.startswith("file:"):
                fields=["nullif(CAST("+ident(name)+" AS TEXT),'')" for name in
                        ("asset_path","source_asset_id","provider") if name in t["columns"]]
                if not fields:
                    return False,absent
                where="coalesce("+",".join(fields+["NULL"])+")=?"
                if "source_id" in t["columns"]:
                    where+=" AND nullif(source_id,'') IS NULL"
                args=[key[5:]]
            elif col not in t["columns"]:
                return False,absent
            else:
                where=ident(col)+"=?"
                if kind=="endpoint":
                    try:
                        domain,term=json.loads(key)
                    except (ValueError,TypeError):
                        raise Fault("invalid_request") from None
                    if not isinstance(term,str) or not (domain is None or isinstance(domain,str)):
                        raise Fault("invalid_request")
                    args=[term]
                    if "domain" in t["columns"]:
                        args.append(domain)
                        where+=" AND domain IS ?"
            rows=self.read(t,where,args+[limit+1,offset]," ORDER BY record_id LIMIT ? OFFSET ?")
        self.observation_slice(rows[:limit])
        if kind=="identity":
            for r in rows[:limit]:
                self.edge("observation:"+str(r["record_id"]),origin,"observation-identity")
            if "chemical:"+key in self.nodes and "chemical_id" in t["columns"]:
                self.edge(origin,"chemical:"+key,"exact-id")
        return len(rows)>limit,""

    def expand(self,kind,key,offset,limit):
        more=False
        notice=""
        origin=self.node(kind,key)
        if self.indexed and (kind in INDEX_KINDS or kind=="observation"):
            if kind=="observation":
                selected=self.sql(self.index,"SELECT idx FROM records WHERE record_id=?",[key])
                self.indexed_rows([r["idx"] for r in selected],True)
                if not selected:
                    notice="此编号不在当前观测关系索引内。"
            else:
                selected=self.sql(self.index,"SELECT * FROM entities WHERE entity_key=? AND kind=? LIMIT 2",
                                  [key,INDEX_KINDS.index(kind)])
                if len(selected)!=1:
                    raise Fault("missing","来源编号无法唯一定位到索引。")
                n=selected[0]["node_id"]
                self.entity(selected[0])
                begin,end=words(self.binary("adjOffsets.u32"),n,2)
                if end<begin or end>self.binary("adjRecords.u32").stat().st_size//4:
                    raise Fault("bad_index")
                size=max(0,min(limit,end-begin-offset))
                ids=words(self.binary("adjRecords.u32"),begin+offset,size) if size else []
                self.indexed_rows(ids,True)
                more=offset+size<end-begin
        elif kind in ("protein","gene","pathway"):
            more=self.memberships(kind,[key],limit,offset)
            if kind!="pathway":
                more=self.strict_links(kind,key,limit,offset) or more
        elif kind=="taxa":
            for other in ("gene","protein"):
                if other not in self.direct:
                    continue
                t,idcol=self.direct[other]
                if "taxon_id" not in t["columns"]:
                    continue
                rows=self.read(t,"taxon_id=?",[key,limit+1,offset]," LIMIT ? OFFSET ?")
                for r in rows[:limit]:
                    self.direct_node(other,r)
                more=more or len(rows)>limit
        elif kind=="assay" and self.activities:
            if self.revoked:
                check=dict(filters=[dict(field=self.revoked_aid,value=key)])
                with self.snap.stream(self.revoked,check,1) as rows:
                    retired=next(rows,None) is not None
                self.nodes[origin]["detail"]["revoked"]=retired
                if retired:
                    notice="来源已撤销该测定编号，以下只保留来源历史关系。"
            with self.snap.stream(self.activities,dict(filters=[dict(field=self.activity_aid,op="eq",value=key)]),
                                  limit+1,offset) as rows:
                for i,r in enumerate(rows):
                    if i==limit:
                        more=True
                        break
                    fields={k.casefold().replace(" ","_"):v for k,v in r.items()}
                    item=self.node("activity",key+":"+str(offset+i),fields.get("activity_outcome") or fields.get("outcome"),
                                   {k:v for k,v in r.items() if k!="original_record"})
                    self.edge(item,origin,"activity-assay")
                    cid=str(fields.get("cid") or "")
                    if cid.isdecimal() and 0<len(cid)<=12 and int(cid)>0:
                        self.edge(item,self.node("identity","PubChemCID:"+cid),"activity-cid")
        elif "observation" in self.direct and kind in ("chemical","identity","source","observation","species","endpoint"):
            more,notice=self.expand_observations(origin,kind,key,offset,limit)
        else:
            notice="此类别保留当前已加载的直接关系。"
        self.complete()
        # A root stub is not a new record. Never overwrite a richer selection with a key.
        if not self.nodes[origin]["detail"] and not any(origin in k[:2] for k in self.edges):
            self.nodes.pop(origin)
        if not self.edges and not notice:
            notice="当前已接入的索引没有更多直接关系。"
        return self.response(hasMore=more,nextOffset=offset+limit,scopeNotice=notice)

    def record(self,kind,key):
        """Fetch the original row only on request, never embed every source column in the overview."""
        t=None
        params={}
        offset=0
        indexed=self.indexed and kind in INDEX_KINDS
        def eq(k,v):
            return dict(field=k,op="eq",value=str(v))
        if indexed:
            t=self.index
            params=dict(filters=[eq("kind",INDEX_KINDS.index(kind)),eq("entity_key",key)])
        elif kind=="activity" and self.activities:
            aid,_,row=key.rpartition(":")
            if not aid or not row.isdecimal() or len(row)>10:
                raise Fault("invalid_request")
            t=self.activities
            offset=int(row)
            params=dict(filters=[eq(self.activity_aid,aid)])
        elif kind=="chemical" and "identity" in self.direct:
            t,col=self.direct["identity"]
            params=dict(filters=[eq(col,key)])
        elif kind in self.direct and not (kind=="source" and key.startswith("file:")):
            t,col=self.direct[kind]
            params=dict(filters=[eq(col,key)])
        record=None
        if t and len(key)<=1024:
            with self.snap.stream(t,params,1 if kind=="activity" else 2,offset) as rows:
                matches=list(rows)
            if len(matches)==1:
                record=matches[0]
        self.snap.ensure()
        if not record:
            return dict(fields=None,scope="node")
        value=dict(fields=record,scope="index" if indexed else "table",table=t["name"],
                   source=PurePosixPath(t["paths"][0]).name,component=t["component"],
                   revision=self.snap.pins[t["component"]].g["revision"])
        directory=self.direct.get("source")
        source_id=record.get("source_id")
        if kind=="observation" and directory and source_id not in (None,""):
            table,column=directory
            if table["component"]==t["component"]:
                refs=self.read(table,ident(column)+"=?",[str(source_id)]," LIMIT 2")
                if len(refs)==1:
                    value["citation"]={k:refs[0][k] for k in ("source_id","title","name","provider","doi")
                                       if k in refs[0] and refs[0][k] not in (None,"")}
                self.snap.ensure()
        if len(pack(value).encode())>8*1024**2:
            raise Fault("invalid_request","这条来源记录较大，请在来源与筛选中按编号导出。")
        return value

    def response(self,**metadata):
        self.snap.ensure()
        value=dict(nodes=list(self.nodes.values()),edges=list(self.edges.values()),**metadata)
        if len(pack(value).encode())>32*1024**2:
            raise Fault("invalid_request","当前来源选段内容过长，请使用按表检索后查看关系。")
        return value


def catalog_graph(snap,args):
    graph=CatalogGraph(snap)
    action=args.get("op")
    if action=="overview":
        return graph.overview()
    offset=request_int(args.get("offset",0),0,10**10)
    if action=="search":
        kind=request_text(args.get("kind"),32)
        if kind in MODULES:
            return graph.search(kind,request_text(args.get("q",""),512),offset,40)
    if action in ("expand","record"):
        kind,_,key=request_text(args.get("id"),4096).partition(":")
        if kind in MODULES and key:
            if action=="record":
                return graph.record(kind,key)
            return graph.expand(kind,key,offset,100)
    raise Fault("invalid_request")

# Logical names are fixed here; the client never supplies an on-disk path.
BUFFERS={"entityKind":"u8","domain":"u8","provider":"u8","support":"u8",
         "chemical":"u32","species":"u32","endpoint":"u32","target":"u32",
         "extraChemicalRecord":"u32","extraChemicalNode":"u32"}


def observation_graph(snap,args):
    """Serve the original full-observation viewer through the authenticated desktop API."""
    graph=CatalogGraph(snap)
    op=request_text(args.get("op"),28)
    if not graph.indexed:
        raise Fault("missing","完整观测索引尚未接入。")
    def buffer(name):
        if name not in BUFFERS:
            raise Fault("invalid_request")
        return graph.binary(name+"."+BUFFERS[name])
    def present(name):
        return graph.folder+"/"+name+"."+BUFFERS[name] in graph.files
    n=buffer("entityKind").stat().st_size
    m=buffer("domain").stat().st_size
    if not n or not m or n+m>32*1024**2:
        raise Fault("bad_index","观测画布的对象总量超出了可用范围。")
    if op=="buffer":
        name=request_text(args.get("name"),40)
        p=buffer(name)
        if p.stat().st_size>128*1024**2:
            raise Fault("bad_index","观测索引单列尺寸超出限制。")
        data=p.read_bytes()
        snap.ensure()
        return data,"application/octet-stream","observations.bin"
    if op=="manifest":
        if n!=graph.sql(graph.index,"SELECT count(*) AS n FROM entities")[0]["n"] or (
                m!=graph.sql(graph.index,"SELECT count(*) AS n FROM records")[0]["n"]):
            raise Fault("bad_index","观测目录与索引对象数不符。")
        domains=Counter(buffer("domain").read_bytes())
        if not set(domains)<=set(range(4)):
            raise Fault("bad_index","观测类别索引异常。")
        buffers={}
        extra=("extraChemicalRecord","extraChemicalNode")
        if present(extra[0])!=present(extra[1]):
            raise Fault("bad_index","附加标识关联缺少对应列。")
        for key,typ in BUFFERS.items():
            if key in (*extra,"provider","support") and not present(key):
                continue
            size=buffer(key).stat().st_size
            if ((key not in extra and size!=(n if key=="entityKind" else m*(1 if typ=="u8" else 4)))
                    or (key in extra and (size%4 or size>128*1024**2))):
                raise Fault("bad_index","观测索引列长度与目录不符。")
            buffers[key]=dict(url="/data/"+key,bytes=size,dtype="uint8" if typ=="u8" else "uint32")
        if present(extra[0]) and buffers[extra[0]]["bytes"]!=buffers[extra[1]]["bytes"]:
            raise Fault("bad_index")
        if sum(f["bytes"] for f in buffers.values())>256*1024**2:
            raise Fault("bad_index","当前索引超出交互画布的内存范围，请使用分层总览。")
        adjacent=graph.binary("adjOffsets.u32")
        if adjacent.stat().st_size!=4*(n+1) or words(adjacent,0)[0]!=0:
            raise Fault("bad_index")
        edges=words(adjacent,n)[0]
        if graph.binary("adjRecords.u32").stat().st_size!=4*edges:
            raise Fault("bad_index")
        overview=dict(recordsByDomain={d:domains[i] for i,d in enumerate(DOMAIN) if domains[i]})
        dictionaries=dict(nodeKind=list(GRAPH_KINDS)+["observation"])
        for filename in ("manifest.json","network-manifest.json"):
            if graph.folder+"/"+filename in graph.files:
                source=graph.binary(filename)
                if source.stat().st_size>4*1024**2:
                    break
                try:
                    raw=json.loads(source.read_bytes())
                except (ValueError,UnicodeError):
                    break
                # Only read data labels. Do not import URLs or buffer locations.
                if isinstance(raw,dict) and raw.get("entityCount")==n and raw.get("recordCount")==m:
                    names=raw.get("dictionaries",{})
                    if isinstance(names,dict) and isinstance(names.get("provider"),list):
                        dictionaries["provider"]=[str(s)[:180] for s in names["provider"][:256]]
                break
        result=dict(nodeCount=n+m,recordCount=m,entityCount=n,observationNodeStart=n,edgeCount=edges,
                    catalogVersion="示例库" if snap.example else snap.pins["base"].g["revision"][:12],
                    example=snap.example,buffers=buffers,scope=dict(sourceRecordIdSha256=snap.token),
                    overview=overview,dictionaries=dictionaries)
    elif op=="overview":
        result=dict(catalogCollections=[dict(label="观测来源记录",count=m),dict(label="观测内对象",count=n)])
    elif op=="neighbors":
        node=request_int(args.get("node"),0,n-1)
        offset=request_int(args.get("offset",0),0,m)
        limit=request_int(args.get("limit",8),1,100)
        a,b=words(graph.binary("adjOffsets.u32"),node,2)
        if b<a or 4*b>graph.binary("adjRecords.u32").stat().st_size:
            raise Fault("bad_index")
        count=min(limit,max(0,b-a-offset))
        values=words(graph.binary("adjRecords.u32"),a+offset,count) if count else []
        if any(v>=m for v in values):
            raise Fault("bad_index")
        result=dict(total=b-a,neighbors=[dict(node=v+n,recordIndex=v) for v in values])
    elif op in ("nodes","search","record"):
        if op=="nodes":
            ids=args.get("ids")
            if not isinstance(ids,list) or not 1<=len(ids)<=100:
                raise Fault("invalid_request")
            indices=[request_int(i,0,n+m-1) for i in ids]
        elif op=="record":
            indices=[request_int(args.get("index"),0,m-1)+n]
        else:
            term=request_text(args.get("q"),512)
            if not term:
                return dict(nodes=[],exact=False)
            indices=[v["idx"]+n for v in graph.sql(graph.index,"SELECT idx FROM records WHERE record_id=? LIMIT 10",[term])]
            indices.extend(v["node_id"] for v in graph.sql(graph.index,
                "SELECT node_id FROM entities WHERE entity_key=? OR label=? LIMIT 10",[term,term]))
            exact=bool(indices)
            if not indices:
                indices=[r["node_id"] for r in graph.sql(graph.index,
                         "SELECT node_id FROM entities WHERE instr(lower(label),lower(?)) OR "
                         "instr(lower(entity_key),lower(?)) LIMIT 10",[term,term])]
            indices=indices[:10]
        lookup={}
        if any(i<n for i in indices):
            for r in graph.sql(graph.index,"SELECT * FROM entities WHERE node_id IN (SELECT value FROM json_each(?))",
                               [pack([i for i in indices if i<n])]):
                lookup[r["node_id"]]=r
        if any(i>=n for i in indices):
            rows=graph.sql(graph.index,"SELECT idx,record_id FROM records WHERE idx IN (SELECT value FROM json_each(?))",
                           [pack([i-n for i in indices if i>=n])])
            details={}
            if "observation" in graph.direct:
                details={r["record_id"]:r for r in graph.rows(*graph.direct["observation"],[r["record_id"] for r in rows])}
            for r in rows:
                row=details.get(r["record_id"],{"record_id":r["record_id"]})
                lookup[n+r["idx"]]=dict(row,node_id=n+r["idx"],kind="observation",
                    label=row.get("property_name") or row["record_id"])
        if any(i not in lookup for i in indices):
            raise Fault("bad_index","观测关系中的对象缺少对应记录。")
        result=dict(nodes=[lookup[i] for i in indices])
        if op=="search":
            result.update(exact=exact)
        if op=="record":
            result=dict(record=lookup[indices[0]])
    else:
        raise Fault("invalid_request")
    snap.ensure()
    return result
