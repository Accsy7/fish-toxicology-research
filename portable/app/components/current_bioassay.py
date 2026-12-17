"""Fetch, index and query the current, public BioAssay activity and catalogue snapshot."""
import concurrent.futures
import csv
import hashlib
import html
import io
import json
import os
import re
import shutil
import tempfile
import zlib
from pathlib import Path
from urllib.parse import parse_qs,urlsplit

from . import current_pubchem_sdf as net
from .current_bioassay_worker import ACTIVITY_FIELDS,ASSAY_FIELDS,BUCKETS

ROUTE='/api/pubchem-bioassay/'
STATE='pubchem-bioassay-current.json'


def inspect(cancel_check=lambda:None):
    url=net.BIO_BASE+'checksum.md5'
    def read():
        entries={}
        for line in net._metadata(url,32768,cancel_check).decode('ascii').splitlines():
            match=re.fullmatch(r'([a-fA-F0-9]{32})\s+\*?(\S+)',line)
            if match and match[2] in net.BIO_NAMES:
                if match[2] in entries:raise ValueError('官方 BioAssay 清单含重复对象。')
                entries[match[2]]=match[1].lower()
        if set(entries)!=set(net.BIO_NAMES):raise ValueError('官方 BioAssay 清单缺少活动表、目录或撤销清单。')
        return entries
    md5s=read()
    def probe(name):
        entry=dict(name=name,md5=md5s[name])
        with net._open(net.BIO_BASE+name,{'Range':'bytes=0-8191'},cancel_check) as response:
            span=re.fullmatch(r'bytes 0-(\d+)/(\d+)',response.headers.get('Content-Range',''))
            size=int(span[2]) if response.status==206 and span else (
                int(response.headers.get('Content-Length',0)) if response.status==200 else 0)
            if not 0<size<=net._max_bytes(entry) or (span and int(span[1])!=min(8191,size-1)):
                raise ValueError('PubChem BioAssay 探测未得到有效的文件边界。')
            header=zlib.decompressobj(31).decompress(response.read(min(8192,size)),16384).partition(b'\n')[0]
            expected={'bioactivities.tsv.gz':ACTIVITY_FIELDS,'bioassays.tsv.gz':ASSAY_FIELDS,
                      'RevokedAids.gz':('BioAssay AID',)}[name]
            if tuple(header.rstrip(b'\r').decode('utf-8-sig').split('\t'))!=expected:
                raise ValueError('PubChem 当前官方表头与安装器读取格式不符：'+name)
            entry.update(bytes=size,modified=response.headers.get('Last-Modified',''))
        return entry
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        entries=list(pool.map(probe,net.BIO_NAMES))
    if md5s!=read():raise ValueError('PubChem BioAssay 本轮版本已变更，请重新开始。')
    return dict(schema=1,snapshot_id=net._identity(entries),entries=entries,
                files=len(entries),bytes=sum(e['bytes'] for e in entries),source=url)


def identity(path):
    s=net._safe(path).stat()
    return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns]


def state_file(home):
    return net._safe(Path(home)/'user/config'/STATE)


def index_members(folder):
    return [folder/'assays.parquet',folder/'revoked.parquet',
            *sorted((folder/'activities').glob('cid_bucket=*/*.parquet'))]


def install(home,target,cancel_check,emit_progress,*,plan=None,fetch=None):
    from .native_build import APP,brief,execute
    snap=plan or inspect(cancel_check)
    root=net._safe(Path(target)/'current-bioassay'/snap['snapshot_id'])
    raw=net._safe(root/'raw')
    raw.mkdir(parents=True,exist_ok=True)
    generations=root/'query-v1'
    config=state_file(home)
    rows={}
    with concurrent.futures.ThreadPoolExecutor(net.MAX_TRANSFER_STREAMS) as network:
        for entry in snap['entries']:
            cancel_check()
            path,sha=(fetch(entry,raw) if fetch else net.download(entry,raw,network,cancel_check,emit_progress))
            sig=identity(path)
            if sig[2]!=entry['bytes']:raise ValueError('BioAssay 本地长度与上游清单不一致。')
            rows[entry['name']]=dict(sha256=sha,identity=sig)
    if not net._safe(generations).exists():
        if shutil.disk_usage(root).free<net.FLOOR+snap['bytes']*5:
            raise OSError('当前 BioAssay 活性分区建库的磁盘空间不足。')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            work=Path(tmp)
            stage=work/'query-v1'
            stage.mkdir()
            emit_progress(dict(phase='构建当前活性表与测定目录',object='bioactivities.tsv.gz'))
            log=work/'build.log'
            code=execute(Path(__file__).with_name('current_bioassay_worker.py'),[APP,raw,stage],log,cancel_check)
            if code:raise ValueError('当前活性表建库失败：'+brief(log))
            members=index_members(stage)
            pins={}
            for path in members:
                cancel_check()
                rel=path.relative_to(stage).as_posix()
                digest=hashlib.sha256()
                with path.open('rb') as f:
                    while block:=f.read(4*1024**2):
                        cancel_check()
                        digest.update(block)
                pins[rel]=dict(identity=identity(path),sha256=digest.hexdigest())
            proof=dict(schema=1,snapshot=snap,originals=rows,indexes=pins,
                       rows=json.loads((stage/'rows.json').read_bytes()))
            net._atomic(stage/'receipt.json',proof)
            os.rename(stage,generations)
    proof_file=net._safe(generations/'receipt.json')
    proof_raw=proof_file.read_bytes()
    proof=json.loads(proof_raw)
    if proof['snapshot']!=snap or proof['originals']!=rows or any(
            identity(generations/k)!=v['identity'] for k,v in proof['indexes'].items()):
        raise ValueError('已安装的 BioAssay 分区或原件发生变化。')
    cancel_check()
    config.parent.mkdir(parents=True,exist_ok=True)
    net._atomic(config,dict(root=str(root),snapshot_id=snap['snapshot_id'],
                            receipt_sha256=hashlib.sha256(proof_raw).hexdigest()))
    return dict(id='pubchem-bioassay-current',label='当前 PubChem 活性表与测定目录',status='verified',
                path=str(generations),receipt=str(proof_file),files=len(proof['indexes']),
                reason=f"已核验并登记 {proof['rows']['activities']:,} 条官方活性记录、"
                       f"{proof['rows']['assays']:,} 条测定目录及 {proof['rows']['revoked']:,} 个撤销编号。")


