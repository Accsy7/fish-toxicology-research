"""Install one checksum-pinned generation from NCBI's current full PubChem SDF dump."""
import concurrent.futures
import contextlib
import ctypes
import email.utils
import functools
import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from sources.library_download import retry_transfer

WHEEL='urllib3-2.8.0-py3-none-any.whl'
WHEEL_SHA='0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3'

BASE = 'https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/CURRENT-Full/SDF/'
SYNONYM_NAME='CID-Synonym-filtered.gz'
SYNONYM_URL='https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/Extras/'+SYNONYM_NAME
BIO_BASE='https://ftp.ncbi.nlm.nih.gov/pubchem/Bioassay/Extras/'
BIO_NAMES=('bioactivities.tsv.gz','bioassays.tsv.gz','RevokedAids.gz')
NAME = r'Compound_\d{9,10}_\d{9,10}\.sdf\.gz'
LINE = re.compile(r'<a href="('+NAME+r'(?:\.md5)?)">[^<]*</a>\s+(\d{4}-\d\d-\d\d \d\d:\d\d)\s+([\d.]+[KMG]?)')
PIECE = 8 * 1024**2
MAX_SHARD = 2**31-1
FLOOR = 15 * 1024**3
CONNECTIONS = 3
MAX_TRANSFER_STREAMS = 6
TYPES = ('raw','projection','locator','gzidx')
gate = threading.Lock()
next_request = 0.0


class RangeUnavailable(ValueError):
    pass


class PartialRange(EOFError):
    def __init__(self,data,version,total):
        super().__init__('PubChem 数据块传输中断。')
        self.data=data
        self.version=version
        self.total=total


def _download_url(entry):
    if entry['name'] in BIO_NAMES:
        return BIO_BASE+entry['name']
    if entry['name']==SYNONYM_NAME:
        return SYNONYM_URL
    if re.fullmatch(NAME,entry['name']):
        return BASE+entry['name']
    raise ValueError('当前 PubChem 文件不属于已登记来源。')


def _max_bytes(entry):
    # The packaged indexed_gzip SDF reader uses 32-bit compressed offsets.
    return 32*1024**3 if entry['name'] in (SYNONYM_NAME,*BIO_NAMES) else MAX_SHARD


@functools.lru_cache(maxsize=1)
def _connection_pool():
    wheel=Path(__file__).with_name(WHEEL)
    if not wheel.is_file():
        wheel=Path(__file__).parent.parent/'vendor-wheels'/WHEEL
    if hashlib.sha256(wheel.read_bytes()).hexdigest()!=WHEEL_SHA:
        raise ValueError('发行包 HTTPS 客户端完整性校验失败。')
    sys.path.insert(0,str(wheel))
    import urllib3
    if urllib3.__version__!='2.8.0':
        raise ValueError('发行包 HTTPS 客户端版本不匹配。')
    options=dict(num_pools=1,maxsize=MAX_TRANSFER_STREAMS,block=True,
                 ssl_context=ssl.create_default_context(),
                 timeout=urllib3.Timeout(connect=20,read=45),retries=False)
    proxies=urllib.request.getproxies()
    proxy=None if urllib.request.proxy_bypass('ftp.ncbi.nlm.nih.gov') else proxies.get('https',proxies.get('all'))
    if not proxy:
        return urllib3.PoolManager(**options)
    parts=urllib.parse.urlsplit(proxy if '://' in proxy else 'http://'+proxy)
    if parts.scheme not in ('http','https') or not parts.hostname:
        raise ValueError('PubChem HTTPS 连接需要系统 HTTP 或 HTTPS 代理。')
    hostname='['+parts.hostname+']' if ':' in parts.hostname else parts.hostname
    proxy_address=parts.scheme+'://'+hostname+(':'+str(parts.port) if parts.port else '')
    proxy_headers={}
    if parts.username is not None:
        auth=urllib.parse.unquote(parts.username)+':'+urllib.parse.unquote(parts.password or '')
        proxy_headers=urllib3.make_headers(proxy_basic_auth=auth)
    return urllib3.ProxyManager(proxy_address,proxy_headers=proxy_headers,
                                proxy_ssl_context=ssl.create_default_context(),**options)


