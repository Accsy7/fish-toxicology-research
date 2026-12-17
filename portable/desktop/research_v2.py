"""Research reader filters. Table names come only from the pinned catalogue.
An attachment is always a verified file from the same active component.
"""
from contextlib import closing, contextmanager
import json
import sqlite3
import time

from assets_v2 import signature
from catalogue_v2 import ident, request_text
from diagnostics import Fault
from profiles_v2 import related
from queries_v2 import rdonly


def field(table,*candidates):
    fields={name.casefold():name for name in (table or {}).get("columns",())}
    return next((fields[c] for c in candidates if c in fields),None)


class Relations:
    def __init__(self,snap,table):
        self.snap=snap
        self.t=table
        self.attached={}
        self.obs=related(snap,table,"observations",["record_id"],False)
        self.sub=related(snap,table,"chemicals",["chemical_id"],False)
        self.members=related(snap,table,"chemical_category_memberships",["chemical_id","category_id"],False)
        self.classes=related(snap,table,"chemical_categories",["category_id","label"],False)
        self.taxa=related(snap,table,"taxa",["taxon_id","scientific_name"],False)
        self.alias=related(snap,table,"chemical_identifiers",["chemical_id","namespace","identifier"],False)
        self.index=related(snap,table,"identifiers",["record_id","namespace","identifier"],False)
        self.direct=field(self.obs,"chemical_id") and self.sub
        self.mapped=self.index and self.alias
        self.specimen=self.obs if table["name"]=="chemicals" and (self.direct or self.mapped) else table
        self.family_source=self.sub if table["name"]=="observations" and (self.direct or self.mapped) else table

    def ref(self,t):
        if t["paths"]==self.t["paths"]:
            return "main."+ident(t["name"])
        path=t["paths"][0]
        name=self.attached.setdefault(path,"scope"+str(len(self.attached)))
        return name+"."+ident(t["name"])

    @contextmanager
    def open(self):
        path=self.snap.path(self.t["component"],self.t["paths"][0])
        with closing(rdonly(path)) as db:
            for rel,alias in self.attached.items():
                uri=self.snap.path(self.t["component"],rel).as_uri()+"?mode=ro&immutable=1"
                db.execute("ATTACH DATABASE ? AS "+alias,(uri,))
            yield db

    def link(self,condition,reverse=False):
        # A direct key takes precedence. Otherwise both namespace and ID must match.
        target=self.sub if reverse else self.obs
        if self.direct:
            return "chemical_id IN (SELECT chemical_id FROM "+self.ref(target)+" WHERE "+condition+")"
        if not self.mapped or not target:
            raise Fault("invalid_request","当前资料没有可验证的物质与记录对应关系。")
        begin,end,a,b=(self.index,self.alias,"record_id","chemical_id") if reverse else (
                        self.alias,self.index,"chemical_id","record_id")
        return (a+" IN (SELECT x."+a+" FROM "+self.ref(begin)+" x JOIN "+self.ref(end)+" y"
                " ON x.namespace=y.namespace AND x.identifier=y.identifier"
                " WHERE y."+b+" IN (SELECT "+b+" FROM "+self.ref(target)+" WHERE "+condition+"))")

    def class_field(self):
        if self.family_source is self.sub and self.members:
            return self.members,"category_id"
        return self.family_source,field(self.family_source,"category_id","family","class")

    def species_field(self):
        f=field(self.specimen,"taxon_id","species","scientific_name","species_name","ncbi_taxid")
        if f=="taxon_id" and not self.taxa:
            f=field(self.specimen,"species","scientific_name","species_name") or f
        return f

    def conditions(self,filters):
        if not isinstance(filters,dict) or set(filters)-{"chemical","class","species","support","endpoint","domains","stage","assertion"}:
            raise Fault("invalid_request")
        values=[]
        def predicate(f,selected):
            if not f or not isinstance(selected,list) or not 0<len(selected)<=4096:
                raise Fault("invalid_request","此来源缺少相应的筛选字段，或选择项过多。")
            items=[request_text(item,512) for item in selected]
            if not all(items):
                raise Fault("invalid_request")
            values.append(json.dumps(items,ensure_ascii=False))
            return ident(f)+" IN (SELECT value FROM json_each(?))"
        main=[]
        if "chemical" in filters:
            if self.t["name"]!="observations" or not self.sub:
                raise Fault("invalid_request")
            restriction=predicate("chemical_id",filters["chemical"])
            main.append(restriction if self.direct else self.link(restriction,True))
        if "class" in filters:
            directory,f=self.class_field()
            expression=predicate(f,filters["class"])
            if directory is self.members:
                expression="chemical_id IN (SELECT chemical_id FROM "+self.ref(directory)+" WHERE "+expression+")"
            if self.t["name"]=="observations" and self.family_source is self.sub:
                expression=self.link(expression,True)
            main.append(expression)
        matched=[]
        if "species" in filters:
            matched.append(predicate(self.species_field(),filters["species"]))
        if "support" in filters:
            support=field(self.specimen,"support_type")
            if not support:
                raise Fault("invalid_request","此来源未登记资料类型。")
            if filters["support"]=="all":
                matched.append("coalesce("+ident(support)+",'') NOT IN ('predicted','model_prediction')")
            else:
                matched.append(predicate(support,filters["support"]))
        # Require all conditions to hold on the same observation.
        if matched:
            clause=" AND ".join(matched)
            main.append(self.link(clause) if self.specimen is not self.t else clause)
        for key,fields in (("endpoint",("property_name","endpoint")),("domains",("domain",)),("assertion",("assertion_kind",))):
            if key in filters:
                main.append(predicate(field(self.t,*fields),filters[key]))
        if "stage" in filters:
            name=field(self.t,"life_stage","exposure_conditions")
            if not name:
                raise Fault("invalid_request","此来源未登记发育阶段。")
            expr=ident(name)
            if name=="exposure_conditions":
                expr="(CASE WHEN json_valid(exposure_conditions) THEN json_extract(exposure_conditions,'$.life_stage') END)"
            main.append(expr+"=?")
            values.append(request_text(filters["stage"]))
        return main,values