def read_index(home):
    cfg=json.loads(state_file(home).read_bytes())
    root=net._safe(Path(cfg['root']))
    if (root.parent.name!='current-bioassay' or root.name!=cfg['snapshot_id']
            or not re.fullmatch('[a-f0-9]{64}',root.name)):
        raise ValueError('BioAssay 当前版本登记无效。')
    folder=net._safe(root/'query-v1')
    data=net._safe(folder/'receipt.json').read_bytes()
    if hashlib.sha256(data).hexdigest()!=cfg['receipt_sha256']:
        raise ValueError('BioAssay 查询登记回执已变化。')
    proof=json.loads(data)
    if proof['snapshot']['snapshot_id']!=root.name or net._identity(proof['snapshot']['entries'])!=root.name:
        raise ValueError('BioAssay 查询版本不匹配。')
    return folder,proof


def index_path(folder,proof,rel):
    p=folder/rel
    if identity(p)!=proof['indexes'][rel]['identity']:raise ValueError('查询分区在核验后发生变化。')
    return str(p)


def query(db,folder,proof,kind,value,offset=0,limit=None):
    field={'aid':'AID','cid':'CID'}[kind]
    base='activities/' if kind=='aid' else f'activities/cid_bucket={value%BUCKETS}/'
    parts=[index_path(folder,proof,k) for k in proof['indexes'] if k.startswith(base) and
           re.fullmatch(r'activities/cid_bucket=-?\d+/[A-Za-z0-9_\-]+\.parquet',k)]
    if not parts:
        # A CID bucket can be absent in a small snapshot: preserve typed empty columns.
        sample=next(k for k in proof['indexes'] if k.startswith('activities/'))
        parts=[index_path(folder,proof,sample)]
    params=[parts,str(value),index_path(folder,proof,'assays.parquet'),index_path(folder,proof,'revoked.parquet')]
    sql=f"""WITH matched AS (SELECT * FROM read_parquet(?,hive_partitioning=false) WHERE "{field}"=?),
            annotated AS (SELECT a.*,m."BioAssay Name",m."Source Name",m.support_type,r.AID IS NOT NULL AS revoked,
            regexp_matches(coalesce(a."Activity Name",''),'(?i)(predicted|QSAR|in silico|docking score)') AS predicted_activity
            FROM matched a LEFT JOIN read_parquet(?) m ON a.AID=m.AID
            LEFT JOIN read_parquet(?) r ON a.AID=r.AID)
            SELECT *, CASE WHEN revoked THEN 'revoked'
                     WHEN predicted_activity OR support_type='model_prediction' THEN 'excluded_prediction'
                     WHEN support_type='experimental' THEN 'experimental_observation'
                     WHEN support_type IS NULL THEN 'metadata_not_available'
                     ELSE 'source_activity_annotation' END AS assertion_kind
            FROM annotated ORDER BY source_row"""
    if limit is not None:
        sql+=' LIMIT ? OFFSET ?'
        params.extend([limit,offset])
    return db.execute(sql,params)


def csv_chunks(cursor,proof):
    stream=io.StringIO(newline='')
    writer=csv.writer(stream)
    source=net.BIO_BASE+'bioactivities.tsv.gz'
    version=proof['snapshot']['snapshot_id']
    writer.writerow([col[0] for col in cursor.description]+['source_url','snapshot_id'])
    yield stream.getvalue().encode('utf-8-sig')
    while rows:=cursor.fetchmany(512):
        stream.seek(0)
        stream.truncate()
        writer.writerows((*row,source,version) for row in rows)
        yield stream.getvalue().encode('utf8')