@contextlib.contextmanager
def _open(url, headers, cancel):
    global next_request
    if not (url in (BASE,SYNONYM_URL,SYNONYM_URL+'.md5') or
            url in {BIO_BASE+n for n in (*BIO_NAMES,'checksum.md5')} or
            re.fullmatch(re.escape(BASE)+NAME+r'(?:\.md5)?',url)):
        raise ValueError('PubChem 地址与官方目录不符。')
    with gate:
        if next_request-time.monotonic()>30:
            raise ValueError('PubChem 要求稍后再试，当前批次已暂停连接。')
        while next_request>time.monotonic():
            cancel()
            time.sleep(min(.15,max(0,next_request-time.monotonic())))
        next_request = time.monotonic()+.34
    pool=_connection_pool()
    import urllib3
    response=None
    try:
        response=pool.request('GET',url,headers={'User-Agent':'FishToxicology-Public-Library/1',
                              'Accept-Encoding':'identity',**headers},preload_content=False,
                              decode_content=False,redirect=False)
        if response.status not in (200,206):
            raise urllib.error.HTTPError(url,response.status,'PubChem HTTPS',response.headers,None)
        if response.headers.get('Content-Encoding','identity').lower()!='identity':
            raise ValueError('PubChem 官方返回了未登记的传输编码。')
        yield response
    except urllib.error.HTTPError as error:
        delay=error.headers.get('Retry-After') if error.headers else None
        if error.code in (429,503) and delay:
            try:
                seconds=float(delay) if delay.isdigit() else email.utils.parsedate_to_datetime(delay).timestamp()-time.time()
                with gate:
                    next_request=max(next_request,time.monotonic()+max(0.,seconds))
            except (ValueError,TypeError,OverflowError):
                pass
        raise
    except urllib3.exceptions.SSLError as error:
        raise ssl.SSLError('PubChem HTTPS 证书校验或握手失败。') from error
    except urllib3.exceptions.TimeoutError as error:
        raise TimeoutError('PubChem HTTPS 连接超时。') from error
    except (urllib3.exceptions.ProtocolError,urllib3.exceptions.ProxyError) as error:
        raise ConnectionError('PubChem HTTPS 连接中断。') from error
    finally:
        if response is not None:
            if not response.isclosed():
                response.close()
            response.release_conn()


def _metadata(url, limit, cancel):
    def fetch():
        with _open(url,{},cancel) as stream:
            data=stream.read(limit+1)
            if len(data)>limit:
                raise ValueError('PubChem 元数据大小超出预期。')
            declared=stream.headers.get('Content-Length')
            if declared and len(data)!=int(declared):
                raise EOFError('PubChem 元数据传输不完整。')
            return data
    return retry_transfer(fetch,cancel,lambda *args:None)


def _listing(cancel):
    page=_metadata(BASE,2*1024**2,cancel).decode('ascii')
    if '</pre>' not in page:
        raise ValueError('PubChem 目录索引不完整。')
    matches=LINE.findall(page)
    files={n:[t,s] for n,t,s in matches}
    names=sorted((n for n in files if not n.endswith('.md5')),key=lambda n:int(n.split('_')[1]))
    if not names or len(matches)!=2*len(names) or len(files)!=len(matches):
        raise ValueError('官方 SDF 目录或校验清单不完整。')
    end=0
    for name in names:
        first,last=map(int,name.removesuffix('.sdf.gz').split('_')[1:])
        if first!=end+1 or last<first or name+'.md5' not in files:
            raise ValueError('官方 SDF 目录的 CID 区间或校验文件不连续。')
        end=last
    return {n:files[n]+files[n+'.md5'] for n in names}


def preview(cancel_check=lambda:None):
    """One directory read, using Apache's rounded binary size display."""
    listing=_listing(cancel_check)
    estimate=0
    scratch=[]
    for _,size,_,_ in listing.values():
        estimate+=_listed_bytes(size)
        scratch.append(_index_space(_upper_bytes(size)))
    # At most two builders overlap. Final retained projections are separate
    # from this temporary working space and cannot be read from the listing.
    return dict(files=len(listing),estimated_bytes=estimate,source=BASE,listing_id=_identity(listing),
                index_workspace=sum(sorted(scratch,reverse=True)[:2]))


