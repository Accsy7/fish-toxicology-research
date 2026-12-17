"""Read-only candidate: explicit existing derived synonym index binding.

No default download, restore, index build or chemical-identity merge. A returned
row is one source synonym-to-CID claim with a derived-file occurrence locator.
"""
import os,pathlib,json,gzip,hashlib,argparse,time,stat,re
HERE=pathlib.Path(__file__).absolute().parent
def lexical_reject(s):
 if '\x00' in s:raise ValueError('NUL in local material path')
 low=s.casefold().replace('/','\\')
 if any(x in low for x in ('codex-data-staging','fish-toxicology~','fish-t~','codex-~','codex_d~')) or re.search(r'~[0-9]+(?:[.\\/]|$)',s):raise ValueError('Forbidden or short-name alias rejected before stat/open')
 if s.startswith(('\\\\','\\??\\','//')):raise ValueError('Namespace/UNC aliases rejected before stat/open')
def reject_drive_alias(p):
 # QueryDosDevice reads the DOS drive mapping, not a filesystem target.
 if os.name!='nt':return
 import ctypes
 current=str(p);seen=set()
 for _ in range(12):
  drive=pathlib.Path(current).drive
  if not drive:return
  if drive.casefold() in seen:raise ValueError('Cyclic DOS drive alias')
  seen.add(drive.casefold());buf=ctypes.create_unicode_buffer(32768)
  if not ctypes.windll.kernel32.QueryDosDeviceW(drive,buf,len(buf)):raise OSError('Cannot establish local DOS drive mapping')
  target=buf.value
  if target.startswith('\\??\\'):
   expanded=target[4:]+current[len(drive):];lexical_reject(expanded)
   raise ValueError('DOS drive aliases rejected; use the explicit local physical-drive path')
  else:return
 raise ValueError('Too many DOS drive aliases')
def checked(path):
 s=os.fspath(path);lexical_reject(s);raw=pathlib.Path(s)
 if raw.drive and not raw.is_absolute():raise ValueError('Drive-relative path rejected')
 p=pathlib.Path(os.path.abspath(s));lexical_reject(str(p));reject_drive_alias(p)
 for x in reversed((p,*p.parents)):
  try:t=os.lstat(x)
  except FileNotFoundError:continue
  if getattr(t,'st_file_attributes',0)&0x400 or stat.S_ISLNK(t.st_mode):raise ValueError('Reparse/symlink ancestor rejected')
 return p

