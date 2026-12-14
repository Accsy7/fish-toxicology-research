"""Reactome v97 explicit-I/O parser. Import does not read inputs or open a DB.

Source rows and indices are technical outputs; no scientific judgments are generated.
The caller must preflight/authorize inputs and create a new staging database.
"""
from pathlib import Path
import csv, hashlib, json, re, sqlite3

NATIVE=re.compile(r'^R-[A-Z]{3}-[0-9]+$')

def verified_lines(binary_stream,asset,limits):
    """Every physical row has a byte-level locator. Check whole input at EOF.

    Do not commit any staged output until this generator is fully exhausted.
    No raw row is retained in the component, only its SHA256 and line number.
    """
    digest=hashlib.sha256();size=0;number=0
    while True:
        raw=binary_stream.readline(limits['max_line_bytes']+1)
        if not raw:break
        number+=1;size+=len(raw);digest.update(raw)
        if len(raw)>limits['max_line_bytes']:raise ValueError('Oversize source line: '+str(number))
        if number>limits['max_lines_per_file']:raise ValueError('Source line budget exceeded')
        if size>asset['expected_bytes']:raise ValueError('Source exceeded declared size')
        line=raw.decode('utf-8-sig' if number==1 else 'utf-8').rstrip('\r\n')
        yield number,line,hashlib.sha256(raw).hexdigest()
    if size!=asset['expected_bytes'] or digest.hexdigest()!=asset['expected_sha256']:
        raise ValueError('Actual complete input hash/size mismatch; staged transaction must not commit')

def locator(asset,number,row_sha):
    return {'source_asset_sha256':asset['expected_sha256'],'source_row':number,
            'source_row_sha256':row_sha,'archive_member':asset['archive_member']}

def convert_pathway_directory(binary_stream,asset,scope,limits):
    selected=[];all_ids=set();stats={'physical_rows':0,'retained':0,'excluded_species':0,'blank':0}
    for number,line,row_sha in verified_lines(binary_stream,asset,limits):
        stats['physical_rows']+=1
        if not line:stats['blank']+=1;continue
        fields=next(csv.reader([line],delimiter='\t',strict=True))
        if len(fields)!=3:raise ValueError('Directory must have exactly 3 columns at '+str(number))
        native,name,species=fields
        if not NATIVE.fullmatch(native) or not name or not species:raise ValueError('Invalid directory fields at '+str(number))
        if native in all_ids:raise ValueError('Duplicate provider ID; do not silently deduplicate: '+native)
        all_ids.add(native)
        if species not in scope['source_species']:stats['excluded_species']+=1;continue
        row={'record_id':'Reactome:97:directory:'+native,'pathway_id':native,'provider_id':native,
             'name':name,'scientific_name':species,'ncbi_taxid':None,
             'taxon_resolution':'source_name_only_no_numeric_taxid_assertion',
             'provider':'Reactome','source_release':'97','support_type':'inferred_annotation',
             'assertion_kind':'pathway_annotation','source_url':'https://reactome.org/PathwayBrowser/#/'+native,
             **locator(asset,number,row_sha)}
        selected.append(row);stats['retained']+=1
        if len(selected)>limits['max_selected_pathways']:raise ValueError('Selected pathway count budget exceeded')
    selected.sort(key=lambda r:r['provider_id'])
    if stats['physical_rows']!=stats['retained']+stats['excluded_species']+stats['blank']:raise ValueError('Directory accounting does not close')
    if not selected:raise ValueError('Selected source-species scope is empty; this is not a biological negative')
    return selected,all_ids,stats

def convert_hierarchy(binary_stream,asset,pathways,all_ids,limits):
    keep={r['provider_id'] for r in pathways};seen=set();edges=[]
    stats={'physical_rows':0,'retained':0,'outside_selected_scope':0,'blank':0}
    for number,line,row_sha in verified_lines(binary_stream,asset,limits):
        stats['physical_rows']+=1
        if not line:stats['blank']+=1;continue
        fields=next(csv.reader([line],delimiter='\t',strict=True))
        if len(fields)!=2 or not all(NATIVE.fullmatch(x) for x in fields):raise ValueError('Hierarchy must have exactly 2 provider-ID columns at '+str(number))
        parent,child=fields
        if parent not in all_ids or child not in all_ids:raise ValueError('Hierarchy endpoint absent from actual directory at '+str(number))
        if parent==child:raise ValueError('Self-edge in hierarchy')
        if (parent,child) in seen:raise ValueError('Duplicate hierarchy edge; explicit rule review required')
        seen.add((parent,child))
        if parent not in keep or child not in keep:stats['outside_selected_scope']+=1;continue
        edges.append({'record_id':'Reactome:97:parent_of:'+parent+':'+child,
                      'parent_id':parent,'child_id':child,'relation':'parent_of',
                      'support_type':'inferred_annotation','assertion_kind':'provider_hierarchy_relation',
                      **locator(asset,number,row_sha)})
        stats['retained']+=1
        if len(edges)>limits['max_selected_edges']:raise ValueError('Selected edge budget exceeded')
    edges.sort(key=lambda e:(e['parent_id'],e['child_id']))
    if stats['physical_rows']!=stats['retained']+stats['outside_selected_scope']+stats['blank']:raise ValueError('Hierarchy accounting does not close')
    check_acyclic(edges)
    return edges,stats

