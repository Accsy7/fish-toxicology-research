"""Fictional, versioned demonstration records. Never imported into a personal library."""
from contextlib import closing
import json
import sqlite3
import struct

from catalogue_v2 import DOMAIN


def populate(db):
    """All three regions are real joins on these rows, not a picture or a second graph."""
    db.executescript("""
        CREATE TABLE taxa(taxon_id INTEGER PRIMARY KEY,ncbi_taxid INTEGER,scientific_name TEXT,common_name TEXT);
        CREATE INDEX species_names ON taxa(scientific_name);
        CREATE TABLE observations(record_id TEXT PRIMARY KEY,domain TEXT,taxon_id INTEGER,
            chemical_id TEXT,property_name TEXT,source_id TEXT,support_type TEXT,value REAL,unit TEXT,
            species TEXT,exposure_conditions TEXT,review_status TEXT,source_row INTEGER);
        CREATE INDEX observations_by_substance ON observations(chemical_id,record_id);
        CREATE INDEX observations_by_source ON observations(source_id);
        CREATE TABLE chemicals(chemical_id TEXT PRIMARY KEY,name TEXT,category_id TEXT,
            smiles TEXT,formula TEXT,molecular_weight REAL,provider TEXT);
        CREATE TABLE sources(source_id TEXT PRIMARY KEY,title TEXT,publication_year INTEGER);
        CREATE TABLE pathways(pathway_id TEXT PRIMARY KEY,name TEXT);
        CREATE TABLE pathway_members(pathway_id TEXT,gene_id TEXT,protein_id TEXT);
        CREATE INDEX pathway_entries ON pathway_members(pathway_id);
        CREATE TABLE genes(gene_id TEXT PRIMARY KEY,symbol TEXT,taxon_id INTEGER);
        CREATE TABLE proteins(protein_id TEXT PRIMARY KEY,name TEXT,gene_id TEXT,taxon_id INTEGER);
        CREATE INDEX proteins_per_gene ON proteins(gene_id);
        CREATE TABLE mechanism_evidence(mechanism_id TEXT PRIMARY KEY,subject TEXT,predicate TEXT,object TEXT);
        INSERT INTO mechanism_evidence VALUES ('M01','演示节点一','示例关系','演示节点二');
    """)
    taxa=["Oryzias melastigma","Oryzias latipes"]+[f"Specimen {i:03d}" for i in range(3,176)]
    db.executemany("INSERT INTO taxa VALUES(?,?,?,?)",[
        (i,None,label,("海水青鳉","青鳉")[i-1]+" · 示例" if i<=2 else f"示例物种 {i:03d}")
        for i,label in enumerate(taxa,1)])
    db.executemany("INSERT INTO sources VALUES(?,?,?)",[
        (f"S{i:02d}",f"示例记录集 {chr(64+i)}",2024+i%3) for i in range(1,21)])
    forms=[("CCO","C2H6O",46.07),("CC(=O)O","C2H4O2",60.05),("CC(C)O","C3H8O",60.1),
           ("CCOC","C3H8O",60.1),("CC(O)CO","C3H8O3",92.09),("C1CCCCC1","C6H12",84.16)]
    chemicals=[(f"D{i+1:02d}","示例物质 "+chr(65+i),"Family "+"ABACBAC"[i],
                *(forms[i] if i<len(forms) else (None,None,None)),"Demo") for i in range(7)]
    long_name="样本物质 0020 · 2,4-bis[3-(2-hydroxyethyl)-5-isopropylphenyl]-6-methyl-1,3,5-triazine · 长名称演示"
    chemicals.extend((f"X{i:04d}",long_name if i==20 else f"样本物质 {i:04d}",f"Group {i%24+1:02d}",None,None,None,"Demo")
                     for i in range(1,1840))
    db.executemany("INSERT INTO chemicals VALUES(?,?,?,?,?,?,?)",chemicals)
    observed=taxa+[f"Specimen sp. {i:02d}" for i in range(1,11)]
    rows=[]
    for i in range(3400):
        if i<38:
            # Retain the small record examples and a substance without any results.
            chem=f"D{1+(i//2)%6:02d}"
            sp=i%2
            endpoint=i%3+1
            group=(0,1,2,2)[i%4]
            source=i//3%2+1
            value=i+.25
        else:
            j=i-38
            # A mix of common and rare objects and a small set of highly shared endpoints.
            cid=j+1 if j<1839 else (j*j*31+j*13)%310+1
            chem=f"X{cid:04d}"
            sp=2+(j if j<183 else (j*73 if j%7 else j%5))%183
            endpoint=4+(j if j<750 else (j*29)%750 if j%3 else j%11)%750
            group=0 if j<1790 else 1 if j<2780 else 2
            source=3+cid%18
            value=round(0.1+(j*47%923)/100,2)
        conditions=dict(life_stage="juvenile" if i%2==0 else "adult",duration=f"{24*(1+i%4)} h",medium="demo")
        if i==0:
            conditions.update(temperature_c=0,concentration=0,concentration_unit="mg/L")
        support={1:"experimental",2:"model_prediction",3:"inferred_annotation",12:None}.get(i,"pending_verification")
        rows.append((f"EX-{i+1:03d}" if i<38 else f"SYN-{i+1:04d}",DOMAIN[group],
                     sp+1 if sp<len(taxa) else None,chem,"演示指标 "+str(endpoint),f"S{source:02d}",
                     support,value,"示例单位",observed[sp],json.dumps(conditions,separators=(",",":")),
                     "unreviewed" if i==0 else "reviewed" if i==1 else None,i))
    db.executemany("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",rows)
    # Membership and protein references are explicit. No biological conclusions.
    gene=lambda i:f"G{i:02d}"
    protein=lambda i:f"PR{i:02d}"
    tax=lambda i:1+(i-1)%9
    db.executemany("INSERT INTO genes VALUES(?,?,?)",[
        (gene(i),f"DEMO{i}",tax(i)) for i in range(1,534)])
    db.executemany("INSERT INTO proteins VALUES(?,?,?,?)",[
        (protein(i),"演示蛋白" if i==1 else f"示例蛋白 {i:04d}",gene(g),tax(g))
        for i in range(1,1106) for g in [(i-1)%533+1]])
    db.executemany("INSERT INTO pathways VALUES(?,?)",[
        (f"P{i:02d}","演示通路" if i==1 else f"样本通路 {i:02d}") for i in range(1,13)])
    db.executemany("INSERT INTO pathway_members VALUES(?,?,?)",[
        (f"P{(i-1)%12+1:02d}",gene((i-1)%533+1),protein(i)) for i in range(1,1106)])
    db.commit()


