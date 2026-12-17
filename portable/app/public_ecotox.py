"""Install a dated release from the EPA ECOTOX public index and query all fish results."""
import concurrent.futures
import contextlib
import csv
import datetime
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile

from base_release_tools import safe
from sources.library_download import retry_transfer


INDEX = 'https://gaftp.epa.gov/ecotox/'
NAME = re.compile(r'ecotox_ascii_(\d{2}_\d{2}_\d{4})\.zip', re.ASCII)
ROUTE = '/api/ecotox-current/'
CHUNK = 2 * 1024**2
MAX_STREAMS = 6
KNOWN = {('ecotox_ascii_09_15_2026.zip',143255418,'"889e77a-65a691626c1a1"'):
         '6aba4def7d6e405e8f9f44173e4fe132013f3657bb4b5491f1fcc660fd1454b1'}
FORMAT = 1


def request(url, *, method='GET', headers=None):
    if url != INDEX and not (url.startswith(INDEX) and NAME.fullmatch(url[len(INDEX):])):
        raise ValueError('ECOTOX 下载地址不属于官方归档目录。')
    req = urllib.request.Request(url, method=method, headers={
        'Accept-Encoding': 'identity', 'User-Agent': 'FishToxicology-Data/1', **(headers or {})})
    response = urllib.request.urlopen(req, timeout=45)
    if response.geturl() != url:
        response.close()
        raise ValueError('ECOTOX 官方来源重定向，需重新核对来源。')
    return response


def inspect(cancel_check=lambda: None):
    cancel_check()
    with request(INDEX) as response:
        data = response.read(1024**2 + 1)
    if len(data) > 1024**2:
        raise ValueError('ECOTOX 官方目录超出预期长度。')
    names = re.findall(r'''(?i)href\s*=\s*["'](ecotox_ascii_\d{2}_\d{2}_\d{4}\.zip)["']''',
                       data.decode('utf8'))
    entries = [(datetime.datetime.strptime(NAME.fullmatch(n)[1], '%m_%d_%Y').date(), n) for n in names]
    if not entries:
        raise ValueError('EPA 未列出可识别的 ECOTOX 日期版本。')
    date, name = max(entries)
    cancel_check()
    with request(INDEX + name, method='HEAD') as response:
        size = int(response.headers.get('Content-Length', 0))
        tag = response.headers.get('ETag', '')
        modified = response.headers.get('Last-Modified', '')
    if not 0 < size <= 8 * 1024**3 or not (re.fullmatch(r'"[^"]+"', tag) or modified):
        raise ValueError('EPA 的 ECOTOX 归档缺少可核验的长度或版本标记。')
    return dict(name=name, date=date.isoformat(), url=INDEX+name, estimated_bytes=size, etag=tag,
                last_modified=modified, validator=tag if re.fullmatch(r'"[^"]+"', tag) else modified)