def _listed_bytes(size):
    scales={'K':1024,'M':1024**2,'G':1024**3}
    suffix=size[-1]
    return int(float(size[:-1])*scales[suffix]) if suffix in scales else int(size)


def _upper_bytes(size):
    """Allow one displayed unit for a rounded Apache directory entry."""
    scale={'K':1024,'M':1024**2,'G':1024**3}.get(size[-1],0)
    step=10**len(size[:-1].partition('.')[2]) if scale else 1
    return min(MAX_SHARD,_listed_bytes(size)+(scale+step-1)//step)


def _index_space(length):
    return max(length*4,64*1024**2)


def inspect(cancel_check=lambda:None, emit_progress=None):
    """Freeze all current publisher MD5s between two equal directory observations."""
    listing=_listing(cancel_check)
    seed_path=Path(__file__).with_name('pubchem-sdf-current-checksums.json')
    previous={}
    if seed_path.is_file():
        seed=json.loads(seed_path.read_bytes())
        if seed.get('snapshot_id')!=_identity(seed['entries']):
            raise ValueError('包内 PubChem 基线清单损坏。')
        previous={entry['name']:entry for entry in seed['entries']}
    def pin(name):
        modified,size,md5_modified,md5_size=listing[name]
        old=previous.get(name)
        if old and (modified,size,md5_modified,md5_size)==(
                old['modified'],old['listed_size'],old['md5_modified'],old['md5_size']):
            return old
        raw=_metadata(BASE+name+'.md5',512,cancel_check).decode('ascii').strip()
        match=re.fullmatch(r'([0-9a-fA-F]{32})\s+\*?'+re.escape(name),raw)
        if not match:
            raise ValueError('官方 MD5 不属于请求的 SDF 分片：'+name)
        return dict(name=name,md5=match[1].lower(),modified=modified,listed_size=size,
                    md5_modified=md5_modified,md5_size=md5_size)
    entries=[]
    with concurrent.futures.ThreadPoolExecutor(CONNECTIONS) as pool:
        futures=[pool.submit(pin,name) for name in listing]
        try:
            for future in futures:
                entries.append(future.result())
                if emit_progress:
                    emit_progress(dict(phase='读取 PubChem 当前版本清单',object=entries[-1]['name'],
                                       completed=len(entries),total=len(listing)))
        finally:
            for future in futures:future.cancel()
    if _listing(cancel_check)!=listing:
        raise ValueError('采集校验清单期间 PubChem 正在更新，请稍后重新检查。')
    snapshot={'schema':1,'entries':entries,'listing_id':_identity(listing)}
    snapshot['snapshot_id']=_identity(entries)
    return snapshot


def _identity(entries):
    payload=json.dumps(entries,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode()
    return hashlib.sha256(payload).hexdigest()


def _index_workers(root):
    if (os.cpu_count() or 1)<4 or shutil.disk_usage(root).free<FLOOR+16*1024**3:
        return 1
    if os.name=='nt':
        # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
        memory=(ctypes.c_ulonglong*8)()
        ctypes.c_uint32.from_buffer(memory).value=ctypes.sizeof(memory)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)) or memory[2]<4*1024**3:
            return 1
    return 2


def _digests(path,cancel):
    sha=hashlib.sha256()
    md5=hashlib.md5()
    with path.open('rb') as stream:
        while buf:=stream.read(4*1024**2):
            cancel()
            sha.update(buf)
            md5.update(buf)
    return sha.hexdigest(),md5.hexdigest()