def adjacency(source,dest):
    """Build the same compact adjacency files as the observation reader from actual sample rows."""
    with closing(sqlite3.connect(source)) as db:
        labels=dict(db.execute("SELECT chemical_id,name FROM chemicals"))
        species={v:str(k) for k,v in db.execute("SELECT taxon_id,scientific_name FROM taxa")}
        rows=db.execute("SELECT record_id,chemical_id,species,property_name,domain FROM observations ORDER BY rowid").fetchall()
    nodes=[]
    index={}
    def add(kind,key,label):
        if (kind,key) not in index:
            index[(kind,key)]=len(nodes)
            nodes.append((kind,key,label))
        return index[(kind,key)]
    for key in list(labels)[:6]:
        add(0,key,labels[key])
    cells=[]
    for _,chem,name,term,_ in rows:
        cells.append((add(0,chem,labels[chem]),add(1,species.get(name,name),name),
                      add(2,term,term),0xffffffff))
    adj=[[] for _ in nodes]
    for i,links in enumerate(cells):
        for j in links[:3]:
            adj[j].append(i)
    offsets=[0]
    for group in adj:
        offsets.append(offsets[-1]+len(group))
    buffers=dict(entityKind=bytes(k for k,_,_ in nodes),domain=bytes(DOMAIN.index(r[4]) for r in rows))
    for label,values in dict(adjOffsets=offsets,adjRecords=[x for group in adj for x in group],
                            **dict(zip(("chemical","species","endpoint","target"),zip(*cells)))).items():
        buffers[label]=struct.pack(f"<{len(values)}I",*values)
    with closing(sqlite3.connect(dest)) as db:
        db.executescript("""
            CREATE TABLE entities(node_id INTEGER PRIMARY KEY,kind INTEGER,entity_key TEXT,label TEXT,degree INTEGER);
            CREATE INDEX by_kind ON entities(kind,entity_key);
            CREATE TABLE records(idx INTEGER PRIMARY KEY,record_id TEXT UNIQUE);
        """)
        db.executemany("INSERT INTO entities VALUES(?,?,?,?,?)",[(i,*node,len(adj[i])) for i,node in enumerate(nodes)])
        db.executemany("INSERT INTO records VALUES(?,?)",[(i,r[0]) for i,r in enumerate(rows)])
        db.commit()
    return buffers
