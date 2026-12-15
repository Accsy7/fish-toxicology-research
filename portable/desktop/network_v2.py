"""Read original CSR neighborhoods when present, and explicit field links elsewhere."""
from contextlib import closing
import struct
from pathlib import PurePosixPath

from assets_v2 import signature
from catalogue_v2 import request_int, request_text, rdonly, unpack_record
from diagnostics import Fault
from store_v2 import pack


# Source-scoped identifiers must not be conflated with similarly named external ones.
FIELDS={
    "cid":("cid","pubchem_cid","compound_cid"),
    "aid":("aid","bioassay_aid"),
    "sid":("sid","substance_sid"),
    "taxid":("ncbi_taxid","taxid","tax_id"),
    "taxon":("taxon_id",),"species":("species_id","species_number"),
    "chemical":("chemical_id","chemical_number"),"test":("test_id",),"result":("result_id",),
    "category":("category_id",),"endpoint":("property_name","endpoint"),
    "source":("source_id","reference_id"),"doi":("doi",),"pmid":("pmid",),
    "pathway":("pathway_id","parent_id","child_id"),"gene":("gene_id",),
    "protein":("protein_id",),"term":("go_id",),"document":("document_id",),
    "target":("target",),"name":("synonym",),"identifier":("identifier",),
    "record_key":("record_id",),"dtxsid":("dtxsid",),"cas":("cas","casrn","cas_number"),
}
SHARED={"cid","aid","sid","pmid","doi","taxid","term","dtxsid","cas"}
LOOKUP={field:k for k,values in FIELDS.items() for field in values}
TITLES={"cid":"CID","aid":"AID","sid":"SID","pmid":"PMID","taxid":"TaxID",
        "taxon":"物种","chemical":"物质","gene":"基因","protein":"蛋白","source":"来源",
        "pathway":"通路","test":"试验","record_key":"记录","category":"家族","document":"文档"}
PREFERRED=("observations","result","pathway_hierarchy","pathway_members","pathway_member_links",
           "activities","assertions","synonyms","taxa")
GRAPH_KINDS=("chemical","species","endpoint","target")


class Graph:
    def __init__(self,snap):
        self.snap=snap
        self.nodes={}
        self.edges={}
        self.count=0
        self.more=False

    def node(self,kind,key,label,**rest):
        uid=signature([kind,key])[:20]
        if uid not in self.nodes:
            self.nodes[uid]=dict(id=uid,kind=kind,label=str(label)[:180],**rest)
        return uid

    def edge(self,a,b,relation,source):
        if a!=b:
            k=(a,b,relation)
            self.edges[k]=dict(source=a,target=b,relation=relation,table=source)

    def data(self,t,row,offset):
        fields={k.casefold():v for k,v in row.items()}
        label=next((fields[k] for k in ("record_id","title","scientific_name","preferred_name","name","chemical_name",
                   "symbol","synonym","property_name","endpoint","label","source_id","id")
                    if fields.get(k)),t["title"]+" "+str(offset+1))
        rec=self.node("record",[t["id"],row,offset],label,table=t["id"],title=t["title"],row=row,
                      component=t["component"],revision=self.snap.pins[t["component"]].g["revision"][:12])
        for field,value in row.items():
            col=field.casefold()
            kind=LOOKUP.get(col)
            if col=="entity_id" and fields.get("entity_type") in ("protein","gene"):
                kind=fields["entity_type"]
            if not kind or not isinstance(value,(int,str)) or not str(value).strip() or len(str(value))>512:
                continue
            if kind=="record_key" and t["name"]=="observations":
                continue
            space="" if kind in SHARED else t["component"]
            key=str(value)
            display=(TITLES[kind]+" " if kind in TITLES else "")+key
            if col=="taxon_id" and fields.get("scientific_name"):
                display=fields["scientific_name"]
            if col=="chemical_id" and fields.get("name"):
                display=fields["name"]
            item=self.node(kind,[space,key],display,field=field,value=key,
                           focus=dict(kind=kind,value=key,component=space))
            self.edge(rec,item,field,t["id"])
        self.count+=1
        return rec

    def neighborhood(self,focus,begin,limit):
        kind=focus.get("kind")
        value=request_text(focus.get("value"))
        component=focus.get("component")
        if kind not in FIELDS or not value or (kind not in SHARED and component not in self.snap.ids):
            raise Fault("invalid_request")
        skip=begin
        for t in self.snap.tables.values():
            if t.get("derived") or (kind not in SHARED and component!=t["component"]):
                continue
            for col in t["columns"]:
                if col.lower() not in FIELDS[kind]:
                    continue
                query=dict(filters=[dict(field=col,op="eq",value=value)])
                # Read only enough to advance the continuation; never deduplicate by label.
                with self.snap.stream(t,query,skip+limit+1) as iterator:
                    for i,row in enumerate(iterator):
                        if skip:
                            skip-=1
                            continue
                        if self.count>=limit or len(self.nodes)>90:
                            self.more=True
                            return
                        self.data(t,row,i)

    def result(self,begin,table=None):
        self.snap.ensure()
        answer=dict(nodes=list(self.nodes.values()),edges=list(self.edges.values()),offset=begin,
                    next=begin+self.count if self.more else None,token=self.snap.token,table=table,
                    example=self.snap.example)
        if len(pack(answer).encode())>12*1024**2:
            raise Fault("invalid_request","当前记录内容过长，请减少关系图中的记录数。")
        return answer