def check_acyclic(edges):
    incoming={};outgoing={}
    for e in edges:
        a,b=e['parent_id'],e['child_id'];incoming.setdefault(a,0)
        incoming[b]=incoming.get(b,0)+1;outgoing.setdefault(a,[]).append(b)
    queue=sorted(k for k,v in incoming.items() if v==0);visited=0
    while queue:
        key=queue.pop();visited+=1
        for child in outgoing.get(key,[]):
            incoming[child]-=1
            if incoming[child]==0:queue.append(child)
    if visited!=len(incoming):raise ValueError('Selected provider hierarchy has a cycle; review instead of accepting')

SCHEMA='''
CREATE TABLE metadata(key TEXT PRIMARY KEY,value_json TEXT NOT NULL);
CREATE TABLE pathway_directory(record_id TEXT UNIQUE NOT NULL,pathway_id TEXT PRIMARY KEY,
 provider_id TEXT NOT NULL,name TEXT NOT NULL,scientific_name TEXT NOT NULL,ncbi_taxid INTEGER,
 taxon_resolution TEXT NOT NULL,provider TEXT NOT NULL,source_release TEXT NOT NULL,
 support_type TEXT NOT NULL,assertion_kind TEXT NOT NULL,source_url TEXT NOT NULL,
 source_asset_sha256 TEXT NOT NULL,source_row INTEGER NOT NULL,source_row_sha256 TEXT NOT NULL,archive_member TEXT NOT NULL);
CREATE TABLE pathway_hierarchy(record_id TEXT PRIMARY KEY,parent_id TEXT NOT NULL REFERENCES pathway_directory(pathway_id),
 child_id TEXT NOT NULL REFERENCES pathway_directory(pathway_id),relation TEXT NOT NULL,
 support_type TEXT NOT NULL,assertion_kind TEXT NOT NULL,source_asset_sha256 TEXT NOT NULL,
 source_row INTEGER NOT NULL,source_row_sha256 TEXT NOT NULL,archive_member TEXT NOT NULL,
 UNIQUE(parent_id,child_id));
'''

def public_descriptor(contract,parser_sha256):
    """Component-local metadata without original local paths or credentials."""
    return {'component_schema':'reactome-directory-hierarchy-v1',
            'module_id':contract['module_id'],'module_version':contract['module_version'],
            'provider':'Reactome','source_release':'97',
            'source_assets':[{'role':a['role'],'sha256':a['expected_sha256'],
                              'archive_member':a['archive_member'],'source_url':a['source_url']}
                             for a in contract['inputs']],
            'source_species':contract['scope']['source_species'],
            'rights':{'purpose':'local_research_only','redistribution_admitted':False,
                      'licence_from_snapshot':contract['rights']['licence_from_snapshot'],
                      'attribution':contract['rights']['attribution']},
            'parser_sha256':parser_sha256,'source_member_mapping_included':False,
            'numeric_taxonomy_mapping_included':False,'scientific_judgments_created':0}

def build_indexes(connection):
    connection.execute('CREATE INDEX pathway_species_name ON pathway_directory(scientific_name,name,pathway_id)')
    connection.execute('CREATE INDEX hierarchy_child ON pathway_hierarchy(child_id,parent_id)')
    connection.execute('CREATE INDEX pathway_source ON pathway_directory(source_asset_sha256,source_row)')

