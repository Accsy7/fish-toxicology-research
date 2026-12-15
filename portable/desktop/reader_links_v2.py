"""Paginated links from a source record. All joins must stay within a pinned component."""
import json
from contextlib import closing

from catalogue_v2 import ident, rdonly, request_int, request_text
from diagnostics import Fault
from profiles_v2 import exact, related
from store_v2 import pack


def sections(snap,t):
    """Only offer links whose keys are present in the same registered source."""
    def has(name,*columns):
        return related(snap,t,name,columns)
    tables={}
    name=t["name"]
    if t["engine"]!="sqlite":
        return tables
    if name=="chemicals":
        if (has("sample_components","chemical_id","sample_id") and
                has("experimental_groups","sample_id","study_id") and has("studies","study_id","source_id")):
            tables["notes"]=has("evidence_notes","note_id","study_id","source_id")
        tables["mechanisms"]=has("mechanism_evidence","chemical_id","mechanism_id")
        tables["gaps"]=has("evidence_gaps","entity_id","gap_id")
        tables["saved"]=has("predictions","chemical_id")
    if name=="pathways":
        tables["members"]=(has("pathway_source_members","pathway_id","external_member_id") or
                           has("pathway_members","pathway_id") or
                           has("pathway_member_links","pathway_id","entity_type","entity_id"))
        tables["annotation"]=has("pathway_annotations","pathway_id")
    if name in ("genes","proteins"):
        col=name[:-1]+"_id"
        if (has("pathway_member_links","pathway_id","entity_type","entity_id") or
                has("pathway_source_members","pathway_id",col) or has("pathway_members","pathway_id",col)):
            tables["pathways"]=has("pathways","pathway_id")
        tables["annotation"]=has(name[:-1]+"_annotations",col)
        if "ncbi_taxid" in t["columns"] or ("taxon_id" in t["columns"] and has("taxa","taxon_id","ncbi_taxid")):
            tables["functions"]=related(snap,t,"assertions",
                                          ["entity_type","entity_id","taxon_id","property_id"],False)
    return {k:v for k,v in tables.items() if v}


def relation(snap,source,t,row,section,key):
    parent=source["name"]
    kind=parent[:-1]
    col=kind+"_id"
    if section=="members":
        # In the distributed schema, an external member ID is only meaningful
        # within its pathway. Keep unresolved members and all matching protein IDs.
        extra=[]
        if "gene_id" in t["columns"] and related(snap,t,"genes",["gene_id","symbol"]):
            extra.append("(SELECT g.symbol FROM genes g WHERE g.gene_id=r.gene_id) AS member_symbol")
        if ("external_member_id" in t["columns"] and t["name"]!="pathway_member_links" and
                related(snap,t,"pathway_member_links",["pathway_id","external_member_id","entity_type","entity_id"])):
            extra.append("""(SELECT json_group_array(DISTINCT l.entity_id) FROM pathway_member_links l
                         WHERE l.pathway_id=r.pathway_id AND l.external_member_id=r.external_member_id
                         AND l.entity_id IS NOT NULL AND l.entity_type='protein') AS member_proteins""")
        return "r.pathway_id=?",[key],extra
    if section=="pathways":
        options=[]
        args=[]
        if related(snap,t,"pathway_member_links",["pathway_id","entity_type","entity_id"]):
            options.append("SELECT pathway_id FROM pathway_member_links WHERE entity_type=? AND entity_id=?")
            args.extend((kind,key))
        for name in ("pathway_source_members","pathway_members"):
            if related(snap,t,name,["pathway_id",col]):
                options.append("SELECT pathway_id FROM "+ident(name)+" WHERE "+ident(col)+"=?")
                args.append(key)
        return "r.pathway_id IN ("+" UNION ".join(options)+")",args,[]
    if section=="functions":
        taxid=row.get("ncbi_taxid")
        if taxid is None and row.get("taxon_id") is not None:
            taxa=related(snap,source,"taxa",["taxon_id","ncbi_taxid"])
            found=exact(snap,taxa,"taxon_id",str(row["taxon_id"]),2) if taxa else []
            if len(found)==1:
                taxid=found[0]["ncbi_taxid"]
        if taxid is None:
            return "0",[],[]
        return "r.entity_type=? AND r.entity_id=? AND r.taxon_id=?",[kind,key,taxid],[]
    if section=="notes":
        # Restrict source-only notes to records without a study ID.
        studies="""SELECT g.study_id FROM experimental_groups g JOIN sample_components s
                   ON g.sample_id=s.sample_id WHERE s.chemical_id=?"""
        return ("(r.study_id IN ("+studies+") OR (r.study_id IS NULL AND r.source_id IN "
                "(SELECT source_id FROM studies WHERE study_id IN ("+studies+"))))"),[key,key],[]
    if section=="gaps":
        condition="r.entity_id=?"
        if "entity_type" in t["columns"]:
            condition+=" AND r.entity_type='chemical'"
        return condition,[key],[]
    if section in ("annotation","mechanisms","saved"):
        return "r."+ident(col)+"=?",[key],[]
    raise Fault("invalid_request")


def links(snap,args):
    source=snap.table(args.get("table"))
    section=request_text(args.get("section"),32)
    key=request_text(args.get("key"))
    fields=sections(snap,source)
    t=fields.get(section)
    col=source["name"][:-1]+"_id"
    if not key or not t or col not in source["columns"]:
        raise Fault("invalid_request","此版本没有可核对的对应表。")
    anchor=exact(snap,source,col,key,2)
    if len(anchor)!=1:
        raise Fault("invalid_request","无法用来源编号唯一确定当前对象。")
    offset=request_int(args.get("offset",0),0,10**10)
    limit=request_int(args.get("limit",25),1,100)
    where,values,extra=relation(snap,source,t,anchor[0],section,key)
    order=[*t["primary"]] or [c for c in ("external_member_id","pathway_id","gene_id","protein_id",
                                          "entity_id","property_id","id") if c in t["columns"]]
    sort=request_text(args.get("sort",""))
    if sort:
        if sort not in t["columns"]:
            raise Fault("invalid_request")
        order=[field for field in order if field!=sort]
    keys=["r."+ident(field) for field in order]
    if sort:
        keys.insert(0,"r."+ident(sort)+(" DESC" if args.get("desc") is True else " ASC"))
    sql=("SELECT "+",".join(["r.*",*extra])+" FROM "+ident(t["name"])+" r WHERE "+where+
         (" ORDER BY "+",".join(keys) if keys else "")+" LIMIT ? OFFSET ?")
    handle=closing(rdonly(snap.path(t["component"],t["paths"][0])))
    with snap.sqlite_rows(handle,sql,values+[limit+1,offset]) as records:
        page=list(records)
    if section=="members" and any("AS member_proteins" in e for e in extra):
        for member in page:
            member["member_proteins"]=json.loads(member["member_proteins"])
    snap.ensure()
    data=dict(token=snap.token,table=t["id"],rows=page[:limit],more=len(page)>limit,offset=offset,limit=limit)
    if len(pack(data).encode())>8*1024**2:
        raise Fault("invalid_request","该页内容较大，请在来源与筛选中按来源编号读取。")
    return data
