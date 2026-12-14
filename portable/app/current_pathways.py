"""Current zebrafish pathway hierarchy and GO annotations from Reactome and EMBL-EBI."""
import concurrent.futures
import csv
import gzip
import hashlib
import html
import io
import json
import os
import re
import sqlite3
import shutil
import tempfile
import urllib.request
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode, parse_qs, urlsplit

import base_release_tools as files
from rebuild_pathway_sources import module
from current_synonyms import atomic, digest
from current_sdf_reader import stamp
from sources.library_download import retry_transfer

APP=Path(__file__).resolve().parent
NATIVE=APP/'addons/reactome-goa/native'
VERSION_URL='https://reactome.org/ContentService/data/database/version'
GO_URL='https://ftp.ebi.ac.uk/pub/databases/GO/goa/ZEBRAFISH/goa_zebrafish.gaf.gz'
PREFIX='/api/pathways-current/'


def request(url,headers):
    if url not in (VERSION_URL,GO_URL) and not re.fullmatch(r'https://download\.reactome\.org/[0-9]+/ReactomePathways(?:Relation)?\.txt',url):
        raise ValueError('通路文件不属于已登记的官方源。')
    r=urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'FishToxicology-Source-Check/1','Accept-Encoding':'identity',**headers}),timeout=40)
    if r.url!=url:
        r.close()
        raise ValueError('通路来源发生未登记的跳转。')
    return r


