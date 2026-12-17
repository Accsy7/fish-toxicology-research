"""Install current public PubChem name/CID claims and reuse the shipped synonym reader."""
import concurrent.futures
import csv
import io
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

if __name__ == '__main__':
    # The embedded interpreter's ._pth omits the directory of the entry script.
    sys.path.insert(0,str(Path(__file__).resolve().parent))

import base_release_tools as files
from components import current_pubchem_sdf as net

APP = Path(__file__).resolve().parent
PREFIX = '/api/synonyms/v1/'
FLOOR = 15 * 1024**3


def python_executable():
    return APP/'software/runtime/python/python.exe'


def atomic(path, obj):
    path=files.safe(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp=path.with_name('.synonym-'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x',encoding='utf8') as f:
            json.dump(obj,f,ensure_ascii=False,separators=(',',':'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(path):
    with files.safe(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def checksum(cancel):
    value=net._metadata(net.SYNONYM_URL+'.md5',512,cancel).decode('ascii').strip()
    match=re.fullmatch(r'([a-fA-F0-9]{32})\s+\*?CID-Synonym-filtered\.gz',value)
    if not match:
        raise ValueError('官方同义词摘要不属于该文件。')
    return match[1].lower()


def inspect(cancel):
    md5=checksum(cancel)
    with net._open(net.SYNONYM_URL,{'Range':'bytes=0-0'},cancel) as response:
        match=re.fullmatch(r'bytes 0-0/(\d+)',response.headers.get('Content-Range',''))
        if response.status==206 and match:
            size=int(match[1])
        else:
            size=int(response.headers.get('Content-Length',0)) if response.status==200 else 0
        if not 0<size<=net._max_bytes({'name':net.SYNONYM_NAME}) or response.read(1)!=b'\x1f':
            raise ValueError('当前同义词文件探测未返回有效的 gzip 首字节与总长度。')
        return dict(files=1,bytes=size,estimated_bytes=size,md5=md5,source=net.SYNONYM_URL,
                    modified=response.headers.get('Last-Modified',''))


def build(source,sha,output,*,public_source=net.SYNONYM_URL):
    """Worker, invoked in the bundled portable Python for one immutable source."""
    import duckdb
    import synonym_materials as syn
    source=files.safe(source)
    output=files.safe(output)
    if digest(source)!=sha:
        raise ValueError('同义词原料发生变化。')
    output.mkdir(exist_ok=False)
    index=output/'index'
    # A Parquet writer buffers a row group for each open partition. Stage one
    # hex digit at a time so the complete source never needs 256 live writers.
    with duckdb.connect(config={'threads':1,'autoinstall_known_extensions':False,
                                'autoload_known_extensions':False}) as db:
        db.execute("SET memory_limit='768MB'")
        db.execute("SET temp_directory="+syn.q(str(output/'scratch')))
        db.execute("SET max_temp_directory_size='4GB'")
        db.execute('SET partitioned_write_max_open_files=16')
        db.execute('SET partitioned_write_flush_threshold=16384')
        db.execute('SET preserve_insertion_order=true')
        source_rows=("SELECT cid,synonym,lower(synonym) lookup_key,substr(md5(lower(synonym)),1,2) bucket "
              "FROM read_csv("+syn.q(str(source))+",delim='\t',header=false,columns={'cid':'BIGINT','synonym':'VARCHAR'},"
              "quote='',escape='',compression='gzip')")
        index.mkdir()
        with tempfile.TemporaryDirectory(prefix='partition-',dir=output) as tmp:
            work=Path(tmp)
            coarse=work/'coarse'
            input_count=db.execute('COPY (SELECT *,left(bucket,1) AS prefix FROM ('+source_rows+
                ')) TO '+syn.q(coarse)+' (FORMAT PARQUET,COMPRESSION ZSTD,PARTITION_BY(prefix),ROW_GROUP_SIZE 16384)').fetchone()[0]
            for part in sorted(coarse.iterdir()):
                split=work/'split'
                db.execute('COPY (SELECT cid,synonym,lookup_key,bucket FROM read_parquet('+
                    syn.q(part/'*.parquet')+',hive_partitioning=false)) TO '+syn.q(split)+
                    ' (FORMAT PARQUET,COMPRESSION ZSTD,PARTITION_BY(bucket),ROW_GROUP_SIZE 16384)')
                for bucket in split.iterdir():
                    bucket.rename(index/bucket.name)
                split.rmdir()
                shutil.rmtree(part)
        paths=sorted(index.glob('bucket=*/*.parquet'))
        checks=db.execute('SELECT bucket,count(*),count(*) FILTER (WHERE cid IS NULL OR cid<=0 OR synonym IS NULL '
                          'OR synonym=\'\' OR lookup_key<>lower(synonym) OR substr(md5(lookup_key),1,2)<>bucket) '
                          'FROM read_parquet(?,hive_types={\'bucket\':VARCHAR}) GROUP BY bucket',
                          [str(index/'bucket=*'/'*.parquet')]).fetchall()
        if not checks or any(bad or not re.fullmatch('[0-9a-f]{2}',bucket) for bucket,_,bad in checks):
            raise ValueError('生成的同义词索引未通过字段与分桶检查。')
        rows=sum(n for _,n,_ in checks)
        if input_count!=rows:
            raise ValueError('原料行数和重建索引的记录总数不一致。')
    ledger=output/'synonym-index-ledger.jsonl.gz'
    size=0
    with gzip.open(ledger,'xt',encoding='utf8',newline='\n') as f:
        for p in paths:
            n=p.stat().st_size
            size+=n
            f.write(json.dumps({'relative_path':p.relative_to(index).as_posix(),'bytes':n,'sha256':digest(p)},
                               separators=(',',':'))+'\n')
    binding={'schema':'rebuilt-source-synonym-index-binding-v1','index_root':'index','files':len(paths),
             'source_rows':rows,'bytes':size,'file_ledger':ledger.name,'file_ledger_sha256':digest(ledger),
             'source_original_sha256':sha,'public_source':public_source}
    if public_source is None:
        # Small user-supplied datasets need not occupy all 256 partitions.
        binding['bucket_rows']={bucket:count for bucket,count,_ in checks}
    atomic(output/'synonym-binding.json',binding)
    return binding


def source_pointer(home):
    return files.safe(Path(home)/'user/config/pubchem-synonyms-current.json')


def local_plan(target):
    parent=files.safe(Path(target)/'current-pubchem-synonyms')
    choices=[]
    if parent.is_dir():
        for folder in parent.iterdir():
            if re.fullmatch('[a-f0-9]{32}',folder.name):
                path=files.safe(folder/net.SYNONYM_NAME)
                if path.is_file():
                    choices.append(path)
    if not choices:
        raise ValueError('所选资料目录中未找到已完整下载的 CID-Synonym-filtered.gz。请检查原资料存放位置。')
    if len(choices)!=1:
        raise ValueError('找到多版同义词原件，已保留所有版本。请先选择一个资料库。')
    path=choices[0]
    return {'md5':path.parent.name,'bytes':path.stat().st_size,'estimated_bytes':0,'local_retest':True}


def install(home,target,cancel,emit,*,plan=None):
    md5=plan['md5'] if plan is not None else checksum(cancel)
    if not re.fullmatch('[a-f0-9]{32}',md5):
        raise ValueError('同义词版本校验值无效。')
    root=files.safe(Path(target)/'current-pubchem-synonyms'/md5)
    root.mkdir(parents=True,exist_ok=True)
    if not (root/'query').is_dir() and shutil.disk_usage(root).free<FLOOR+10*1024**3:
        raise OSError('同义词原料与索引需要至少 10 GiB 工作空间，另需保留 15 GiB。')
    if plan and plan.get('local_retest'):
        path=files.safe(root/net.SYNONYM_NAME)
        emit({'phase':'核验已有同义词原件','object':path.name})
        sha,actual_md5=net._digests(path,cancel)
        if actual_md5!=md5:
            raise ValueError('已有原件与上次安装的版本摘要不一致。')
    else:
        with concurrent.futures.ThreadPoolExecutor(net.MAX_TRANSFER_STREAMS) as pool:
            path,sha=net.download({'name':net.SYNONYM_NAME,'md5':md5},root,pool,cancel,emit)
        if checksum(cancel)!=md5:
            raise ValueError('下载期间 PubChem 同义词版本已改变。请重新运行检查。')
    final=files.safe(root/'query')
    bp=final/'synonym-binding.json'
    if not final.exists():
        emit({'phase':'构建当期同义词查询索引','object':path.name})
        with tempfile.TemporaryDirectory(prefix='.synonym-',dir=root) as t:
            dest=Path(t)/'query'
            py=python_executable()
            proc=subprocess.Popen([str(py),'-B','-X','utf8',str(Path(__file__).resolve()),str(path),sha,str(dest)],
                                  stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while True:
                    try:
                        _,err=proc.communicate(timeout=2)
                        break
                    except subprocess.TimeoutExpired:
                        cancel()
                if proc.returncode:
                    raise RuntimeError(err.decode('utf8','replace').strip() or f'同义词索引进程退出码 {proc.returncode}')
                files.safe(dest).rename(final)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait()
    binding=json.loads(files.safe(bp).read_bytes())
    if (binding.get('file_ledger')!='synonym-index-ledger.jsonl.gz'
            or binding.get('index_root')!='index' or binding['source_original_sha256']!=sha
            or digest(final/binding['file_ledger'])!=binding['file_ledger_sha256']):
        raise ValueError('同义词生成回执与本轮原料不匹配。')
    # Check one real source claim through the same consumer used for normal
    # requests before committing. A matching CID may be on a later page.
    with gzip.open(path,'rt',encoding='utf8') as source:
        first=source.readline().rstrip('\r\n').split('\t',1)
    if len(first)!=2:
        raise ValueError('官方同义词首行缺字段。')
    tested=invoke(bp,'query',{'term':first[1],'normalization':'index_duckdb_lower','limit':1000})
    if not tested.get('matches'):
        raise ValueError('同义词查询读取器未能从新索引找回原料首条名称。')
    pin={'binding':str(bp),'binding_sha256':digest(bp),'source_sha256':sha,'source_md5':md5}
    from local_library_discovery import remember_choice, save
    remember_choice(Path(home), Path(target))
    atomic(source_pointer(home),pin)
    save(Path(home)/'user/config/discovered-synonyms.json',pin)
    return dict(id='current-synonym-source',group='binding',scope='synonym-source',label='PubChem 当前同义词索引',
                status='verified',reason=f"已绑定 {binding['source_rows']:,} 条名称关系并实测本机查询。",
                path=str(bp),sha256=pin['binding_sha256'],binding_saved=True,files=binding['files'],
                source_rows=binding['source_rows'],query_acceptance=True)


def first_term(bp):
    """Probe a real row even for a small index or one without the original gzip."""
    import duckdb
    with gzip.open(files.safe(bp.parent/'synonym-index-ledger.jsonl.gz'),'rt',encoding='utf8') as ledger:
        row=json.loads(ledger.readline(4096))
    rel=row['relative_path']
    if not re.fullmatch(r'bucket=[a-f0-9]{2}/data_[0-9]+\.parquet',rel):
        raise ValueError('同义词分桶文件名无效。')
    parquet=files.safe(bp.parent/'index'/rel)
    with duckdb.connect(config={'threads':1,'autoinstall_known_extensions':False,
                                'autoload_known_extensions':False,'temp_directory':''}) as db:
        result=db.execute('SELECT synonym FROM read_parquet(?) LIMIT 1',[str(parquet)]).fetchone()
    if not result or not result[0]:
        raise ValueError('索引没有可供回读的名称。')
    return result[0]


def invoke(bp,action,payload,*,interpreter=None):
    py=interpreter or python_executable()
    worker=APP/'addons/synonym-source/synonym_worker.py'
    # Isolated worker supplies its original read-only guard and result contracts.
    # DuckDB initializes Python scalar types lazily. Import the standard library
    # before the worker confines reads to the package and selected index.
    bootstrap = ("import datetime, decimal, uuid, runpy, sys; "
                 "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
    p=subprocess.run([str(py),'-I','-B','-X','utf8','-c',bootstrap,str(worker),
                      '--binding',str(bp),'--package',str(APP)],
                     input=json.dumps({'action':action,'payload':payload}).encode(),capture_output=True,timeout=120,
                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        reply=json.loads(p.stdout)
    except ValueError:
        raise RuntimeError('同义词读取进程未返回有效结果。') from None
    if p.returncode or not reply.get('ok'):
        raise ValueError(str(reply.get('error','同义词查询失败。')))
    return reply['value']


def spreadsheet_csv(data):
    """Keep JSON claims verbatim and protect spreadsheet cells in exported CSV."""
    output=io.StringIO(newline='')
    writer=csv.writer(output,lineterminator='\r\n')
    for row in csv.reader(io.StringIO(data,newline='')):
        writer.writerow(["'"+s if s.lstrip().startswith(('=','+','-','@')) else s for s in row])
    return output.getvalue()


def serve(h,home):
    u=urlsplit(h.path)
    action=u.path.removeprefix(PREFIX)
    from local_library_discovery import selected_pin
    pin=selected_pin(home)
    if not pin:
        return False
    bp=files.safe(Path(pin['binding']))
    if (bp.name!='synonym-binding.json' or bp.parent.name!='query'
            or bp.parent.parent.name!=pin['source_md5'] or bp.parent.parent.parent.name!='current-pubchem-synonyms'
            or digest(bp)!=pin['binding_sha256']):
        raise ValueError('同义词版本登记有变化。')
    doc=json.loads(bp.read_bytes())
    if action=='status':
        data={'state':'explicit_local_derived_index_bound','rows':doc['source_rows'],'files':doc['files'],
              'source_original_sha256':doc['source_original_sha256'],'query_health_checked':False,
              'reader_checked_at_install':True,
              'normalization_modes':['legacy_python_lower','index_duckdb_lower'],'export_scope':'requested_page',
              'source_name_claim_not_identity_adjudication':True,'default_resolver_changed':False}
    elif action in ('query','export','lookup','lookup.csv'):
        if h.command=='POST':
            n=int(h.headers.get('Content-Length','0'))
            if not 0<n<=65536:raise ValueError('请求长度无效。')
            payload=json.loads(h.rfile.read(n))
        elif h.command=='GET':
            payload={k:v[0] for k,v in parse_qs(u.query,keep_blank_values=True).items()}
            for k in ('limit','offset'):
                if k in payload:payload[k]=int(payload[k])
        else:raise ValueError('不支持的同义词请求。')
        if action=='lookup':
            page='<meta charset="utf-8"><title>PubChem 同义词查询</title><p><a href="/?section=download&amp;view=1&amp;tab=data">返回资料库</a></p><h1>PubChem 同义词查询</h1><form><label>名称 <input name="term" required></label> <button>查询</button></form>'
            if payload.get('term'):
                value=invoke(bp,'query',payload)
                page+='<p>匹配 '+str(value['total_matching_derived_rows'])+' 条，显示当前页。</p><ul>'+''.join(
                      '<li>CID '+str(x['cid'])+' · '+html.escape(x['synonym'])+'</li>' for x in value['matches'])+'</ul>'
                page+='<a href="lookup.csv?'+html.escape(urlencode(payload),quote=True)+'">导出当前页 CSV</a>'
            h.send(200,page.encode(),'text/html; charset=utf-8')
            return True
        if action=='lookup.csv':
            value=invoke(bp,'export',payload)
            h.send(200,spreadsheet_csv(value['csv']).encode('utf-8-sig'),'text/csv; charset=utf-8',download='synonym-records.csv')
            return True
        data=invoke(bp,action,payload)
        if action=='export':
            data['csv']=spreadsheet_csv(data['csv'])
    else:return False
    h.send(200,json.dumps(data,ensure_ascii=False).encode(),'application/json; charset=utf-8')
    return True


if __name__=='__main__':
    sys.path.insert(0,str(APP/'addons/originals/vendor'))
    build(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),
          public_source=None if sys.argv[4:]==['--local'] else net.SYNONYM_URL)