def digest(path):
 with checked(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def binding(path=HERE/'synonym-binding.json'):
 p=checked(path);m=json.loads(p.read_text('utf8'))
 if m['schema'] not in ('explicit-legacy-synonym-index-binding-v1','explicit-legacy-synonym-index-binding-full-reviewed-v2','rebuilt-source-synonym-index-binding-v1'):raise ValueError('Unknown explicit binding')
 raw_index=pathlib.Path(m['index_root'])
 if not raw_index.is_absolute() and ('..' in raw_index.parts or ':' in str(raw_index)):raise ValueError('Unsafe relative synonym index')
 index=checked(raw_index if raw_index.is_absolute() else p.parent/raw_index)
 raw_ledger=pathlib.Path(m['file_ledger'])
 if raw_ledger.is_absolute() or '..' in raw_ledger.parts or ':' in str(raw_ledger):raise ValueError('Binding ledger must be a safe relative path')
 rows=checked(p.parent/raw_ledger)
 if not index.is_dir():raise FileNotFoundError('Required synonym index directory is missing: '+str(index)+'; supply the retained material component or rebuild it from the declared original. This is not a negative search result.')
 if not rows.is_file():raise FileNotFoundError('Required synonym file ledger is missing: '+str(rows))
 if digest(rows)!=m['file_ledger_sha256']:raise ValueError('Binding ledger changed')
 return m,index,rows
def query(term,limit=50,offset=0,normalization='legacy_python_lower',binding_path=HERE/'synonym-binding.json'):
 import duckdb
 if not isinstance(term,str) or not term or len(term)>4096 or '\x00' in term:raise ValueError('Use a nonempty source-name string')
 if type(limit)is not int or not 1<=limit<=1000 or type(offset)is not int or offset<0:raise ValueError('Invalid pagination')
 if normalization not in ('legacy_python_lower','index_duckdb_lower'):raise ValueError('Unknown explicit normalization')
 m,index,ledger=binding(binding_path);c=duckdb.connect(config={'autoinstall_known_extensions':False,'autoload_known_extensions':False,'temp_directory':''});c.execute("SET memory_limit='128MB'");c.execute("SET max_temp_directory_size='0B'");c.execute('SET threads=1')
 # The old reader used Python lower; the old index builder used DuckDB lower.
 # Preserve both explicit modes so an engine-dependent Unicode difference is visible.
 key=term.lower() if normalization=='legacy_python_lower' else c.execute('select lower(?)',[term]).fetchone()[0]
 bucket=hashlib.md5(key.encode('utf8')).hexdigest()[:2];prefix='bucket='+bucket+'/';selected=[]
 declared=m.get('bucket_rows')
 present=set();files=0
 with gzip.open(ledger,'rt',encoding='utf8') as f:
  for line in f:
   r=json.loads(line);files+=1
   if declared is not None:
    match=re.fullmatch(r'bucket=([a-f0-9]{2})/data_[0-9]+\.parquet',r['relative_path'])
    if not match:raise ValueError('Invalid local index ledger')
    present.add(match[1])
   if r['relative_path'].startswith(prefix):selected.append(r)
 if declared is not None:
  if (m.get('public_source') is not None or not isinstance(declared,dict) or not declared or
      any(type(n) is not int or n<=0 for n in declared.values()) or
      files!=m['files'] or set(declared)!=present or sum(declared.values())!=m['source_rows']):
   raise ValueError('Incomplete local index partition inventory')
 elif not selected:raise ValueError('Bound bucket missing')
 start=time.monotonic();matches=[];total=0;verified_bytes=0
 for r in sorted(selected,key=lambda r:r['relative_path']):
  rel=pathlib.PurePosixPath(r['relative_path'])
  if rel.is_absolute() or '..' in rel.parts or '\\' in r['relative_path'] or ':' in r['relative_path']:raise ValueError('Invalid derived index relative path')
  p=checked(index/r['relative_path'])
  if not p.is_relative_to(index):raise ValueError('Derived path escapes explicit index binding')
  before=os.lstat(p);signature=(before.st_size,before.st_mtime_ns,before.st_ino)
  if before.st_size!=r['bytes'] or digest(p)!=r['sha256']:raise ValueError('Bound derived index file changed: '+r['relative_path'])
  verified_bytes+=r['bytes']
  result=c.execute('SELECT cid,synonym,lookup_key,file_row_number FROM read_parquet(?,file_row_number=true) WHERE lookup_key=? ORDER BY file_row_number',[str(p),key])
  while True:
   batch=result.fetchmany(256)
   if not batch:break
   for cid,synonym,actual_key,position in batch:
    if offset<=total<offset+limit:
     matches.append({'cid':cid,'synonym':synonym,'lookup_key':actual_key,'relation':'source_synonym_CID_claim','source_original_sha256':m['source_original_sha256'],'derived_locator':{'relative_path':r['relative_path'],'parquet_row_0based':position,'file_sha256':r['sha256']},'chemical_identity_merge_performed':False})
    total+=1
  after=os.lstat(checked(p))
  if (after.st_size,after.st_mtime_ns,after.st_ino)!=signature:raise ValueError('Derived index changed during query: '+r['relative_path'])
 c.close()
 return {'schema':'legacy-source-synonym-query-v1','term':term,'normalization':normalization,'lookup_key':key,'bucket':bucket,'matches':matches,'total_matching_derived_rows':total,'offset':offset,'has_more':offset+len(matches)<total,'all_selected_files_current_SHA_verified':len(selected),'verified_file_bytes':verified_bytes,'bound_file_denominator':m['files'],'bound_source_row_denominator':m['source_rows'],'relative_material_binding':not pathlib.Path(m['index_root']).is_absolute(),'standalone_B_without_external_binding':False,'source_native_physical_line_not_claimed':True,'source_name_is_not_identity_adjudication':True,'elapsed_seconds':round(time.monotonic()-start,4)}
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('term');a.add_argument('--limit',type=int,default=50);a.add_argument('--offset',type=int,default=0);a.add_argument('--normalization',default='legacy_python_lower');a.add_argument('--binding',default=str(HERE/'synonym-binding.json'));v=a.parse_args();print(json.dumps(query(v.term,v.limit,v.offset,v.normalization,v.binding),ensure_ascii=False,indent=2))
