"""Read source records and follow explicit, version-pinned keys. No inferred equivalence."""
from contextlib import closing
import json
import re
import zlib

from catalogue_v2 import rdonly, request_int, request_text, MAX_RECORD
from diagnostics import Fault
from queries_v2 import molecule, integer
from store_v2 import pack


def comparison_key(t):
    fields={k.lower():k for k in t["columns"]}
    name=t["name"].lower()
    if name=="chemicals":
        return fields.get("chemical_id")
    if name in ("molecules","cid-title","cid-smiles","cid-inchi-key","cid-mass"):
        return fields.get("cid")
    if name.startswith("dsstox"):
        return fields.get("dtxsid")
    if name=="chemical":
        return fields.get("chemical_number")


def related(snap,t,name,required,same_file=True):
    matches=[x for x in snap.discover().values() if not x.get("derived") and
             x["component"]==t["component"] and x["name"]==name and x["engine"]=="sqlite"
             and (not same_file or t["paths"]==x["paths"]) and set(required)<=set(x["columns"])]
    return matches[0] if len(matches)==1 else None


def exact(snap,t,column,key,limit,offset=0):
    with snap.stream(t,dict(filters=[dict(field=column,op="eq",value=key)]),limit,offset) as records:
        return list(records)


def observation_page(snap,t,identifiers,key,offset,limit,criteria):
    # Public reference data can use a separate observations database. A name or
    # bare number can be shared by unrelated records, so never join by either.
    obs=related(snap,t,"observations",["record_id"],False)
    if not obs and t["component"]!="base":
        obs=related(snap,dict(component="base"),"observations",["record_id"],False)
    if not obs:
        return [],None,"未接入实验与性质表"
    # Apply conditions to *all* matching records before pagination, including
    # records in a separate observation file. Only validated table fields and
    # bound values enter the query. Cancellation also interrupts the join.
    if not isinstance(criteria,dict) or set(criteria)-{"filters","term","facets"}:
        raise Fault("invalid_request")
    if "facets" in criteria and (not isinstance(criteria["facets"],dict) or
            set(criteria["facets"])-{"species","support","endpoint","stage","domains"}):
        raise Fault("invalid_request")
    clause,values,_=snap.select(obs,criteria)
    if t["name"]=="chemicals" and obs["component"]==t["component"] and "chemical_id" in obs["columns"]:
        identity="chemical_id=?"
        values.append(key)
        link="按 chemical_id 关联"
    else:
        index=related(snap,obs,"identifiers",["namespace","identifier","record_id"])
        if not identifiers or not index:
            return [],None,"缺少与原始记录对应的标识"
        identity="""record_id IN (
            SELECT i.record_id FROM json_each(?) AS p CROSS JOIN identifiers i
            WHERE i.namespace=json_extract(p.value,'$[0]') AND i.identifier=json_extract(p.value,'$[1]')
            )"""
        values.append(json.dumps(sorted(identifiers)))
        link="按同一来源标识关联，需核对盐型、混合物和制剂"
    query=("SELECT * FROM observations"+clause+(" AND " if clause else " WHERE ")+identity+
           " ORDER BY record_id LIMIT ? OFFSET ?")
    handle=closing(rdonly(snap.path(obs["component"],obs["paths"][0])))
    with snap.sqlite_rows(handle,query,values+[limit,offset]) as records:
        return list(records),obs["id"],link