def _request_piece(entry, start, stop, modified, total, cancel):
    headers={'Range':f'bytes={start}-{stop}'}
    if modified:headers['If-Range']=modified
    with _open(_download_url(entry),headers,cancel) as source:
        import urllib3
        if source.status==200 and not modified and start==0:
            raise RangeUnavailable('当前连接不支持 HTTP 分块下载。')
        span=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',source.headers.get('Content-Range',''))
        version=source.headers.get('Last-Modified')
        if source.status!=206 or not span or not version:
            raise ValueError('PubChem 未返回带版本的分块内容。')
        lo,hi,length=map(int,span.groups())
        if not 0<length<=_max_bytes(entry) or lo!=start or hi!=min(stop,length-1):
            raise ValueError('PubChem 分块边界不匹配。')
        if (total is not None and length!=total) or (modified and version!=modified):
            raise ValueError('PubChem 分片已变更，保留本轮已校验的资料。')
        wanted=hi-lo+1
        declared=source.headers.get('Content-Length')
        if declared and int(declared)!=wanted:
            raise ValueError('PubChem 分块声明长度不匹配。')
        data=bytearray()
        try:
            while len(data)<wanted:
                cancel()
                chunk=source.read(min(256*1024,wanted-len(data)))
                if not chunk:break
                data.extend(chunk)
        except (TimeoutError,ConnectionError,http.client.IncompleteRead,
                urllib3.exceptions.TimeoutError,urllib3.exceptions.ProtocolError) as exc:
            raise PartialRange(data,version,length) from exc
        if len(data)!=wanted:
            raise PartialRange(data,version,length)
        return bytes(data),version,length


def _safe(path):
    from data_preparation import _safe as safe
    path=safe(path)
    if path.is_file() and path.stat().st_nlink!=1:
        raise ValueError('PubChem 工作文件有额外硬链接。')
    return path


def _stream_whole(entry,temp,dest,cancel,progress):
    def transfer():
        with _open(_download_url(entry),{},cancel) as source:
            length=int(source.headers.get('Content-Length','0'))
            if source.status!=200 or not 0<length<=_max_bytes(entry):
                raise ValueError('PubChem 整片响应长度异常。')
            if shutil.disk_usage(temp.parent).free<FLOOR+length:
                raise OSError('PubChem 原件下载所需磁盘空间不足。')
            done=0
            md5=hashlib.md5()
            sha=hashlib.sha256()
            with temp.open('wb') as out:
                while buf:=source.read(1024**2):
                    cancel()
                    done+=len(buf)
                    if done>length:raise ValueError('PubChem 整片响应超过声明长度。')
                    out.write(buf)
                    md5.update(buf)
                    sha.update(buf)
                    progress(done,length)
            if done!=length:raise EOFError('PubChem 整片传输不完整。')
            if md5.hexdigest()!=entry['md5']:
                temp.unlink()
                raise ValueError('PubChem 整片 MD5 不匹配。')
            os.replace(temp,dest)
            return dest,sha.hexdigest()
    return retry_transfer(transfer,cancel,lambda *args:None)