def words(path,offset,count=1):
    with path.open("rb") as src:
        src.seek(offset*4)
        raw=src.read(count*4)
    if len(raw)!=count*4:
        raise Fault("bad_index","关系索引不完整。")
    return struct.unpack("<"+str(count)+"I",raw)


def extra_ids(snap,folder,idx):
    rel=folder+"/extraChemicalRecord.u32"
    if rel not in snap.pins["base"].data["files"]:
        return []
    ids=snap.path("base",rel)
    node=snap.path("base",folder+"/extraChemicalNode.u32")
    lo,hi=0,ids.stat().st_size//4
    end=hi
    while lo<hi:
        m=(lo+hi)//2
        if words(ids,m)[0]<idx:lo=m+1
        else:hi=m
    result=[]
    while lo<end and words(ids,lo)[0]==idx:
        result.append(words(node,lo)[0])
        lo+=1
        if len(result)>5000:
            raise Fault("bad_index")
    return result


# Version 1 transmits only the graph topology. Labels and observations are looked
# up on selection. CSR avoids expanding millions of links into JSON objects.
ATLAS_FILES=("entityKind.u8","domain.u8","adjOffsets.u32","adjRecords.u32")


def atlas(snap,params):
    t=snap.table(params.get("table"))
    if t["component"]!="base" or t["name"]!="entities" or not t["paths"][0].endswith("/network-data/graph.sqlite3"):
        raise Fault("invalid_request")
    parent=str(PurePosixPath(t["paths"][0]).parent)
    paths=[snap.path("base",parent+"/"+name) for name in ATLAS_FILES]
    sizes=[p.stat().st_size for p in paths]
    n,m,offsets,edges=sizes
    if not n or not m or offsets!=4*(n+1) or edges%4 or sum(sizes)>160*1024**2:
        raise Fault("bad_index","全量关系索引尺寸不匹配。")
    with closing(rdonly(snap.path("base",t["paths"][0]))) as db:
        if (db.execute("SELECT count(*) FROM entities").fetchone()[0]!=n or
            db.execute("SELECT count(*) FROM records").fetchone()[0]!=m):
            raise Fault("bad_index","图索引与记录数量不符。")
    if words(paths[2],0)[0]!=0 or words(paths[2],n)[0]!=edges//4:
        raise Fault("bad_index")
    data=b"".join((struct.pack("<4sIII",b"FTG1",n,m,edges//4),paths[2].read_bytes(),
                   paths[3].read_bytes(),paths[0].read_bytes(),paths[1].read_bytes()))
    snap.ensure()
    return data


def indexed(graph,params,table,offset,limit):
    snap=graph.snap
    folder=str(PurePosixPath(table["paths"][0]).parent)
    def binary(name):
        return snap.path("base",folder+"/"+name+".u32")
    focus=params.get("focus",{})
    term=request_text(params.get("term",""))
    with closing(rdonly(snap.path("base",table["paths"][0]))) as db:
        def entity(row):
            kind=GRAPH_KINDS[row["kind"]]
            return graph.node(kind,["indexed",row["node_id"]],row["label"],row=dict(row),
                        focus=dict(kind="indexed",value=row["node_id"]))
        if params.get("record") is not None:
            idx=request_int(params["record"],0,2**32-1)
            ids=[idx]
        elif focus:
            if focus.get("kind")!="indexed":
                raise Fault("invalid_request")
            center=request_int(focus.get("value"),0,2**32-1)
            row=db.execute("SELECT * FROM entities WHERE node_id=?",(center,)).fetchone()
            if not row:
                raise Fault("missing")
            entity(row)
            start,end=words(binary("adjOffsets"),center,2)
            if end<start:
                raise Fault("bad_index")
            ids=words(binary("adjRecords"),start+offset,min(limit,max(0,end-start-offset))) if start+offset<end else []
            graph.more=start+offset+len(ids)<end
        elif term:
            matches=db.execute("SELECT * FROM entities WHERE instr(lower(label),lower(?)) OR entity_key=? ORDER BY node_id LIMIT ? OFFSET ?",
                               (term,term,limit+1,offset)).fetchall()
            for row in matches[:limit]:
                entity(row)
                graph.count+=1
            graph.more=len(matches)>limit
            return graph.result(offset,table["id"])
        else:
            records=db.execute("SELECT idx FROM records ORDER BY idx LIMIT ? OFFSET ?",(limit+1,offset)).fetchall()
            ids=[r[0] for r in records[:limit]]
            graph.more=len(records)>limit
        obs=next((t for t in snap.tables.values() if t["name"]=="observations" and not t.get("derived")),None)
        arrays=[binary(k) for k in GRAPH_KINDS]
        for idx in ids:
            record=db.execute("SELECT record_id FROM records WHERE idx=?",(idx,)).fetchone()
            if not record:
                raise Fault("bad_index")
            row=dict(record)
            if obs:
                with snap.stream(obs,dict(filters=[dict(field="record_id",value=record[0])]),1) as it:
                    row=next(it,row)
            source=graph.node("record",["idx",idx],record[0],row=row,table=obs["id"] if obs else table["id"],
                              component="base",revision=snap.pins["base"].g["revision"][:12])
            graph.count+=1
            links=[words(f,idx)[0] for f in arrays]+extra_ids(snap,folder,idx)
            for n in links:
                if n==0xffffffff:
                    continue
                target=db.execute("SELECT * FROM entities WHERE node_id=?",(n,)).fetchone()
                if not target:
                    raise Fault("bad_index")
                graph.edge(source,entity(target),GRAPH_KINDS[target["kind"]],table["id"])
    return graph.result(offset,table["id"])


def network(snap,params):
    tables=snap.discover()
    if not tables:
        raise Fault("missing","当前没有可用于构图的已核验记录。")
    key=params.get("table")
    t=snap.table(key) if key else next((v for k in PREFERRED for v in tables.values()
                                       if v["name"]==k and not v.get("derived")),next(iter(tables.values())))
    begin=request_int(params.get("offset",0),0,10**10)
    limit=request_int(params.get("limit",5),1,40)
    graph=Graph(snap)
    focus=params.get("focus")
    if focus and not isinstance(focus,dict):
        raise Fault("invalid_request")
    if t["component"]=="base" and t["name"]=="entities" and t["paths"][0].endswith("/network-data/graph.sqlite3"):
        return indexed(graph,params,t,begin,limit)
    if focus:
        graph.neighborhood(focus,begin,limit)
    else:
        with snap.stream(t,params,limit+1,begin) as rows:
            for i,row in enumerate(rows):
                if i>=limit or len(graph.nodes)>90:
                    graph.more=True
                    break
                graph.data(t,row,i+begin)
    return graph.result(begin,t["id"])
