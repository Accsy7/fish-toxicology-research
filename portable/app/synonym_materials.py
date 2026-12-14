import pathlib, stat, re
"""Explicit, offline synonym-material rebuild. No deletion, fallback or activation."""
from pathlib import Path
from datetime import datetime, timezone
import argparse, collections, gzip, hashlib, importlib.util, json, os, shutil, sys, threading, time

HERE=Path(__file__).absolute().parent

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

def digest(p):
    with checked(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read(p):return json.loads(checked(p).read_text('utf-8-sig'))

def write_new(p,value):
    p=checked(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')

def identity(p):
    st=os.lstat(checked(p));return [st.st_size,st.st_mtime_ns,st.st_ino,st.st_dev]

def utc():return datetime.now(timezone.utc).isoformat()

def connection():
    import duckdb
    c=duckdb.connect(config={'autoinstall_known_extensions':False,'autoload_known_extensions':False,'temp_directory':''})
    c.execute("SET memory_limit='512MB'")
    c.execute("SET max_temp_directory_size='0B'")
    c.execute('SET threads=1')
    c.execute('SET partitioned_write_max_open_files=32')
    c.execute('SET partitioned_write_flush_threshold=262144')
    c.execute('SET preserve_insertion_order=true')
    return c

def q(s):return "'"+str(s).replace("'","''")+"'"

def make_plan(source,reference,target):
    source=checked(source);reference=checked(reference);target=checked(target);m=read(reference)
    if not source.is_file():raise FileNotFoundError('Required CID-Synonym original is missing: '+str(source))
    if target.exists():raise FileExistsError('A new target directory is required; no overwrite or cleanup is performed')
    if len(m['source_original_sha256'])!=64 or m['source_rows']<=0:raise ValueError('Invalid source version binding')
    free=shutil.disk_usage(target.anchor).free;cap=3500000000;floor=16*1024**3
    return {'schema':'explicit-synonym-rebuild-plan-v1','created_utc':utc(),
      'source':str(source),'source_identity':identity(source),'source_bytes':source.stat().st_size,
      'source_sha256':m['source_original_sha256'],'expected_rows':m['source_rows'],
      'reference_binding':str(reference),'reference_binding_sha256':digest(reference),
      'target':str(target),'current_target_drive_free_bytes':free,
      'target_minimum_free_bytes':floor,'new_output_cap_bytes':cap,
      'peak_new_disk_bytes_budget':cap+50*1024**2,
      'space_sufficient':free>=floor+cap+50*1024**2,
      'memory_limit':'512MB','spill_to_disk':False,'workers':1,
      'raw_reparse':True,'copy_old_index':False,'delete_existing_files':False,
      'automatic_activation':False,'default_resolver_changed':False,
      'portable_scope':'one explicit synonym material component; not a complete independent work package',
      'parser':{'delimiter':'TAB','header':False,'quote':'','escape':'','columns':{'cid':'BIGINT','synonym':'VARCHAR'},
                'lookup_key':'DuckDB lower(synonym)','bucket':'first two hex digits of MD5(UTF8 lookup_key)'}}

def all_index_files(index):
    result=[]
    for root,dirs,files in os.walk(checked(index),followlinks=False):
        for name in dirs:checked(Path(root)/name)
        for name in files:
            p=checked(Path(root)/name)
            if p.suffix!='.parquet':raise ValueError('Unexpected rebuilt index member: '+str(p))
            result.append(p)
    return sorted(result,key=lambda p:p.relative_to(index).as_posix())

def rebuild(plan_path):
    plan=read(plan_path)
    if plan['schema']!='explicit-synonym-rebuild-plan-v1':raise ValueError('Unsupported plan')
    source=checked(plan['source']);target=checked(plan['target']);reference=checked(plan['reference_binding'])
    if target.exists():raise FileExistsError('Target exists; failed outputs are retained, not overwritten')
    if digest(reference)!=plan['reference_binding_sha256']:raise ValueError('Reference binding changed')
    if identity(source)!=plan['source_identity']:raise ValueError('Original file identity changed; create a new reviewed plan')
    if shutil.disk_usage(target.anchor).free<plan['target_minimum_free_bytes']+plan['peak_new_disk_bytes_budget']:
        raise OSError('Insufficient space for declared peak and reserved free space')
    started=time.monotonic();phase={};source_before=identity(source)
    t=time.monotonic();actual=digest(source);phase['original_SHA_seconds']=round(time.monotonic()-t,3)
    if actual!=plan['source_sha256']:raise ValueError('Original SHA differs; no target created')
    target.mkdir(parents=True,exist_ok=False);index=target/'index';c=connection()
    stop=threading.Event();failure=[];peak=[0];free_min=[shutil.disk_usage(target.anchor).free]
    def monitor():
        while not stop.wait(3):
            try:
                free=shutil.disk_usage(target.anchor).free;free_min[0]=min(free_min[0],free)
                used=sum(p.stat().st_size for root,ds,fs in os.walk(target,followlinks=False) for n in fs for p in [checked(Path(root)/n)])
                peak[0]=max(peak[0],used)
                if free<plan['target_minimum_free_bytes'] or used>plan['new_output_cap_bytes']:
                    failure.append('Space boundary reached; incomplete output retained and not activated');c.interrupt();return
            except Exception as e:failure.append(str(e));c.interrupt();return
    thread=threading.Thread(target=monitor,daemon=True);thread.start()
    try:
        t=time.monotonic()
        select=("SELECT cid,synonym,lower(synonym) lookup_key,substr(md5(lower(synonym)),1,2) bucket "
                "FROM read_csv("+q(source)+",delim='\t',header=false,columns={'cid':'BIGINT','synonym':'VARCHAR'},quote='',escape='',compression='gzip')")
        c.execute('COPY ('+select+') TO '+q(index)+" (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY(bucket), ROW_GROUP_SIZE 131072)")
        phase['raw_parse_and_index_seconds']=round(time.monotonic()-t,3)
        if failure:raise OSError(failure[0])
        files=all_index_files(index);ledger=target/'synonym-index-ledger.jsonl.gz';bybucket=collections.defaultdict(list)
        t=time.monotonic();bytes_total=0
        import io
        stamp=1792906680 if plan['source_sha256']=='4c80a4999bf0a736e63b4b194e685612c942df9b6dbcae7a043b50eb48f999e5' else None
        with gzip.GzipFile(ledger,'wb',mtime=stamp) as packed, io.TextIOWrapper(packed,encoding='utf8',newline='\n') as f:
            for p in files:
                rel=p.relative_to(index).as_posix();size=p.stat().st_size
                if not rel.startswith('bucket=') or len(rel.split('/')[0])!=9:raise ValueError('Unexpected partition key')
                row={'relative_path':rel,'bytes':size,'sha256':digest(p)}
                f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n');bytes_total+=size
                bybucket[rel.split('/')[0][7:]].append(str(p))
                if failure:raise OSError(failure[0])
        phase['new_index_full_SHA_seconds']=round(time.monotonic()-t,3)
        if bytes_total>plan['new_output_cap_bytes']:raise OSError('New output exceeds cap')
        total=bad=0;t=time.monotonic();bucket_counts={}
        for bucket,paths in sorted(bybucket.items()):
            n,invalid=c.execute("SELECT count(*),count(*) FILTER(WHERE cid IS NULL OR cid<=0 OR synonym IS NULL OR synonym='' OR lookup_key<>lower(synonym) OR substr(md5(lookup_key),1,2)<>?) FROM read_parquet(?,hive_partitioning=false)",[bucket,paths]).fetchone()
            total+=n;bad+=invalid;bucket_counts[bucket]=n
            if failure:raise OSError(failure[0])
        if total!=plan['expected_rows'] or bad:raise ValueError('Raw rebuild row count or complete row rules failed')
        if identity(source)!=source_before:raise OSError('Original changed during rebuild')
        phase['all_row_rules_seconds']=round(time.monotonic()-t,3)
        receipt={'schema':'raw-synonym-rebuild-receipt-v1','completed_utc':utc(),'passed':True,
          'source_sha256':actual,'source_bytes':plan['source_bytes'],'source_identity_unchanged':True,
          'rows':total,'invalid_rows':bad,'files':len(files),'index_bytes':bytes_total,'buckets':bucket_counts,
          'engine':'DuckDB '+__import__('duckdb').__version__,'seconds':phase,
          'total_seconds':round(time.monotonic()-started,3),'observed_index_peak_bytes':max(peak[0],bytes_total),
          'minimum_observed_drive_free_bytes':free_min[0],'no_spill':True,'old_index_copied':False,
          'old_query_equivalence_checked':False,'activated':False,'scientific_identity_merge_performed':False}
        write_new(target/'build-receipt.json',receipt)
        binding={'schema':'rebuilt-source-synonym-index-binding-v1','index_root':'index',
          'files':len(files),'source_rows':total,'bytes':bytes_total,'source_original_sha256':actual,
          'file_ledger':ledger.name,'file_ledger_sha256':digest(ledger),
          'build_rule':plan['parser'],'explicit_external_dependency':False,
          'portable_scope':'Relative material directory, with exact source-name claims; complete package acceptance remains separate.',
          'recovery_recipe':'synonym_materials.py plan/rebuild from explicitly supplied SHA-pinned original; ZIP restoration is a different operation.',
          'source_original_physical_path_not_needed_for_queries':True,'default_resolver_changed':False}
        write_new(target/'synonym-binding.json',binding)
        print(json.dumps({'passed':True,'files':len(files),'rows':total,'bytes':bytes_total,'seconds':receipt['total_seconds']},ensure_ascii=False))
        return receipt
    except Exception as e:
        error=target/'incomplete-build.json'
        if not error.exists():write_new(error,{'utc':utc(),'error':str(e),'failure_reason':failure,'activated':False,'delete_performed':False})
        raise
    finally:stop.set();thread.join(timeout=5);c.close()

def load_index(binding_path):
    bp=checked(binding_path);m=read(bp);root=Path(m['index_root'])
    root=checked(root if root.is_absolute() else bp.parent/root)
    ledger=checked(bp.parent/m['file_ledger'])
    if not root.is_dir():raise FileNotFoundError('Required synonym material directory is missing; this is not a negative result: '+str(root))
    if digest(ledger)!=m['file_ledger_sha256']:raise ValueError('Ledger SHA differs')
    groups=collections.defaultdict(list)
    with gzip.open(ledger,'rt',encoding='utf8') as f:
        for line in f:
            r=json.loads(line);rel=Path(r['relative_path'])
            if rel.is_absolute() or '..' in rel.parts:raise ValueError('Unsafe ledger member')
            path=checked(root/rel)
            if path.stat().st_size!=r['bytes']:raise ValueError('Material file size differs')
            groups[rel.parts[0][7:]].append(str(path))
    return m,groups

def verify(reference,rebuilt,output):
    start=time.monotonic();old,a=load_index(reference);new,b=load_index(rebuilt)
    if old['source_original_sha256']!=new['source_original_sha256']:raise ValueError('Different original version')
    c=connection();results=[];total=0
    try:
        if set(a)!=set(b):raise ValueError('Partition coverage differs')
        for bucket in sorted(a):
            c.read_parquet(a[bucket],hive_partitioning=False).create_view('old_rows',replace=True)
            c.read_parquet(b[bucket],hive_partitioning=False).create_view('new_rows',replace=True)
            n=c.execute('SELECT count(*) FROM new_rows').fetchone()[0]
            missing=c.execute('SELECT count(*) FROM (SELECT * FROM old_rows EXCEPT ALL SELECT * FROM new_rows)').fetchone()[0]
            extra=c.execute('SELECT count(*) FROM (SELECT * FROM new_rows EXCEPT ALL SELECT * FROM old_rows)').fetchone()[0]
            results.append({'bucket':bucket,'rows':n,'missing_occurrences':missing,'extra_occurrences':extra});total+=n
            if len(results)%32==0:print(json.dumps({'buckets_checked':len(results),'rows':total}),flush=True)
        passed=total==old['source_rows']==new['source_rows'] and not any(r['missing_occurrences'] or r['extra_occurrences'] for r in results)
        doc={'passed':passed,'method':'Full per-bucket bidirectional EXCEPT ALL on cid/synonym/lookup_key; duplicate occurrences retained.',
          'rows':total,'buckets':results,'seconds':round(time.monotonic()-start,3),
          'old_full_byte_proof_reused':True,'new_full_byte_proof':'build-receipt.json plus SHA-bound ledger',
          'derived_file_locations_expected_to_change':True,'source_original_sha256':old['source_original_sha256'],
          'full_independent_work_package_accepted':False}
        write_new(output,doc)
        if not passed:raise ValueError('Complete old/new row multiset differs; candidate not accepted')
        return doc
    finally:c.close()

def main():
    p=argparse.ArgumentParser(description='同义词材料：明确原件后计划、重建、核对；不下载、不清理、不自动启用。')
    sub=p.add_subparsers(dest='action',required=True)
    x=sub.add_parser('plan');x.add_argument('--source',required=True);x.add_argument('--reference-binding',required=True);x.add_argument('--target',required=True);x.add_argument('--output',required=True)
    x=sub.add_parser('rebuild');x.add_argument('--plan',required=True)
    x=sub.add_parser('verify');x.add_argument('--reference-binding',required=True);x.add_argument('--rebuilt-binding',required=True);x.add_argument('--output',required=True)
    args=p.parse_args()
    if args.action=='plan':
        doc=make_plan(args.source,args.reference_binding,args.target);write_new(args.output,doc)
        print(json.dumps({'space_sufficient':doc['space_sufficient'],'peak_new_disk_bytes_budget':doc['peak_new_disk_bytes_budget'],'plan':args.output},ensure_ascii=False))
    elif args.action=='rebuild':rebuild(args.plan)
    else:verify(args.reference_binding,args.rebuilt_binding,args.output)

if __name__=='__main__':
    try:main()
    except Exception as e:
        print(json.dumps({'error':str(e),'type':type(e).__name__,'not_a_negative_result':True,'activated':False},ensure_ascii=False),file=sys.stderr)
        raise SystemExit(2)