def download(entry, raw_dir, pool, cancel, emit, *, workers=MAX_TRANSFER_STREAMS):
    name=entry['name']
    _download_url(entry)
    dest=_safe(raw_dir/name)
    if dest.is_file():
        sha,md5=_digests(dest,cancel)
        if md5==entry['md5']:return dest,sha
        raise ValueError('已有同名原件校验失败：'+name)
    temp=_safe(raw_dir/(name+'.part'))
    def progress(done,total):
        emit(dict(phase='download',object=name,object_bytes=done,object_total=total))
    def piece(start, stop, version=None, total=None):
        saved=bytearray()
        def remaining():
            nonlocal version,total
            try:
                data,version,total=_request_piece(entry,start+len(saved),stop,version,total,cancel)
                return (bytes(saved)+data if saved else data),version,total
            except PartialRange as exc:
                saved.extend(exc.data)
                version,total=exc.version,exc.total
                raise
        return retry_transfer(remaining,cancel,lambda n,d:None)
    try:
        # Measure a small initial transfer. Slow links get smaller work units so
        # a dropped connection never repeats multi-minute ranges.
        before=time.monotonic()
        first,version,total=piece(0,256*1024-1)
        rate=len(first)/max(.001,time.monotonic()-before)
        chunk_size=PIECE
        if rate<128*1024:
            chunk_size=512*1024
        else:
            workers=min(workers,CONNECTIONS)
            if rate<512*1024:chunk_size=2*1024**2
    except RangeUnavailable:
        if temp.is_file() and temp.stat().st_size:
            raise ValueError('来源未接受分段续传，已保留未完成文件：'+name)
        return _stream_whole(entry,temp,dest,cancel,progress)
    # Only complete sequential blocks from this snapshot are reused. The publisher
    # checksum covers every resumed byte before an object is exposed to consumers.
    prefix=temp.stat().st_size if temp.exists() else 0
    if prefix>total:
        raise ValueError('本地断点大于当前来源，已原样保留：'+name)
    if prefix:
        with temp.open('rb') as saved:
            overlap=min(prefix,len(first))
            if saved.read(overlap)!=first[:overlap]:
                raise ValueError('断点开头与当前分片不符，已原样保留：'+name)
    if shutil.disk_usage(raw_dir).free < FLOOR+total-prefix:
        raise OSError('剩余下载所需磁盘空间不足：'+name)
    sha=hashlib.sha256()
    md5=hashlib.md5()
    with temp.open('r+b' if temp.exists() else 'x+b') as out:
        if os.fstat(out.fileno()).st_size!=prefix:
            raise ValueError('断点已被其他程序修改，请重新检查。')
        while buf:=out.read(4*1024**2):
            cancel()
            sha.update(buf)
            md5.update(buf)
        if not prefix:
            out.write(first)
            sha.update(first)
            md5.update(first)
        pos=out.tell()
        progress(pos,total)
        pending={}
        ready={}
        received=pos
        starts=iter(range(pos,total,chunk_size))
        def fill():
            while len(pending)<workers and len(ready)+len(pending)<2*workers:
                start=next(starts,None)
                if start is None:break
                job=pool.submit(piece,start,min(total-1,start+chunk_size-1),version,total)
                pending[job]=start
        try:
            fill()
            while pos<total:
                done,_=concurrent.futures.wait(pending,return_when=concurrent.futures.FIRST_COMPLETED)
                cancel()
                for job in done:
                    data,_,_=job.result()
                    ready[pending.pop(job)]=data
                    received+=len(data)
                progress(received,total)
                while pos in ready:
                    data=ready.pop(pos)
                    out.write(data)
                    sha.update(data)
                    md5.update(data)
                    pos+=len(data)
                fill()
        finally:
            for job in pending:job.cancel()
    if md5.hexdigest()!=entry['md5']:
        if prefix:
            # Roll back only bytes appended by this call.
            with temp.open('r+b') as stream:
                stream.truncate(prefix)
        else:
            temp.unlink()
        raise ValueError('PubChem 原件摘要不符，未发布，原断点保留：'+name)
    os.replace(temp,dest)
    return dest,sha.hexdigest()


def _atomic(path,data):
    temp=_safe(path.with_name(path.name+'.writing'))
    temp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
    os.replace(temp,path)


def _paths(root,name):
    stem=name.removesuffix('.sdf.gz')
    return dict(raw=_safe(root/'raw'/name),projection=_safe(root/'properties'/(stem+'.parquet')),
                locator=_safe(root/'locators'/(stem+'.parquet')),gzidx=_safe(root/'locators'/(stem+'.gzidx')))


def _rows(root,entry,proof,paths):
    stem=entry['name'].removesuffix('.sdf.gz')
    return [dict(id=f'sdf-current/{stem}/{kind}',label=entry['name']+' '+kind,status='verified',
                 name=entry['name'],kind=kind,path=str(paths[kind]),bytes=proof[kind]['bytes'],
                 sha256=proof[kind]['sha256'],snapshot_id=root.name,source=BASE+entry['name'],
                 records=proof['records'],first_cid=proof['first_cid'],last_cid=proof['last_cid'],
                 reason='已按本次官方清单核验原件并构建当前查询文件。') for kind in TYPES]


def build_one(root,entry,path,sha,cancel):
    from .native_build import execute, APP, brief
    paths=_paths(root,entry['name'])
    manifest=_safe(root/'receipts'/(entry['name']+'.json'))
    if manifest.is_file():
        proof=json.loads(manifest.read_bytes())
        if (proof.get('snapshot_id')==root.name and proof['raw']['sha256']==sha and
                all(paths[k].is_file() and paths[k].stat().st_size==proof[k]['bytes'] and
                    _digests(paths[k],cancel)[0]==proof[k]['sha256'] for k in TYPES[1:])):
            return _rows(root,entry,proof,paths)
    if shutil.disk_usage(root).free < FLOOR+_index_space(path.stat().st_size):
        raise OSError('PubChem 单片索引临时空间不足。')
    with tempfile.TemporaryDirectory(dir=root) as td:
        stage=Path(td)
        log=stage/'worker.log'
        rc=execute(Path(__file__).with_name('current_sdf_worker.py'),[APP,path,stage],log,cancel)
        if rc:raise ValueError('当前 SDF 索引构建失败：'+brief(log))
        proof=json.loads((stage/'build.json').read_bytes())
        proof.update(snapshot_id=root.name,raw=dict(bytes=path.stat().st_size,sha256=sha))
        for kind,filename in [('projection','properties.parquet'),('locator','offsets.parquet'),('gzidx','offsets.gzidx')]:
            source=stage/filename
            proof[kind]=dict(bytes=source.stat().st_size,sha256=_digests(source,cancel)[0])
            os.replace(source,paths[kind])
        _atomic(manifest,proof)
        return _rows(root,entry,proof,paths)