def page(text,kind='cid',value=''):
    return ('''<!doctype html><html lang="zh"><meta charset="utf-8"><title>PubChem 生物活性</title>
    <style>body{font:16px system-ui;margin:3vh auto;padding:1rem;max-width:92rem}table{border-collapse:collapse}td,th{padding:.4em;border-bottom:1px solid #ddd;text-align:left}small{color:#495967}</style>
    <p><a href="/?section=download&amp;view=1&amp;tab=data">返回数据与版本</a></p>
    <h1>PubChem 生物活性</h1><form><label>查询方式 <select name="kind">'''
    +''.join('<option value="'+k+'"'+(' selected' if k==kind else '')+'>'+k.upper()+'</option>' for k in ('cid','aid'))
    +'</select></label> <label>编号 <input required name="id" pattern="[0-9]+" value="'+str(value)+'"></label> <button>查询</button></form>'+text+'</html>').encode('utf8')


def serve(h,home):
    import duckdb
    url=urlsplit(h.path)
    export=url.path==ROUTE+'records.csv'
    if h.command!='GET' or url.path not in (ROUTE,ROUTE+'records.csv'):return False
    if not state_file(home).is_file():
        h.send(404,page('<p>请先安装当前 PubChem 生物活性资料。</p>'),'text/html; charset=utf-8')
        return True
    folder,proof=read_index(home)
    args=parse_qs(url.query,max_num_fields=3,keep_blank_values=True)
    kind=args.get('kind',['cid'])[0]
    value=args.get('id',[''])[0]
    offset=args.get('offset',['0'])[0]
    if (set(args)-{'kind','id','offset'} or any(len(v)!=1 for v in args.values()) or
            kind not in ('aid','cid') or not re.fullmatch(r'\d{1,10}',offset) or
            ((value or export) and not re.fullmatch(r'[1-9]\d{0,11}',value))):
        h.send_error(400)
        return True
    summary=(f"<p>当前官方快照含 {proof['rows']['activities']:,} 条活性记录与 "
             f"{proof['rows']['assays']:,} 条测定目录。记录类型来自测定名称、测定类型及撤销清单。"
             "导出包含原表行号和来源。</p>")
    if not value:
        h.send(200,page(summary),'text/html; charset=utf-8')
        return True
    link=f'?kind={kind}&amp;id={value}'
    with duckdb.connect(config={'threads':2,'autoinstall_known_extensions':False,'autoload_known_extensions':False}) as db:
        if export:
            h.stream_csv(csv_chunks(query(db,folder,proof,kind,int(value)),proof),download='bioassay-records.csv')
            return True
        if kind=='aid':
            meta=db.execute('SELECT "BioAssay Name","Source Name","Gene IDs","Protein Accessions" FROM read_parquet(?) WHERE AID=?',
                           [index_path(folder,proof,'assays.parquet'),value]).fetchone()
            revoked=db.execute('SELECT count(*) FROM read_parquet(?) WHERE AID=?',
                               [index_path(folder,proof,'revoked.parquet'),value]).fetchone()[0]
            if meta:
                summary+='<p>测定目录　'+html.escape(' · '.join(str(t) for t in meta if t))+'</p>'
            if revoked:summary+='<p>此 AID 已由提交方撤销。</p>'
        c=query(db,folder,proof,kind,int(value),int(offset),51)
        names=[x[0] for x in c.description]
        rows=c.fetchall()
    wanted={'source_row':'原表行号','AID':'AID','SID':'SID','CID':'CID','Activity Outcome':'活性结果',
            'Activity Name':'终点','Activity Qualifier':'限定符','Activity Value':'数值','Activity Unit':'单位',
            'Protein Accession':'蛋白登录号','Gene ID':'Gene ID','assertion_kind':'记录类型'}
    descriptions={'revoked':'已撤销','excluded_prediction':'预测记录','experimental_observation':'实验观测',
                  'metadata_not_available':'测定目录未收录','source_activity_annotation':'来源活性注释'}
    if rows:
        summary+='<p><a href="records.csv'+link+'">导出全部匹配记录（CSV）</a></p><table><thead><tr>'
        summary+=''.join('<th>'+col+'</th>' for col in wanted.values())+'</tr></thead><tbody>'
        for row in rows[:50]:
            values=dict(zip(names,row))
            values['assertion_kind']=descriptions[values['assertion_kind']]
            summary+='<tr>'+''.join('<td>'+html.escape(str(values[k]) if values[k] is not None else '')+'</td>' for k in wanted)+'</tr>'
        summary+='</tbody></table>'
    else:summary+='<p>当前快照中没有匹配的活性记录。</p>'
    if int(offset):summary+=f' <a href="{link}&amp;offset={max(0,int(offset)-50)}">上一页</a>'
    if len(rows)>50:summary+=f' <a href="{link}&amp;offset={int(offset)+50}">下一页</a>'
    h.send(200,page(summary,kind,value),'text/html; charset=utf-8')
    return True