def bounded(snap,db,sql,values,seconds=.45):
    """Counts and menu suggestions must not hold up the first page of a large library."""
    deadline=time.monotonic()+seconds
    expired=False
    stopped=[]
    def check():
        nonlocal expired
        try:
            snap.cancel()
        except Fault as exc:
            stopped.append(exc)
            return 1
        expired=time.monotonic()>deadline
        return int(expired)
    db.set_progress_handler(check,16000)
    try:
        return list(db.execute(sql,values))
    except sqlite3.OperationalError:
        if stopped:
            raise stopped[0]
        if expired:
            return None
        raise
    finally:
        db.set_progress_handler(None,0)


def row_count(snap,t,params):
    if t["engine"]!="sqlite":
        return None
    links=Relations(snap,t)
    clause,values,_=snap.select(t,params,links=links)
    # Only memoize completed counts, after re-pinning every referenced
    # file. The key excludes pagination/sort and stores no plaintext terms.
    service=snap.service
    key=signature([snap.token,t["id"],clause,values,list(links.attached.items())])
    for rel in [t["paths"][0],*links.attached]:
        snap.path(t["component"],rel)
    with service.count_lock:
        if key in service.page_counts:
            return service.page_counts[key]
    with links.open() as db:
        result=bounded(snap,db,"SELECT count(*) FROM "+snap.source(t)+clause,values)
    if not result:
        return None
    total=result[0][0]
    snap.ensure()
    with service.count_lock:
        if len(service.page_counts)>=64 and key not in service.page_counts:
            service.page_counts.pop(next(iter(service.page_counts)))
        service.page_counts[key]=total
    return total

def menus(snap,args):
    """Choose measured values from registered columns, retaining exact ID/label pairs."""
    t=snap.table(args.get("table"))
    result={"token":snap.token,"table":t["id"],"options":{},"partial":[]}
    if t["engine"]!="sqlite":
        return result
    links=Relations(snap,t)
    wanted=request_text(args.get("facet",""),24)
    term=request_text(args.get("term",""),128)
    def menu(name,directory,key,label=None,alias=None):
        if not directory or not key or (wanted and wanted!=name):
            return
        key=ident(key)
        label=ident(label) if label else key
        alias=ident(alias) if alias else "''"
        args=[]
        pattern=""
        if term:
            pattern=(" AND (instr(lower(CAST("+key+" AS TEXT)),lower(?))>0 OR instr(lower("+label+"),lower(?))>0"
                     " OR instr(lower("+alias+"),lower(?))>0)")
            args=[term]*3
        sql=("SELECT DISTINCT "+key+","+label+","+alias+" FROM "+ident(directory["name"])+
             " WHERE "+key+" IS NOT NULL AND "+key+"<>''"+pattern+" LIMIT 1201")
        # A large fact table may have no index for the field. In that case also allow
        # a typed exact choice. Suggestion limits never limit the selected result set.
        with closing(rdonly(snap.path(directory["component"],directory["paths"][0]))) as db:
            rows=bounded(snap,db,sql,args,.45 if not wanted else 1.5)
        if rows is None or len(rows)>1200:
            result["partial"].append(name)
        seen=set()
        options=result["options"][name]=[]
        for row in (rows or [])[:1200]:
            key=str(row[0])
            if len(key)>512 or not key.strip() or key in seen:
                continue
            seen.add(key)
            options.append(dict(id=key,label=str(row[1] or row[0])[:400],
                                aliases=(key+" "+str(row[2] or ""))[:620]))
        options.sort(key=lambda item:item["label"].casefold())

    directory,f=links.class_field()
    if f=="category_id" and links.classes:
        menu("class",links.classes,f,"label",field(links.classes,"description"))
    else:
        menu("class",directory,f)
    species=links.species_field()
    if species=="taxon_id" and links.taxa:
        menu("species",links.taxa,species,"scientific_name",field(links.taxa,"common_name"))
    else:
        menu("species",links.specimen,species)
    menu("support",links.specimen,field(links.specimen,"support_type"))
    menu("assertion",t,field(t,"assertion_kind"))
    if t["name"]!="endpoints":
        menu("endpoint",t,field(t,"property_name","endpoint"))
    snap.ensure()
    return result
