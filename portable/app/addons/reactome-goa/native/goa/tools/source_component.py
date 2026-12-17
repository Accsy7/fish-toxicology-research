"""Portable, read-only GOA GAF 2.2 source component. Standard library only."""
from pathlib import Path, PurePosixPath
from collections import Counter
import argparse, datetime, gzip, hashlib, json, os, re, shutil, sqlite3, stat, zipfile

VERSION='0.1.1'
FIELDS=['db','object_id','symbol','relation_raw','go_id','reference_raw','evidence_code','with_from_raw','aspect',
        'object_name','synonyms_raw','object_type','taxon_raw','annotation_date','assigned_by','extension_raw','product_form_id']
REQUIRED=[0,1,2,3,4,5,6,8,11,12,13,14]
EXPERIMENTAL={'EXP','IDA','IPI','IMP','IGI','IEP','HTP','HDA','HMP','HGI','HEP'}
INFERRED={'ISS','ISO','ISA','ISM','IGC','IBA','IBD','IKR','IRD','RCA','IC','IEA'}
ALLOWED_FILES={'data.sqlite3','raw/source.gaf.gz','tools/source_component.py','README.txt','module.json'}
MAX_OUTPUT=384*1024**2
_VERIFIED={}

def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda:f.read(1024**2),b''):h.update(part)
    return h.hexdigest()