def profile(snap,params):
    t=snap.table(params.get("table"))
    column=comparison_key(t)
    key=request_text(params.get("key"))
    if not key or not column:
        raise Fault("invalid_request","请选择含物质标识的资料表。")
    offset=request_int(params.get("offset",0),0,10**12)
    limit=request_int(params.get("limit",6),1,50)
    if column.lower()=="cid":
        integer(key)
    if t["component"]=="pubchem" and column.lower()=="cid":
        row=molecule(snap.pins["pubchem"],int(key))
        records=[row] if row else []
    else:
        records=exact(snap,t,column,key,2)
    if not records:
        raise Fault("missing","当前版本中找不到该物质。")
    if len(records)!=1:
        raise Fault("invalid_request","来源包含多条相同编号的记录，请先核对原始行。")
    row=records[0]
    fields={k.casefold():v for k,v in row.items()}
    ids=set()
    families=[]
    if t["name"]=="chemicals":
        aliases=related(snap,t,"chemical_identifiers",["chemical_id","namespace","identifier"])
        if aliases:
            same=exact(snap,aliases,"chemical_id",key,2001)
            if len(same)>2000:
                raise Fault("invalid_request","此物质的标识超过 2,000 个，请查阅物质标识表。")
            ids.update((str(r["namespace"]),str(r["identifier"])) for r in same if r["namespace"] and r["identifier"])
        groups=related(snap,t,"chemical_category_memberships",["chemical_id","category_id"])
        if groups:
            labels=related(snap,t,"chemical_categories",["category_id","label"])
            with closing(rdonly(snap.path(t["component"],t["paths"][0]))) as db:
                sql=("SELECT coalesce(c.label,m.category_id) FROM chemical_category_memberships m "
                     "LEFT JOIN chemical_categories c USING(category_id) WHERE m.chemical_id=?"
                     if labels else "SELECT category_id FROM chemical_category_memberships WHERE chemical_id=?")
                families=[str(r[0]) for r in db.execute(sql,(key,))]
        elif fields.get("category_id"):
            families=[str(fields["category_id"])]
    for field,namespace in (("cas","CAS"),("casrn","CAS"),("cas_number","CAS"),("cid","PubChemCID"),("dtxsid","DTXSID")):
        if fields.get(field):
            ids.add((namespace,str(fields[field])))
    cids=sorted({v for ns,v in ids if ns=="PubChemCID" and re.fullmatch("[1-9][0-9]{0,11}",v)})
    obs,source,link=observation_page(snap,t,ids,key,offset,limit+1,params.get("criteria",{}))
    answer=dict(key=key,record=row,identifiers=sorted(ids),families=sorted(set(families)),
                observations=obs[:limit],source=source,link=link,more=len(obs)>limit,offset=offset,limit=limit,
                cid=cids[0] if len(cids)==1 and "pubchem" in snap.pins else None,
                revision=snap.pins[t["component"]].g["revision"],
                source_revision=snap.pins[snap.table(source)["component"]].g["revision"] if source else None,
                token=snap.token)
    snap.ensure()
    if len(pack(answer).encode())>8*1024**2:
        raise Fault("invalid_request","记录较长，请通过原始资料表查看。")
    return answer


def attachment(snap,params):
    t=snap.table(params.get("table"))
    key=request_text(params.get("key"))
    if not key or t["engine"]!="sqlite":
        raise Fault("invalid_request")
    with closing(rdonly(snap.path(t["component"],t["paths"][0]))) as db:
        if t["name"]=="proteins" and "protein_id" in t["columns"]:
            if not exact(snap,t,"protein_id",key,1):
                raise Fault("missing")
            info=related(snap,t,"molecular_records",["entity_type","entity_id","external_id","row_zlib","provider"])
            headers=related(snap,t,"bulk_headers",["columns_json","provider"])
            if not info or not headers:
                raise Fault("missing","未接入对应蛋白质原始记录与表头。")
            record=db.execute("""SELECT m.external_id,m.row_zlib,h.columns_json
                FROM molecular_records m JOIN bulk_headers h USING(provider)
                WHERE entity_type='protein' AND entity_id=? LIMIT 1""",
                (key if ":" in key else "UniProt:"+key,)).fetchone()
            if not record:
                raise Fault("missing","当前资料未收录这条蛋白质的来源行。")
            try:
                decoder=zlib.decompressobj()
                line=decoder.decompress(record[1],MAX_RECORD).decode("utf-8")
                names=json.loads(record[2])
                if not decoder.eof or decoder.unused_data or not isinstance(names,list):
                    raise ValueError()
                data=dict(zip(names,line.rstrip("\r\n").split("\t")))
                seq=data["Sequence"]
                if (not re.fullmatch(r"[A-Za-z*.-]+",seq) or len(seq)!=int(data["Length"])
                        or not re.fullmatch(r"[\w:.-]+",record[0])):
                    raise ValueError()
                species=data.get("Organism","").replace("\n"," ").replace("\r"," ")
                text=">"+record[0]+" "+species+"\n"+"\n".join(seq[i:i+80] for i in range(0,len(seq),80))+"\n"
                result=text.encode(),"text/plain; charset=utf-8","sequence.fasta"
            except (KeyError,ValueError,TypeError,zlib.error) as exc:
                raise Fault("bad_index","蛋白质来源行的表头、长度或压缩内容无法核对。") from exc
        elif t["name"]=="pathways" and "pathway_id" in t["columns"]:
            if not (related(snap,t,"pathway_annotations",["pathway_id","provider","reference_id"])
                    and related(snap,t,"pathway_graphs",["reference_id","xml"])):
                raise Fault("missing","当前资料没有参考通路图。")
            rows=db.execute("""SELECT DISTINCT g.reference_id,g.xml FROM pathways p
                JOIN pathway_annotations a USING(pathway_id)
                JOIN pathway_graphs g ON g.reference_id='ko'||substr(a.reference_id,-5)
                WHERE p.pathway_id=? AND a.provider='KEGG' LIMIT 2""",(key,)).fetchall()
            if len(rows)!=1 or not rows[0][1]:
                raise Fault("missing","没有唯一匹配的参考通路图。")
            xml=rows[0][1]
            result=(xml if isinstance(xml,bytes) else xml.encode()),"application/octet-stream","pathway.kgml"
        else:
            raise Fault("invalid_request")
    snap.ensure()
    return result