def atomic_data(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(path, cancel):
    h = hashlib.sha256()
    with path.open('rb') as src:
        while block := src.read(4 * 1024**2):
            cancel()
            h.update(block)
    return h.hexdigest()


def download(release, folder, cancel, emit):
    name, size = release['name'], release['estimated_bytes']
    archive = safe(folder / name)
    stamp = safe(folder / 'archive.sha256')
    expected = KNOWN.get((name, size, release['validator']))
    if stamp.is_file() and archive.is_file() and archive.stat().st_size == size:
        h = digest(archive, cancel)
        if h == stamp.read_text('ascii').strip() and (not expected or h == expected):
            return archive, h
    lock = threading.Lock()
    completed = 0
    active_bytes = {}
    last_report = 0.0
    start_gate = threading.Lock()
    next_request = 0.0
    def block(i):
        nonlocal completed, last_report, next_request
        begin = i * CHUNK
        end = min(size, begin + CHUNK) - 1
        length = end - begin + 1
        file = safe(folder / f'.part-{i:05d}')
        pin = safe(folder / f'.part-{i:05d}.sha256')
        cancel()
        def fetch():
            nonlocal last_report, next_request
            with start_gate:
                delay = next_request - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                next_request = time.monotonic() + 0.35
            cancel()
            with request(release['url'], headers={'Range':f'bytes={begin}-{end}', 'If-Range':release['validator']}) as resp:
                if resp.status != 206 or resp.headers.get('Content-Range') != f'bytes {begin}-{end}/{size}':
                    raise ValueError('EPA 的版本或字节范围发生变化，请重新检查来源。')
                if release['validator'] not in (resp.headers.get('ETag'), resp.headers.get('Last-Modified')):
                    raise ValueError('EPA 下载期间变更了文件版本。')
                data = bytearray()
                while len(data) < length:
                    cancel()
                    incoming = resp.read(min(64 * 1024, length - len(data)))
                    if not incoming:
                        raise EOFError('EPA 下载分块未完整传输。')
                    data.extend(incoming)
                    with lock:
                        active_bytes[i] = len(data)
                        if time.monotonic() - last_report >= 1:
                            emit(dict(phase='download', object=name, object_bytes=completed + sum(active_bytes.values()), object_total=size))
                            last_report = time.monotonic()
                if resp.read(1):
                    raise ValueError('EPA 分块超过返回范围。')
                return data
        if not (file.is_file() and pin.is_file() and file.stat().st_size == length
                and digest(file, cancel) == pin.read_text('ascii').strip()):
            raw = retry_transfer(fetch, cancel, lambda n, wait: emit(dict(phase='retry', object=name, attempt=n, delay=wait)))
            atomic_data(file, raw)
            atomic_data(pin, hashlib.sha256(raw).hexdigest().encode('ascii'))
        with lock:
            completed += length
            active_bytes.pop(i, None)
            emit(dict(phase='download', object=name, object_bytes=completed + sum(active_bytes.values()), object_total=size))
        return file, pin
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_STREAMS) as pool:
        parts = list(pool.map(block, range((size + CHUNK - 1) // CHUNK)))
    h = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with tmp.open('wb') as dest:
            for file, _ in parts:
                cancel()
                with file.open('rb') as src:
                    while raw := src.read(1024**2):
                        h.update(raw)
                        dest.write(raw)
        actual = h.hexdigest()
        if tmp.stat().st_size != size or expected and actual != expected:
            for file, pin in parts:
                pin.unlink(missing_ok=True)
            raise ValueError('EPA 完整归档校验失败。')
        os.replace(tmp, archive)
        atomic_data(stamp, actual.encode('ascii'))
        for file, pin in parts:
            file.unlink()
            pin.unlink()
        return archive, actual
    finally:
        tmp.unlink(missing_ok=True)


TABLES = [('species', 'validation/species.txt', 'species_number'), ('chemical', 'validation/chemicals.txt', 'cas_number'),
          ('paper', 'validation/references.txt', 'reference_number'), ('test', 'tests.txt', 'test_id'),
          ('result', 'results.txt', 'result_id')]
REQUIRED = {'species': {'ecotox_group','latin_name','common_name'}, 'chemical': {'chemical_name'},
            'paper': {'doi','author','publication_year','title'}, 'test': {'test_cas','reference_number','species_number','organism_lifestage'},
            'result': {'test_id','endpoint','effect','measurement','conc1_mean_op','conc1_mean','conc1_unit','obs_duration_mean','obs_duration_unit'}}


def build(archive, database, release, cancel, emit):
    prefix = release['name'][:-4] + '/'
    species, tests = set(), set()
    sizes = {}
    with zipfile.ZipFile(archive) as z, contextlib.closing(sqlite3.connect(database)) as db:
        db.execute('PRAGMA journal_mode=OFF')
        db.execute('PRAGMA synchronous=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA cache_size=-65536')
        for table, filename, key in TABLES:
            emit(dict(phase='建立 EPA 鱼类查询库', object=filename))
            info = z.getinfo(prefix + filename)
            if not 0 < info.file_size <= 16 * 1024**3:
                raise ValueError('EPA 数据表大小超出预期：' + filename)
            with z.open(info) as raw, io.TextIOWrapper(raw, encoding='utf-8-sig', newline='') as text:
                reader = csv.reader(text, delimiter='|')
                header = next(reader)
                if (len(header) != len(set(header)) or not set(header) >= {key, *REQUIRED[table]}
                        or len(header)>512 or any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', c) for c in header)):
                    raise ValueError('EPA 数据表字段变化：' + filename)
                defs = ','.join('"'+c+'" TEXT'+(' PRIMARY KEY' if c == key else '') for c in header)
                db.execute('CREATE TABLE "'+table+'" ('+defs+') WITHOUT ROWID')
                ki = header.index(key)
                selector = {'species':'ecotox_group', 'test':'species_number', 'result':'test_id'}.get(table)
                si = header.index(selector) if selector else 0
                sql = f'INSERT INTO "{table}" VALUES ('+','.join('?' for _ in header)+')'
                batch = []
                count = 0
                for index, values in enumerate(reader):
                    if not index % 8192:
                        cancel()
                    if len(values) != len(header) or not values[ki]:
                        raise ValueError(f'EPA {filename} 第 {index+2} 行字段异常。')
                    if table == 'species':
                        if 'Fish' not in values[si].split(';'):
                            continue
                        species.add(values[ki])
                    elif table == 'test':
                        if values[si] not in species:
                            continue
                        tests.add(values[ki])
                    elif table == 'result' and values[si] not in tests:
                        continue
                    batch.append(values)
                    count += 1
                    if len(batch) >= 1000:
                        db.executemany(sql, batch)
                        batch.clear()
                if batch:
                    db.executemany(sql, batch)
                db.commit()
                sizes[table] = count
                if not count:
                    raise ValueError('EPA 数据表未找到所需范围：' + filename)
        for table, fields in [('result',['test_id','endpoint']),('test',['test_cas','species_number','reference_number'])]:
            for field in fields:
                db.execute(f'CREATE INDEX "{table}_{field}" ON "{table}"("{field}")')
        got = db.execute('SELECT count(*) '+JOIN).fetchone()[0]
        if got != sizes['result']:
            raise ValueError('EPA 结果含无法关联的试验、物种、化合物或来源。')
        db.execute('PRAGMA user_version=1')
        db.commit()
        if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('EPA 本机 SQLite 完整性检查失败。')
    return sizes


JOIN = ('FROM result r JOIN test t ON t.test_id=r.test_id JOIN species s ON s.species_number=t.species_number '
        'JOIN chemical c ON c.cas_number=t.test_cas JOIN paper p ON p.reference_number=t.reference_number')


def record_index(folder, release, counts, archive_hash, cancel):
    database=safe(folder/'fish-results.sqlite3')
    info=dict(format=FORMAT, generation=folder.name, release=release, counts=counts,
              archive_sha256=archive_hash, db_sha256=digest(database,cancel), db_bytes=database.stat().st_size)
    atomic_data(safe(folder/'receipt.json'),json.dumps(info,ensure_ascii=False).encode())
    return info


def activate(home, folder):
    database=safe(folder/'fish-results.sqlite3')
    st=database.stat()
    pointer=safe(Path(home).absolute()/'user/config/ecotox-current-reader.json')
    binding=dict(folder=str(folder),generation=folder.name,db_identity=[st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns])
    atomic_data(pointer,json.dumps(binding,ensure_ascii=False).encode())


def install(home, target, cancel_check, emit_progress, *, release=None, fetch=None):
    release = release or inspect(cancel_check)
    name = release.get('name', '')
    match = NAME.fullmatch(name)
    if (not match or release.get('url') != INDEX + name or type(release.get('estimated_bytes')) is not int
            or not 0 < release['estimated_bytes'] <= 8 * 1024**3
            or release.get('date') != datetime.datetime.strptime(match[1], '%m_%d_%Y').date().isoformat()
            or not release.get('validator')
            or (not release.get('local_sha256') and
                release['validator'] not in (release.get('etag'), release.get('last_modified')))
            or (release.get('local_sha256') and (fetch is None or release['local_sha256']!=release['validator']
                or not re.fullmatch('[a-f0-9]{64}',release['local_sha256'])))):
        raise ValueError('所选 EPA 版本的地址、日期、长度或 HTTP 校验标记无效。')
    identity = hashlib.sha256(json.dumps(release, sort_keys=True).encode()).hexdigest()
    folder = safe(Path(target).absolute() / 'current-ecotox' / identity)
    folder.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(folder).free < 15 * 1024**3 + 10 * release['estimated_bytes']:
        raise OSError('ECOTOX 下载与建库需要原料、查询索引及磁盘运行余量。')
    database = safe(folder / 'fish-results.sqlite3')
    receipt = safe(folder / 'receipt.json')
    archive, arc_hash = (fetch(release,folder) if fetch else download(release, folder, cancel_check, emit_progress))
    info = json.loads(receipt.read_bytes()) if receipt.is_file() else {}
    if not (info.get('generation')==identity and info.get('format')==FORMAT and info.get('archive_sha256')==arc_hash
            and database.is_file() and info.get('db_sha256')==digest(database,cancel_check)):
        with tempfile.TemporaryDirectory(dir=folder,prefix='.index-') as temp:
            scratch=Path(temp)/'results.sqlite3'
            counts=build(archive,scratch,release,cancel_check,emit_progress)
            os.replace(scratch,database)
        info=record_index(folder,release,counts,arc_hash,cancel_check)
    cancel_check()
    activate(home,folder)
    return dict(id='ecotox-current-fish',scope='ecotox-current',label='EPA ECOTOX 全部鱼类试验结果',
                status='verified',method='EPA 官方日期归档与本机 SQLite',files=info['counts']['result'],
                bytes=info['db_bytes'],sha256=info['db_sha256'],path=str(database),receipt=str(receipt),
                binding_saved=True,reason=f"{release['date']} 官方数据，{info['counts']['result']:,} 条鱼类结果可查询和导出。")


def active(home):
    pointer=safe(Path(home).absolute()/'user/config/ecotox-current-reader.json')
    if not pointer.is_file():
        raise FileNotFoundError('请先在数据与版本页面安装 EPA ECOTOX。')
    identity=json.loads(pointer.read_bytes())
    folder=safe(Path(identity['folder']))
    if (not re.fullmatch('[a-f0-9]{64}', folder.name) or folder.name!=identity['generation']
            or folder.parent.name!='current-ecotox'):
        raise ValueError('ECOTOX 安装登记不匹配。')
    info=json.loads(safe(folder/'receipt.json').read_bytes())
    db=safe(folder/'fish-results.sqlite3')
    s=db.stat()
    if (info.get('format')!=FORMAT or info['generation']!=folder.name or info['db_bytes']!=s.st_size
            or identity['db_identity']!=[s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns]):
        raise ValueError('已登记的 ECOTOX 数据发生变化，请重新核验安装。')
    return db,info


def open_db(path):
    return sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)


def filter_query(term,endpoint):
    terms = []
    args = []
    if term:
        text=term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        # Resolve each dimension once; scanning a million-row result join for a text match is much slower.
        terms.append("""r.test_id IN (SELECT test_id FROM test WHERE test_cas IN
          (SELECT cas_number FROM chemical WHERE chemical_name LIKE ? ESCAPE '\\' OR cas_number=? OR dtxsid=?)
          UNION SELECT test_id FROM test WHERE species_number IN
          (SELECT species_number FROM species WHERE latin_name LIKE ? ESCAPE '\\' OR common_name LIKE ? ESCAPE '\\'))""")
        args.extend(('%'+text+'%',term.replace('-',''),term,'%'+text+'%','%'+text+'%'))
    if endpoint:
        terms.append('r.endpoint=?')
        args.append(endpoint)
    return (' WHERE '+' AND '.join(terms) if terms else ''),args


PREVIEW = {'result_id':'r.result_id','test_id':'t.test_id','chemical':'c.chemical_name','CAS':'c.cas_number',
           'species':'s.latin_name','life_stage':'t.organism_lifestage','endpoint':'r.endpoint','effect':'r.effect',
           'measurement':'r.measurement','concentration_operator':'r.conc1_mean_op','concentration':'r.conc1_mean',
           'concentration_unit':'r.conc1_unit','reference_number':'p.reference_number','publication_year':'p.publication_year',
           'paper':'p.title','DOI':'p.doi'}


def search(path,term='',endpoint='',offset=0,limit=25):
    clause,args=filter_query(term,endpoint)
    with contextlib.closing(open_db(path)) as db:
        total=db.execute('SELECT count(*) FROM result r'+clause,args).fetchone()[0]
        selection=','.join(expr+' AS "'+name+'"' for name,expr in PREVIEW.items())
        db.row_factory=sqlite3.Row
        query='SELECT '+selection+' '+JOIN+clause+' ORDER BY r.result_id LIMIT ? OFFSET ?'
        rows=db.execute(query,(*args,limit,offset))
        return dict(total=total,offset=offset,items=[dict(x) for x in rows])


def export_csv(path,term,endpoint):
    clause,args=filter_query(term,endpoint)
    with contextlib.closing(open_db(path)) as db:
        fields=[]
        # Exact EPA columns including dose operators, units and comments. Prefixes keep names unique.
        for name,alias in [('result','r'),('test','t'),('species','s'),('chemical','c'),('paper','p')]:
            for row in db.execute('PRAGMA table_info("'+name+'")'):
                col=row[1]
                if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',col):
                    raise ValueError('ECOTOX 导出表头无效。')
                fields.append((name+'_'+col, alias+'."'+col+'"'))
        stream=io.StringIO(newline='')
        writer=csv.writer(stream)
        writer.writerow(k for k,_ in fields)
        yield stream.getvalue().encode('utf-8-sig')
        stream.seek(0);stream.truncate(0)
        sql='SELECT '+','.join(v for _,v in fields)+' '+JOIN+clause+' ORDER BY r.result_id'
        for row in db.execute(sql,args):
            writer.writerow(row)
            if stream.tell()>=128*1024:
                yield stream.getvalue().encode('utf8')
                stream.seek(0);stream.truncate(0)
        if stream.tell():
            yield stream.getvalue().encode('utf8')


def serve(reply,home):
    url=urllib.parse.urlsplit(reply.path)
    if url.path not in (ROUTE, ROUTE+'records.csv') or reply.command!='GET':
        return False
    params=urllib.parse.parse_qs(url.query,keep_blank_values=True,max_num_fields=5)
    if set(params)-{'term','endpoint','offset','format'} or any(len(v)!=1 or len(v[0])>200 for v in params.values()):
        raise ValueError('ECOTOX 查询参数无效。')
    arg=lambda k,default='':params.get(k,[default])[0]
    term=arg('term').strip()
    endpoint=arg('endpoint').strip()
    offset=arg('offset','0')
    if not re.fullmatch(r'[0-9]{1,8}',offset) or arg('format') not in ('','json'):
        raise ValueError('ECOTOX 查询页码或格式无效。')
    try:
        db,info=active(home)
    except FileNotFoundError as exc:
        reply.send(409,str(exc).encode('utf8'),'text/plain; charset=utf-8')
        return True
    if url.path.endswith('.csv'):
        reply.stream_csv(export_csv(db,term,endpoint),'ecotox-records.csv')
        return True
    result=search(db,term,endpoint,int(offset))
    if arg('format')=='json':
        result['release']=info['release']['date']
        reply.send(200,json.dumps(result,ensure_ascii=False).encode(),'application/json; charset=utf-8')
        return True
    e=html.escape
    def href(path,**extra):
        return e(path+'?'+urllib.parse.urlencode(dict(term=term,endpoint=endpoint,**extra)),quote=True)
    date=e(info['release']['date'])
    source=e(info['release']['url'],quote=True)
    page=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
          '<title>ECOTOX 鱼类试验结果</title><style>body{font:16px/1.6 "Segoe UI",sans-serif;color:#183043;max-width:72rem;margin:2rem auto;padding:0 1rem}article{padding:.8rem 0;border-top:1px solid #ccd8df}h2,p{margin:.3rem 0}a{color:#156681}label,button{margin-right:.7rem}small{color:#475966}</style>',
          '<h1>ECOTOX 鱼类试验结果</h1>',f'<p>EPA 版本 {date} · <a href="{source}">官方原始归档</a></p>',
          f'<form><label>化学名、CAS 或物种 <input name="term" value="{e(term,quote=True)}"></label>',
          f'<label>终点代码 <input name="endpoint" value="{e(endpoint,quote=True)}"></label><button>查询</button></form>',
          f'<p>匹配 {result["total"]:,} 条　<a href="{href(ROUTE+"records.csv")}">导出全部匹配记录 CSV</a></p>']
    for r in result['items']:
        title=' · '.join(x for x in (r['chemical'], r['species'], r['endpoint']) if x)
        evidence=' '.join(x for x in (r['effect'],r['measurement'],r['concentration_operator'],r['concentration'],r['concentration_unit']) if x)
        page.extend(('<article><h2>'+e(title)+'</h2><p>'+e(evidence)+'</p>',
                     '<small>'+e(' · '.join(x for x in (r['paper'], r['publication_year'], r['DOI']) if x))+'</small>',
                     '<p><small>'+e(f"ECOTOX 结果 {r['result_id']} · 试验 {r['test_id']} · 文献 {r['reference_number']}")+'</small></p></article>'))
    if int(offset)>0:
        page.append(f'<a href="{href(ROUTE,offset=max(0,int(offset)-25))}">上一页</a>　')
    if int(offset)+25<result['total']:
        page.append(f'<a href="{href(ROUTE,offset=int(offset)+25)}">下一页</a>')
    page.append('</html>')
    reply.send(200,''.join(page).encode('utf8'),'text/html; charset=utf-8')
    return True