def run(target,cancel_check,emit_progress,snapshot=None,*,fetch=None,reuse=None):
    snapshot=snapshot or inspect(cancel_check,emit_progress)
    entries=snapshot['entries']
    key=snapshot['snapshot_id']
    if key!=_identity(entries) or not re.fullmatch('[0-9a-f]{64}',key):
        raise ValueError('本轮 PubChem 版本标识与文件清单不符。')
    if not entries or len({e['name'] for e in entries})!=len(entries) or any(
            not re.fullmatch(NAME,e['name']) or not re.fullmatch('[0-9a-f]{32}',e['md5']) for e in entries):
        raise ValueError('本轮 PubChem 分片名称或摘要不符合官方格式。')
    root=_safe(Path(target)/'current-pubchem-sdf'/key)
    for folder in ('raw','properties','locators','receipts'):
        _safe(root/folder).mkdir(parents=True,exist_ok=True)
    manifest=_safe(root/'snapshot.json')
    if manifest.exists():
        if json.loads(manifest.read_bytes())['entries']!=entries:
            raise ValueError('本地分片清单变化，已停止写入。')
    else:
        _atomic(manifest,snapshot)
    results=[]
    def collect(job):
        if job:
            rows=job.result()
            results.extend(rows)
            for row in rows:emit_progress({'item':row})
    # Overlap downloads with CPU work and bound the number of active workdirs.
    workers=_index_workers(root)
    with (concurrent.futures.ThreadPoolExecutor(MAX_TRANSFER_STREAMS) as network,
          concurrent.futures.ThreadPoolExecutor(workers) as indexer):
        builds=set()
        reservation={}
        for i,entry in enumerate(entries):
            cancel_check()
            finished={job for job in builds if job.done()}
            for job in finished:
                collect(job)
                reservation.pop(job)
            builds-=finished
            if reuse:
                inherited=reuse(entry)
                if inherited:
                    results.extend(inherited)
                    emit_progress(dict(phase='复用已核对的原件和索引',object=entry['name'],
                                       completed=i+1,total=len(entries)))
                    continue
            incoming=_upper_bytes(entry['listed_size']) if entry.get('listed_size') else MAX_SHARD
            # If free space fell since preview, finish outstanding work before
            # letting another download or builder compete for the same bytes.
            if builds and shutil.disk_usage(root).free<FLOOR+incoming+sum(reservation.values()):
                for job in concurrent.futures.as_completed(builds):collect(job)
                builds.clear()
                reservation.clear()
            emit_progress(dict(phase='下载当前 PubChem 分片',object=entry['name'],completed=i,total=len(entries)))
            path,sha=(fetch(entry,root/'raw') if fetch else
                      download(entry,root/'raw',network,cancel_check,emit_progress))
            needed=_index_space(path.stat().st_size)
            while builds and (len(builds)>=workers or shutil.disk_usage(root).free<FLOOR+needed+sum(reservation.values())):
                done,builds=concurrent.futures.wait(builds,return_when=concurrent.futures.FIRST_COMPLETED)
                for job in done:
                    collect(job)
                    reservation.pop(job)
            emit_progress(dict(phase='构建当前分子属性与原件索引',object=entry['name'],completed=i,total=len(entries)))
            submitted=indexer.submit(build_one,root,entry,path,sha,cancel_check)
            builds.add(submitted)
            reservation[submitted]=needed
        for job in concurrent.futures.as_completed(builds):collect(job)
    return results