def inspect(cancel):
    def probe_release():
        with request(VERSION_URL,{}) as r:
            release=r.read(10).decode('ascii').strip()
        if not re.fullmatch('[0-9]{1,5}',release):
            raise ValueError('Reactome 未返回正常版本号。')
        return release
    release=retry_transfer(probe_release,cancel,lambda *a:None)
    inputs={'directory':f'https://download.reactome.org/{release}/ReactomePathways.txt',
            'hierarchy':f'https://download.reactome.org/{release}/ReactomePathwaysRelation.txt','goa':GO_URL}
    def stat_item(item):
        key,url=item
        def probe():
            cancel()
            with request(url,{'Range':'bytes=0-0'}) as r:
                cr=re.fullmatch(r'bytes 0-0/(\d+)',r.headers.get('Content-Range',''))
                if r.status==206 and cr: length=int(cr[1])
                elif r.status==200: length=int(r.headers.get('Content-Length','0'))
                else:raise ValueError('通路源长度不可核验。')
                if not 0<length<=64*1024**2 or not r.read(1):
                    raise ValueError('通路源长度超限或为空。')
                modified=r.headers.get('Last-Modified')
                etag=r.headers.get('ETag')
                if not (modified or etag):raise ValueError('上游未提供本次输入的版本标识。')
                return key,dict(url=url,bytes=length,modified=modified,etag=etag)
        return retry_transfer(probe,cancel,lambda *a:None)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        items=dict(pool.map(stat_item,inputs.items()))
    identity=hashlib.sha256(json.dumps(items,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return dict(files=3,estimated_bytes=sum(x['bytes'] for x in items.values()),release=release,snapshot_id=identity,inputs=items)


def _fetch(item,path,cancel,progress):
    def copy():
        cancel()
        headers={'If-Match':item['etag']} if item['etag'] and not item['etag'].startswith('W/') else {}
        if item['modified']:headers['If-Unmodified-Since']=item['modified']
        with request(item['url'],headers) as r, path.open('wb') as out:
            if r.status!=200 or any(v and r.headers.get(h)!=v for h,v in [('ETag',item['etag']),('Last-Modified',item['modified'])]):
                raise ValueError('通路或 GOA 来源在预检后换版。')
            total=0
            progress(0)
            while chunk:=r.read(256*1024):
                cancel()
                total+=len(chunk)
                if total>item['bytes']:raise ValueError('通路来源超出已登记的长度。')
                out.write(chunk)
                progress(total)
            if total!=item['bytes']:raise EOFError('通路来源未完整取得。')
        return digest(path)
    return retry_transfer(copy,cancel,lambda *a:None)


def build(plan,root,cancel,emit,*,fetch=None):
    root=files.safe(root)
    pathway=root/'reactome'
    pathway.mkdir()
    (pathway/'raw').mkdir()
    raw={k:(root/'goa-in.gaf.gz' if k=='goa' else pathway/'raw'/v['url'].split('/')[-1]) for k,v in plan['inputs'].items()}
    transferred={k:0 for k in raw}
    def obtain(key):
        if fetch:
            return key,fetch(key,plan['inputs'][key],raw[key])
        return key,_fetch(plan['inputs'][key],raw[key],cancel,lambda n: transferred.update({key:n}))
    with concurrent.futures.ThreadPoolExecutor(1 if fetch else 3) as pool:
        checksums={}
        pending={pool.submit(obtain,key) for key in raw}
        last=-1
        while pending:
            done,pending=concurrent.futures.wait(pending,timeout=1,return_when=concurrent.futures.FIRST_COMPLETED)
            cancel()
            for future in done:
                key,checksums_for_key=future.result()
                checksums[key]=checksums_for_key
            transferred_bytes=sum(transferred.values())
            if fetch is None and transferred_bytes!=last:
                emit(dict(phase='download',object='Reactome 通路与 GOA',object_bytes=transferred_bytes,
                          object_total=plan['estimated_bytes']))
                last=transferred_bytes
    native=NATIVE/'reactome-directory'
    parser=module(native/'reactome_parser.py')
    desc=json.loads((native/'component-manifest.json').read_bytes())['descriptor']
    desc['parser_sha256']=digest(native/'reactome_parser.py')
    desc['source_release']=plan['release']
    desc['source_assets']=[]
    desc['rights']={'purpose':'local_research_only','redistribution_admitted':False,
                    'source':'https://reactome.org/license','attribution':'Reactome release '+plan['release']}
    assets={}
    for key,role in [('directory','pathways'),('hierarchy','hierarchy')]:
        item=plan['inputs'][key]; sha=checksums[key]
        asset={'role':role,'archive_member':plan['release']+'/'+raw[key].name,'source_url':item['url'],'sha256':sha}
        desc['source_assets'].append(asset)
        assets[key]={**asset,'expected_bytes':item['bytes'],'expected_sha256':sha}
    limits=dict(max_lines_per_file=100000,max_line_bytes=100000,max_selected_pathways=10000,max_selected_edges=16000)
    with raw['directory'].open('rb') as f:
        paths,ids,path_counts=parser.convert_pathway_directory(f,assets['directory'],desc,limits)
    with raw['hierarchy'].open('rb') as f:
        edges,edge_counts=parser.convert_hierarchy(f,assets['hierarchy'],paths,ids,limits)
    for p in paths:
        p['record_id']='Reactome:'+plan['release']+':directory:'+p['provider_id']
        p['source_release']=plan['release']
    for e in edges:
        e['record_id']='Reactome:'+plan['release']+':parent_of:'+e['parent_id']+':'+e['child_id']
    with closing(sqlite3.connect(pathway/'component.sqlite3')) as db:
        parser.write_component(db,paths,edges,desc)
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('通路数据库未通过完整性核验。')
    emit(dict(phase='构建 GOA 斑马鱼本地注释库',object=raw['goa'].name))
    # The GOA contract preserves all original rows and their polarity; count
    # the actual current input instead of borrowing the former snapshot count.
    total=0
    with gzip.open(raw['goa'],'rb') as f:
        for i,line in enumerate(f):
            if i%4096==0:cancel()
            total+=not line.startswith(b'!')
    go=module(NATIVE/'goa/tools/source_component.py')
    go.build(raw['goa'],root/'goa',checksums['goa'],total)
    # build() retained and rehashed this same input under goa/raw.
    raw['goa'].unlink()
    files_used=[pathway/'component.sqlite3',raw['directory'],raw['hierarchy'],root/'goa/data.sqlite3',
                root/'goa/raw/source.gaf.gz',root/'goa/module.json']
    proof={str(p.relative_to(root).as_posix()):{'bytes':p.stat().st_size,'sha256':digest(p)} for p in files_used}
    sample=go.query(root/'goa',limit=1)
    if not sample['matches'] or not paths or not edges:raise ValueError('实际 GOA 或通路查询无可读记录。')
    detail=go.record(root/'goa',sample['matches'][0]['assertion_key'])
    if not detail['source_verified']:raise ValueError('GOA 原文定位失败。')
    return dict(schema=1,plan=plan,files=proof,pathways=len(paths),relations=len(edges),source_rows=total,
                distinct_assertions=sample['total_matching_assertions'],first_pathway=paths[0]['provider_id'],
                first_go=sample['matches'][0]['go_id'])


def pointer(home):
    return files.safe(home/'user/config/pathways-current-reader.json')


def install(home,target,cancel,emit,*,plan=None,fetch=None):
    plan=plan or inspect(cancel)
    base=files.safe(target/'current-pathways')
    base.mkdir(parents=True,exist_ok=True)
    final=files.safe(base/plan['snapshot_id'])
    if not final.exists():
        if shutil.disk_usage(base).free<16*1024**3:raise OSError('通路组件需要约 1 GiB 的工作空间和 15 GiB 的磁盘保留空间。')
        with tempfile.TemporaryDirectory(prefix='.pathways-',dir=base) as temp:
            root=Path(temp)/'build'
            root.mkdir()
            emit(dict(phase='取得通路目录、层级与 GOA 原件',object='Reactome '+plan['release']))
            proof=build(plan,root,cancel,emit,fetch=fetch)
            if inspect(cancel)['snapshot_id']!=plan['snapshot_id']:
                raise ValueError('来源在本轮构建期间更新，请重新开始此组件安装。')
            atomic(root/'generation.json',proof)
            cancel()
            root.rename(final)
    proof=json.loads(files.safe(final/'generation.json').read_bytes())
    if proof['plan']!=plan:raise ValueError('通路输入登记不符。')
    identities={}
    for rel,check in proof['files'].items():
        p=files.safe(final/rel);cancel()
        ident=stamp(p)
        if not p.is_relative_to(final) or ident[2]!=check['bytes'] or digest(p)!=check['sha256'] or stamp(p)!=ident:
            raise ValueError('通路或 GOA 文件变化。')
        identities[rel]=ident
    atomic(pointer(home),dict(root=str(final),proof_sha256=digest(final/'generation.json'),identities=identities))
    return dict(id='current-pathways',status='verified',group='binding',scope='reactome-goa',binding_saved=True,
                label='Reactome 与 GOA 当前版',reason=f"Reactome v{plan['release']}，{proof['pathways']:,} 条斑马鱼通路、{proof['relations']:,} 条层级关系；GOA {proof['source_rows']:,} 条原始注释。",
                path=str(final/'generation.json'),sha256=digest(final/'generation.json'),files=len(proof['files']),
                query_acceptance=True)
def _db(root,kind):
    filename=root/('goa/data.sqlite3' if kind=='goa' else 'reactome/component.sqlite3')
    db=sqlite3.connect(files.safe(filename).resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


def _query(kind,term):
    if kind=='goa':
        sql='SELECT assertion_key,entity_id,symbol,go_id,negated,relation,evidence_code,reference_raw,annotation_date FROM assertions'
        if term.startswith('GO:'): return sql+' WHERE go_id=? ORDER BY assertion_key',[term]
        if ':' in term:return sql+' WHERE entity_id=? ORDER BY assertion_key',[term]
        if term:return sql+' WHERE symbol=? COLLATE NOCASE ORDER BY assertion_key',[term]
        return sql+' ORDER BY assertion_key',[]
    if kind=='hierarchy':
        sql='SELECT parent_id,child_id,relation,source_row,source_row_sha256 FROM pathway_hierarchy'
        if term:return sql+' WHERE parent_id=? OR child_id=? ORDER BY parent_id,child_id',[term,term]
        return sql+' ORDER BY parent_id,child_id',[]
    sql='SELECT pathway_id,name,scientific_name,source_release,source_row,source_row_sha256 FROM pathway_directory'
    if term:return sql+' WHERE pathway_id=? OR instr(lower(name),lower(?))>0 ORDER BY pathway_id',[term,term]
    return sql+' ORDER BY pathway_id',[]


def _csv(root,kind,sql,args,plan):
    with closing(_db(root,kind)) as db:
        cursor=db.execute(sql,args)
        stream=io.StringIO(newline='')
        writer=csv.writer(stream)
        writer.writerow([x[0] for x in cursor.description]+['source_url','source_snapshot'])
        yield stream.getvalue().encode('utf-8-sig')
        source=plan['inputs'][{'goa':'goa','hierarchy':'hierarchy','directory':'directory'}[kind]]['url']
        for block in iter(lambda:cursor.fetchmany(500),[]):
            stream.seek(0);stream.truncate(0)
            for row in block:writer.writerow([*row,source,plan['snapshot_id']])
            yield stream.getvalue().encode('utf8')


def serve(h,home):
    if h.command!='GET':raise ValueError('仅支持本机查询。')
    cfg=pointer(home)
    if not cfg.is_file():
        h.send(503,'尚未安装当前通路与 GOA 组件。'.encode(),'text/plain; charset=utf-8')
        return True
    pin=json.loads(cfg.read_bytes());root=files.safe(Path(pin['root']))
    gp=files.safe(root/'generation.json')
    if root.parent.name!='current-pathways' or not re.fullmatch('[0-9a-f]{64}',root.name) or digest(gp)!=pin['proof_sha256']:
        raise ValueError('通路组件登记已变化。')
    proof=json.loads(gp.read_bytes());plan=proof['plan']
    if set(pin['identities'])!=set(proof['files']) or any(stamp(root/rel)!=identity for rel,identity in pin['identities'].items()):
        raise ValueError('通路组件已登记的文件发生变化，需重新核验。')
    url=urlsplit(h.path)
    args=parse_qs(url.query,keep_blank_values=True)
    if set(args)-{'kind','term','offset','record','scope'} or any(len(v)!=1 for v in args.values()):
        raise ValueError('无效查询参数。')
    args={k:v[0] for k,v in args.items()}
    kind=args.get('kind','directory');term=args.get('term','');scope=args.get('scope','page')
    if kind not in ('directory','goa','hierarchy') or len(term)>200 or scope not in ('page','all'):
        raise ValueError('查询范围无效。')
    offset=int(args.get('offset',0))
    if not 0<=offset<=2**31-1:raise ValueError('页码无效。')
    sql,params=_query(kind,term)
    if url.path==PREFIX+'records.csv':
        if scope=='page':sql+=' LIMIT 50 OFFSET ?';params.append(offset)
        h.stream_csv(_csv(root,kind,sql,params,plan),download='pathway-records.csv')
        return True
    if url.path!=PREFIX: return False
    record=args.get('record')
    esc=lambda v:html.escape(str(v),quote=True)
    def link(fields,text):
        return '<a href="?'+esc(urlencode(fields))+'">'+esc(text)+'</a>'
    page=['<!doctype html><html lang="zh"><meta charset="utf-8"><title>Reactome 与 GOA</title>',
          '<style>body{font:16px system-ui;color:#233d4d;max-width:68rem;margin:4vh auto;padding:1rem}table{border-collapse:collapse}td,th{padding:.35em;text-align:left;border-bottom:1px solid #ddd;overflow-wrap:anywhere}pre{white-space:pre-wrap}a{color:#086e88}</style>',
          '<a href="/?section=download&amp;view=1&amp;tab=data">返回资料库</a><h1>斑马鱼通路与 GO 注释</h1>',
          f'<p>Reactome v{esc(plan["release"])} · {proof["pathways"]:,} 条通路 · {proof["relations"]:,} 条层级关系 · GOA {proof["source_rows"]:,} 条原始注释</p>',
          '<form><select name="kind">']
    for k,label in [('directory','Reactome 通路'),('hierarchy','上级与下级通路'),('goa','GO 注释')]:
        page.append('<option value="'+k+'"'+(' selected' if k==kind else '')+'>'+label+'</option>')
    page+=['</select> <label>名称或编号 <input name="term" value="'+esc(term)+'"></label> <button>查询</button></form>']
    if record:
        if kind!='goa' or not re.fullmatch('[a-f0-9]{64}',record):raise ValueError('GOA 原文标识无效。')
        go=module(NATIVE/'goa/tools/source_component.py')
        detail=go.record(root/'goa',record)
        page.append('<h2>GAF 原始行</h2><pre>'+esc('\n'.join(str(r['line_number'])+' · '+r['raw_text'] for r in detail['original_rows']))+'</pre>')
    else:
        with closing(_db(root,kind)) as db:
            cur=db.execute(sql+' LIMIT 51 OFFSET ?',params+[offset])
            fields=[r[0] for r in cur.description]
            found=cur.fetchall()
        page.append('<table><thead><tr>'+''.join('<th>'+esc(field)+'</th>' for field in fields)+'</tr></thead><tbody>')
        for r in found[:50]:
            page.append('<tr>')
            for field in fields:
                val=r[field]
                cell=link({'kind':kind,'record':val},str(val)[:14]+'…') if field=='assertion_key' else esc(val)
                page.append('<td>'+cell+'</td>')
            page.append('</tr>')
        page.append('</tbody></table>')
        if not found:page.append('<p>当前资料中没有匹配记录。</p>')
        choice={'kind':kind,'term':term}
        if offset:page.append(link({**choice,'offset':max(offset-50,0)},'上一页')+' ')
        if len(found)>50:page.append(link({**choice,'offset':offset+50},'下一页')+' ')
        page.append('<p><a href="records.csv?'+esc(urlencode({**choice,'offset':offset}))+'">导出本页 CSV</a> · <a href="records.csv?'+esc(urlencode({**choice,'scope':'all'}))+'">导出全部匹配 CSV</a></p>')
    page.append('</html>')
    h.send(200,''.join(page).encode(),'text/html; charset=utf-8')
    return True