def write_component(connection,pathways,edges,descriptor):
    """Explicit destination handle; no hidden root/global DB. Caller creates NEW file.

    All raw iterators must have passed EOF hash checks before invoking this.
    No registration, registry pointer change or scientific judgment is performed.
    """
    if connection.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]:
        raise ValueError('Destination must be an empty new component, never the base database')
    allowed={'component_schema','module_id','module_version','provider','source_release','source_assets',
             'source_species','rights','parser_sha256','source_member_mapping_included',
             'numeric_taxonomy_mapping_included','scientific_judgments_created'}
    if set(descriptor)!=allowed or descriptor.get('component_schema')!='reactome-directory-hierarchy-v1':
        raise ValueError('Only the explicit public_descriptor projection may enter the queryable component')
    connection.execute('PRAGMA foreign_keys=ON');connection.execute('PRAGMA journal_mode=MEMORY');connection.execute('PRAGMA temp_store=MEMORY');connection.execute('PRAGMA max_page_count=4096');connection.executescript(SCHEMA)
    try:
        connection.execute('BEGIN')
        connection.executemany('INSERT INTO metadata VALUES(?,?)',[(k,json.dumps(v,ensure_ascii=False,sort_keys=True)) for k,v in sorted(descriptor.items())])
        for table,records in (('pathway_directory',pathways),('pathway_hierarchy',edges)):
            if not records:continue
            keys=list(records[0])
            if any(set(row)!=set(keys) for row in records):raise ValueError('Nonuniform component record shape')
            sql='INSERT INTO '+table+'('+','.join(keys)+') VALUES('+','.join('?' for _ in keys)+')'
            connection.executemany(sql,[tuple(row[k] for k in keys) for row in records])
        build_indexes(connection)
        if connection.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Component has orphan hierarchy endpoints')
        connection.commit()
    except BaseException:
        connection.rollback();raise

def canonical_rows_sha256(records):
    h=hashlib.sha256()
    for row in records:
        h.update(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')+b'\n')
    return h.hexdigest()

def read_component_source(connection,record_id):
    connection.row_factory=sqlite3.Row
    for kind,table in (('pathway','pathway_directory'),('hierarchy','pathway_hierarchy')):
        found=connection.execute('SELECT * FROM '+table+' WHERE record_id=?',(record_id,)).fetchone()
        if found:
            metadata={r['key']:json.loads(r['value_json']) for r in connection.execute('SELECT * FROM metadata')}
            return {'entity_type':kind,'record':dict(found),'source_assets':metadata['source_assets'],
                    'rights':metadata['rights'],'access_scope':'local_structural_component',
                    'original_source_row_included':False,'fulltext_included':False,
                    'current_fulltext_read':False,'scientific_support_verified_by_this_query':False}
    raise ValueError('Record not covered by selected component; no old-source fallback')

def query_component(connection,kind,term='',species='',support='all',limit=20,offset=0):
    """Same page DTO as current Catalog.query; explicit component selection upstream.

    SQL is parameterized. Unsupported scope raises, never falls back to an old DB.
    Numeric taxonomy is intentionally unavailable until a separate validated map.
    """
    if not 1<=limit<=500 or offset<0:raise ValueError('Bounded page required')
    if str(species).isdigit():raise ValueError('Pilot has source species names only; numeric taxonomy mapping not provided')
    types=['inferred_annotation'] if support in ('all','default','inferred_annotation') else []
    if kind not in ('pathways','pathway-hierarchy'):raise ValueError('Component does not cover this kind; no biological absence established')
    connection.row_factory=sqlite3.Row
    if kind=='pathways':
        sql='SELECT * FROM pathway_directory WHERE (name LIKE ? OR pathway_id LIKE ?)'
        args=['%'+term+'%','%'+term+'%']
        if species:sql+=' AND scientific_name=?';args.append(species)
    else:
        if not term:raise ValueError('Hierarchy query requires one explicit provider pathway ID')
        sql='SELECT * FROM pathway_hierarchy WHERE (parent_id=? OR child_id=?)';args=[term,term]
        if species:
            sql+=' AND parent_id IN (SELECT pathway_id FROM pathway_directory WHERE scientific_name=?)';args.append(species)
    if not types:sql+=' AND 0'
    sql+=' ORDER BY record_id LIMIT ? OFFSET ?'
    found=[dict(r) for r in connection.execute(sql,[*args,limit+1,offset])]
    return {'matches':found[:limit],'returned':min(len(found),limit),'offset':offset,'has_more':len(found)>limit,
            'applied_support_filter':types,'component_scope':'directory_and_hierarchy_only',
            'current_fulltext_read':False,'absence_in_literature_established':False,
            'numeric_taxonomy_mapping_included':False,'source_member_mapping_included':False}