def dump(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def ro(path):
    c=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
    c.execute('PRAGMA query_only=ON');return c
def safe(root,name):
    token=PurePosixPath(name)
    if token.is_absolute() or '..' in token.parts or ':' in name or '\\' in name:raise ValueError('Unsafe component relative path')
    path=root.joinpath(*token.parts)
    if not path.resolve().is_relative_to(root.resolve()):raise ValueError('Component path escaped root')
    if any(p.is_symlink() or p.is_junction() for p in (path,*path.parents) if p==root or root in p.parents):raise ValueError('Linked component path refused')
    return path

def parse(line):
    values=line.decode('utf-8').rstrip('\r\n').split('\t')
    if len(values)!=17 or any(not values[i] for i in REQUIRED):raise ValueError('GAF requires 17 fields and nonempty required values')
    if not re.fullmatch(r'GO:\d{7}',values[4]):raise ValueError('Malformed source GO identifier')
    taxa=values[12].split('|')
    if not 1<=len(taxa)<=2 or any(not re.fullmatch(r'taxon:[1-9]\d*',t) for t in taxa):raise ValueError('Malformed source taxon field')
    relations=values[3].split('|');negative=relations[0]=='NOT'
    if len(relations)!=(2 if negative else 1) or not relations[-1]:raise ValueError('Malformed GAF relation/negation')
    if values[8] not in ('F','P','C'):raise ValueError('Unknown GO aspect')
    datetime.datetime.strptime(values[13],'%Y%m%d')
    evidence='experimental' if values[6] in EXPERIMENTAL else 'inferred_annotation' if values[6] in INFERRED else 'pending_verification'
    key=hashlib.sha256(canonical(values)).hexdigest()
    return values,(key,values[0]+':'+values[1],int(taxa[0][6:]),int(negative),relations[-1],evidence)

def build(source,output,expected_sha256,expected_records,expected_taxon=7955):
    source=Path(source).resolve();output=Path(output).absolute()
    if output.exists():raise ValueError('Fresh component output required; existing versions are retained')
    if source.stat().st_size>64*1024**2 or sha(source)!=expected_sha256:raise ValueError('Source size or SHA differs from the selected original')
    if shutil.disk_usage(output.parent).free<MAX_OUTPUT+512*1024**2:raise ValueError('Insufficient component build space')
    output.mkdir();(output/'raw').mkdir();(output/'tools').mkdir()
    shutil.copy2(source,output/'raw/source.gaf.gz')
    if sha(output/'raw/source.gaf.gz')!=expected_sha256:raise ValueError('Copied source hash mismatch')
    shutil.copy2(Path(__file__),output/'tools/source_component.py')
    c=sqlite3.connect(output/'data.sqlite3')
    c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA cache_size=-16384');c.execute('PRAGMA synchronous=FULL')
    c.executescript('CREATE TABLE assertions(assertion_key TEXT PRIMARY KEY,entity_id TEXT NOT NULL,taxon_id INTEGER NOT NULL,negated INTEGER NOT NULL,relation TEXT NOT NULL,evidence_class TEXT NOT NULL,'+
                   ','.join(f+' TEXT NOT NULL' for f in FIELDS)+');'+
                   'CREATE TABLE source_rows(line_number INTEGER PRIMARY KEY,assertion_key TEXT NOT NULL REFERENCES assertions(assertion_key),raw_sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL);'+
                   'CREATE TABLE symbols(symbol TEXT COLLATE NOCASE,entity_id TEXT,taxon_id INTEGER,PRIMARY KEY(symbol,entity_id,taxon_id));')
    headers=[];counts=Counter();evidence=Counter();relations=Counter();taxa=Counter();total=0
    with gzip.open(output/'raw/source.gaf.gz','rb') as f:
        for number,line in enumerate(f,1):
            if line.startswith(b'!'):
                headers.append(line.decode('utf-8').rstrip('\r\n'));continue
            values,derived=parse(line)
            if derived[2]!=expected_taxon:raise ValueError('Unexpected source taxon; no row silently discarded')
            if b'\x00' in line:raise ValueError('NUL in GAF original')
            c.execute('INSERT OR IGNORE INTO assertions VALUES('+','.join('?' for _ in range(23))+')',(*derived,*values))
            c.execute('INSERT INTO source_rows VALUES(?,?,?,?)',(number,derived[0],hashlib.sha256(line).hexdigest(),len(line)))
            for symbol in dict.fromkeys([values[2],*filter(None,values[10].split('|'))]):
                c.execute('INSERT OR IGNORE INTO symbols VALUES(?,?,?)',(symbol,derived[1],derived[2]))
            total+=1;counts['negative' if derived[3] else 'positive']+=1;evidence[values[6]]+=1;relations[values[3]]+=1;taxa[values[12]]+=1
            if total%25000==0:
                c.commit()
                if (output/'data.sqlite3').stat().st_size>MAX_OUTPUT:raise ValueError('Component output exceeds bounded build size')
                print(json.dumps({'event':'parsed','source_records':total}),flush=True)
    if '!gaf-version: 2.2' not in headers or total!=expected_records:raise ValueError('Source format/version or record count differs from the input contract')
    c.commit()
    c.executescript('CREATE INDEX assertion_entity ON assertions(entity_id,taxon_id);CREATE INDEX assertion_go ON assertions(go_id,taxon_id);'
                    'CREATE INDEX assertion_symbol ON assertions(symbol COLLATE NOCASE,taxon_id);CREATE INDEX assertion_polarity ON assertions(negated,evidence_class);'
                    'CREATE INDEX source_row_key ON source_rows(assertion_key);')
    unique=c.execute('SELECT count(*) FROM assertions').fetchone()[0]
    entities=c.execute('SELECT count(DISTINCT entity_id) FROM assertions').fetchone()[0]
    assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok';assert not c.execute('PRAGMA foreign_key_check').fetchall()
    c.close()
    (output/'README.txt').write_text('GOA zebrafish GAF 2.2 source component\n\nComplete selected local snapshot. Source assertions retain all 17 original fields, negative relations, evidence codes, source locations and the compressed original.\n\nQuery and readback: python tools/source_component.py query . --symbol bmp2b\npython tools/source_component.py record . <assertion_key>\npython tools/source_component.py verify .\n\nLocal research component. Redistribution has not been admitted for this package. Source annotations do not establish a toxicological effect. Content identities do not imply cross-release identity adjudication.\n',encoding='utf-8')
    files=[]
    for name in sorted(ALLOWED_FILES-{'module.json'}):
        p=safe(output,name);files.append({'path':name,'bytes':p.stat().st_size,'sha256':sha(p)})
    manifest={'schema':'local-source-component-v1','module_type':'goa-gaf','module_version':VERSION,
      'source_id':'GOA:UniProt:zebrafish:'+expected_sha256,'source_release_headers':headers,'taxon_id':expected_taxon,
      'source_original_sha256':expected_sha256,'source_url':'https://ftp.ebi.ac.uk/pub/databases/GO/goa/ZEBRAFISH/goa_zebrafish.gaf.gz',
      'format_reference':'https://geneontology.org/docs/go-annotation-file-gaf-format-2.2/',
      'rights':{'purpose':'local_research_only','redistribution_admitted':False,'licence_expansion_performed':False},
      'accounting':{'source_rows':total,'distinct_content_assertions':unique,'duplicate_content_occurrences':total-unique,
        'entities':entities,'polarity_occurrences':dict(counts),'evidence_code_occurrences':dict(evidence),'relations':dict(relations),'taxa':dict(taxa)},
      'identity_scope':'GAF provides no annotation-row native ID; assertion keys identify exact canonical field content. Occurrences retain each source line. Cross-release correction matching is not inferred.',
      'interpretation':{'layer':'source_GO_function_annotation','scientific_review_status':'source assertion retained; biological truth not adjudicated',
        'evidence_mapping':'Experimental/inferred classification follows source codes; no toxicity observations or new causal relations are created.',
        'references':'Pipe-separated identifiers may refer to the same reference; not counted as independent experiments.',
        'extensions':'Original AND/OR syntax retained without flattening','product_form':'Original isoform/form field retained separately from canonical object ID'},
      'capabilities':['structured_go_annotations','exact_source_record','source_symbols'],
      'files':files,'built_utc':utc(),'full_library_accepted':False}
    dump(output/'module.json',manifest)
    return manifest

def load(root,deep=True):
    root=Path(root).absolute()
    if root.is_symlink() or root.is_junction():raise ValueError('Component root cannot be a link')
    root=root.resolve();m=json.loads(safe(root,'module.json').read_text('utf-8'))
    if m.get('schema')!='local-source-component-v1' or m.get('module_type')!='goa-gaf' or m.get('module_version')!=VERSION:raise ValueError('Unsupported source component')
    if {x['path'] for x in m['files']}!=ALLOWED_FILES-{'module.json'}:raise ValueError('Unexpected component file list')
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    if actual!=ALLOWED_FILES:raise ValueError('Unlisted component files or missing content')
    for item in m['files']:
        path=safe(root,item['path'])
        current=path.stat();signature=(str(path),current.st_size,current.st_mtime_ns,current.st_ctime_ns,item['sha256'])
        if current.st_size!=item['bytes']:raise ValueError('Component content differs from its manifest')
        if deep or signature not in _VERIFIED:
            if sha(path)!=item['sha256']:raise ValueError('Component content differs from its manifest')
            _VERIFIED[signature]=True
    return root,m

def verify(root):
    root,m=load(root)
    c=ro(root/'data.sqlite3');count=0;negative=0;evidence=Counter();rolling=hashlib.sha256()
    columns=','.join('a.'+f for f in FIELDS)
    cursor=c.execute('SELECT r.line_number,r.raw_sha256,r.raw_bytes,a.negated,a.entity_id,a.taxon_id,'+columns+
                     ' FROM source_rows r JOIN assertions a USING(assertion_key) ORDER BY r.line_number')
    row=cursor.fetchone()
    with gzip.open(root/'raw/source.gaf.gz','rb') as original:
        for number,line in enumerate(original,1):
            if line.startswith(b'!'):continue
            values=line.decode('utf-8').rstrip('\r\n').split('\t')
            if row is None or row['line_number']!=number or row['raw_sha256']!=hashlib.sha256(line).hexdigest() or row['raw_bytes']!=len(line):raise ValueError('Raw line occurrence mismatch')
            if [row[f] for f in FIELDS]!=values:raise ValueError('Original field loss or alteration')
            if row['entity_id']!=values[0]+':'+values[1] or row['taxon_id']!=int(values[12].split('|')[0].split(':')[1]):raise ValueError('Source identity or taxon altered')
            if row['negated']!=int(values[3].startswith('NOT|')):raise ValueError('Negative relation was changed')
            count+=1;negative+=row['negated'];evidence[values[6]]+=1;rolling.update(line);row=cursor.fetchone()
    if row is not None or count!=m['accounting']['source_rows'] or negative!=m['accounting']['polarity_occurrences']['negative'] or dict(evidence)!=m['accounting']['evidence_code_occurrences']:raise ValueError('Whole-source accounting mismatch')
    quick=c.execute('PRAGMA quick_check').fetchone()[0];foreign=c.execute('PRAGMA foreign_key_check').fetchall();c.close()
    if quick!='ok' or foreign:raise ValueError('Component database failed integrity checks')
    return {'verified_utc':utc(),'module_sha256':sha(root/'module.json'),'all_source_rows_verified':count,'all_original_fields_per_row':17,
            'negative_rows_verified':negative,'ordered_original_records_sha256':rolling.hexdigest(),'no_record_silently_discarded':True,'scientific_review_complete':False}

def query(root,entity_id=None,symbol=None,go_id=None,taxon=None,polarity='any',evidence_class=None,limit=50,offset=0):
    root,m=load(root,deep=False)
    if not 1<=limit<=1000 or offset<0:raise ValueError('Invalid pagination')
    if polarity not in ('any','positive','negative'):raise ValueError('Unknown polarity')
    if evidence_class not in (None,'experimental','inferred_annotation','pending_verification'):raise ValueError('Unknown evidence class')
    filters=[];args=[]
    for field,value in [('entity_id',entity_id),('go_id',go_id),('taxon_id',taxon),('evidence_class',evidence_class)]:
        if value is not None:filters.append('a.'+field+'=?');args.append(value)
    if polarity!='any':filters.append('a.negated=?');args.append(int(polarity=='negative'))
    if symbol is not None:
        filters.append('a.entity_id IN (SELECT entity_id FROM symbols WHERE symbol=? COLLATE NOCASE)');args.append(symbol)
    where=' WHERE '+' AND '.join(filters) if filters else ''
    c=ro(root/'data.sqlite3')
    total=c.execute('SELECT count(*) FROM assertions a'+where,args).fetchone()[0]
    found=[dict(r) for r in c.execute('SELECT a.* FROM assertions a'+where+' ORDER BY a.assertion_key LIMIT ? OFFSET ?',(*args,limit,offset))]
    c.close()
    return {'source_id':m['source_id'],'source_original_sha256':m['source_original_sha256'],'matches':found,'total_matching_assertions':total,
            'returned':len(found),'offset':offset,'has_more':offset+len(found)<total,'scope':'source_GO_function_annotation','negative_records_included':polarity!='positive',
            'source_taxon':m['taxon_id'],'state':'taxon_outside_component' if taxon is not None and taxon!=m['taxon_id'] else 'matches' if total else 'no_matching_source_annotation',
            'zero_matches_is_not_a_negative_biological_finding':True,'rights':m['rights']}

def record(root,key):
    root,m=load(root,deep=False)
    raw=safe(root,'raw/source.gaf.gz')
    if sha(raw)!=m['source_original_sha256']:raise ValueError('Retained source original changed')
    c=ro(root/'data.sqlite3')
    row=c.execute('SELECT * FROM assertions WHERE assertion_key=?',(key,)).fetchone()
    occurrences={r['line_number']:dict(r) for r in c.execute('SELECT * FROM source_rows WHERE assertion_key=? ORDER BY line_number',(key,))};c.close()
    if row is None or not occurrences:raise ValueError('Unknown source assertion or missing original occurrence')
    values=dict(row);lines=[]
    with gzip.open(raw,'rb') as source:
        for number,line in enumerate(source,1):
            if number in occurrences:
                if hashlib.sha256(line).hexdigest()!=occurrences[number]['raw_sha256'] or line.decode('utf-8').rstrip('\r\n').split('\t')!=[values[f] for f in FIELDS]:raise ValueError('Source readback mismatch')
                lines.append({'line_number':number,'raw_text':line.decode('utf-8'),'sha256':occurrences[number]['raw_sha256']})
            if len(lines)==len(occurrences):break
    if len(lines)!=len(occurrences):raise ValueError('Missing source occurrences')
    return {'source_id':m['source_id'],'source_original_sha256':m['source_original_sha256'],'assertion':values,'original_rows':lines,
            'source_verified':True,'rights':m['rights'],'scientific_review_status':'source annotation; not a new experimental or causal judgment'}

def pack(root,archive):
    root,m=load(root);archive=Path(archive).absolute()
    if archive.exists():raise ValueError('Archive exists; retain previous package')
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name in sorted(ALLOWED_FILES):z.write(safe(root,name),name)
    return {'file':str(archive),'bytes':archive.stat().st_size,'sha256':sha(archive),'module_sha256':sha(root/'module.json')}

def install(archive,target,expected_sha256):
    archive=Path(archive).resolve();target=Path(target).absolute()
    if target.exists():raise ValueError('Fresh installation directory required')
    if sha(archive)!=expected_sha256:raise ValueError('Package SHA differs from the selected package')
    with zipfile.ZipFile(archive) as z:
        items=z.infolist()
        if len(items)!=len(ALLOWED_FILES) or {i.filename for i in items}!=ALLOWED_FILES:raise ValueError('Package contains unlisted or duplicate paths')
        if sum(i.file_size for i in items)>MAX_OUTPUT+64*1024**2:raise ValueError('Package exceeds bounded installed size')
        for item in items:
            if stat.S_ISLNK(item.external_attr>>16):raise ValueError('Linked ZIP member refused')
            safe(target,item.filename)
        if shutil.disk_usage(target.parent).free<sum(i.file_size for i in items)+512*1024**2:raise ValueError('Insufficient installation space')
        target.mkdir()
        for item in items:
            path=safe(target,item.filename);path.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as source,path.open('xb') as output:shutil.copyfileobj(source,output,1024**2)
    result=verify(target)
    result.update(installed_root=str(target),package_sha256=expected_sha256)
    return result

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='command',required=True)
    b=sub.add_parser('build');b.add_argument('source',type=Path);b.add_argument('output',type=Path);b.add_argument('--sha256',required=True);b.add_argument('--records',type=int,required=True)
    for name in ('verify','query','record','pack'):
        cmd=sub.add_parser(name);cmd.add_argument('root',type=Path)
        if name=='query':
            for option in ('entity-id','symbol','go-id','evidence-class'):cmd.add_argument('--'+option)
            cmd.add_argument('--taxon',type=int);cmd.add_argument('--polarity',default='any');cmd.add_argument('--limit',type=int,default=50);cmd.add_argument('--offset',type=int,default=0)
        elif name=='record':cmd.add_argument('key')
        elif name=='pack':cmd.add_argument('archive',type=Path)
    cmd=sub.add_parser('install');cmd.add_argument('archive',type=Path);cmd.add_argument('target',type=Path);cmd.add_argument('--sha256',required=True)
    a=p.parse_args()
    if a.command=='build':result=build(a.source,a.output,a.sha256,a.records)
    elif a.command=='verify':result=verify(a.root)
    elif a.command=='query':result=query(a.root,a.entity_id,a.symbol,a.go_id,a.taxon,a.polarity,a.evidence_class,a.limit,a.offset)
    elif a.command=='record':result=record(a.root,a.key)
    elif a.command=='pack':result=pack(a.root,a.archive)
    else:result=install(a.archive,a.target,a.sha256)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
