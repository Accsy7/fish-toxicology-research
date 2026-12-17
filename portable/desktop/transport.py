"""Shared, restartable, version-checked downloads for the desktop application."""
from collections import deque
import concurrent.futures as futures
import email.utils
import hashlib
import http.client
import os
from pathlib import Path
import re
import shutil
import ssl
import struct
import threading
import time
import urllib.parse
import urllib.request

from diagnostics import Fault, classify, http_error
from store_v2 import atomic, pack, safe, identity, publish

MIB=1024**2
GIB=1024**3
RESERVE=15*GIB
HOSTS=frozenset((
    "ftp.ncbi.nlm.nih.gov","gaftp.epa.gov","www.epa.gov","cfpub.epa.gov","downloads.regulations.gov",
    "reactome.org","download.reactome.org","ftp.ebi.ac.uk","dataverse.harvard.edu",
    "zenodo.org","figshare.com","ndownloader.figshare.com","api.figshare.com","data.epa.gov",
    "comptox.epa.gov"
))


def allowed(url):
    p=urllib.parse.urlsplit(url)
    if (p.scheme!="https" or p.username is not None or p.password is not None
            or p.hostname not in HOSTS or p.port not in (443,None) or p.fragment
            or "\\" in url or len(url)>1800 or any(c.isspace() for c in url)):
        raise Fault("source_invalid","仅接受支持清单中的 HTTPS 来源。")
    return p.hostname


def after(headers):
    value=headers.get("Retry-After","")
    if not value:
        return None
    try:
        wait=int(value) if value.isdigit() else email.utils.parsedate_to_datetime(value).timestamp()-time.time()
        return max(0,int(wait+.999))
    except (AttributeError,TypeError,OverflowError,ValueError):
        return None


def response_size(headers, expected=None):
    """Validate the wire length before treating a response as a saved block."""
    value=headers.get("Content-Length")
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{1,20}",value.strip()):
        raise Fault("response_invalid","来源返回的文件长度无效。")
    length=int(value)
    if expected is not None and length!=expected:
        raise Fault("response_invalid","返回的字节数与请求范围不一致。")
    return length


def wait_until(deadline,cancel):
    while True:
        cancel()
        delay=deadline-time.monotonic()
        if delay<=0:
            return
        time.sleep(min(.1,delay))


def check_room(root,size,floor=RESERVE):
    free=shutil.disk_usage(root).free
    if free<floor+size:
        raise Fault("space",f"当前可用 {free/GIB:.2f} GiB，至少还需 {(floor+size-free)/GIB:.2f} GiB，含保留空间。")


def digests(path,cancel,report=None,*,blocks=None):
    before=identity(path)
    total=path.stat().st_size
    sha=hashlib.sha256()
    md5=hashlib.md5()
    with path.open("rb") as f:
        while f.tell()<total:
            cancel()
            length=min(4*MIB,total-f.tell())
            if blocks is not None:
                item=blocks.get(f.tell())
                if not item or not 0<item[0]<=total-f.tell():
                    raise Fault("range")
                length,expected=item
            part=f.read(length)
            if len(part)!=length:
                raise Fault("source_changed",path.name)
            if blocks is not None and hashlib.sha256(part).hexdigest()!=expected:
                # No publisher checksum: pin only the exact received bytes.
                # The checkpoint preserves the other verified blocks for retry.
                raise Fault("hash_mismatch","已写入的数据块与接收内容不同。请检查磁盘后继续。")
            sha.update(part)
            md5.update(part)
            if report:
                report("核对整份文件",label=path.name,done=f.tell(),total=total,unit="bytes")
    if identity(path)!=before:
        raise Fault("source_changed",path.name)
    return sha.hexdigest(),md5.hexdigest()


class Web:
    def __init__(self):
        import urllib3
        self.urllib3=urllib3
        self.context=ssl.create_default_context()
        self.lock=threading.Lock()
        self.pools={}
        self.gates={}

    def _pool(self,url):
        host=allowed(url)
        proxy=urllib.request.getproxies().get("https") if not urllib.request.proxy_bypass(host) else None
        with self.lock:
            if proxy not in self.pools:
                arguments=dict(num_pools=10,maxsize=5,block=True,ssl_context=self.context,
                              timeout=self.urllib3.Timeout(connect=8,read=20),retries=False)
                if proxy:
                    try:
                        self.pools[proxy]=self.urllib3.ProxyManager(proxy,**arguments)
                    except (ValueError,self.urllib3.exceptions.HTTPError):
                        # Library errors may include the full proxy URL and credentials.
                        raise Fault("proxy") from None
                else:
                    self.pools[proxy]=self.urllib3.PoolManager(**arguments)
            return self.pools[proxy]

    def _admit(self,host,cancel):
        while True:
            with self.lock:
                now=time.monotonic()
                prior=self.gates.get(host,0.)
                if prior<=now:
                    self.gates[host]=now+(.35 if host.endswith((".nih.gov",".epa.gov")) else .2)
                    return
            if prior-now>60:
                raise Fault("rate_limited",retry_after=prior-now)
            wait_until(prior,cancel)

    def open(self,url,headers,cancel):
        host=allowed(url)
        self._admit(host,cancel)
        pool=self._pool(url)
        try:
            reply=pool.request("GET",url,headers={"Accept-Encoding":"identity","User-Agent":"FishToxicology/2",**headers},
                               preload_content=False,decode_content=False,redirect=False,pool_timeout=20)
        except self.urllib3.exceptions.HTTPError as exc:
            errors=self.urllib3.exceptions
            reason=exc.reason if isinstance(exc,errors.MaxRetryError) else exc
            if isinstance(reason,errors.ProxyError):
                cause=reason.original_error
                if isinstance(cause,(errors.SSLError,ssl.SSLError)):
                    raise Fault("tls") from None
                # A failed HTTPS CONNECT can carry 407 inside an OSError.
                # Inspect only the status. Never retain proxy details.
                auth=getattr(cause,"status",None)==407 or re.search(r"(?i)\b(?:failed|status):?\s*407\b",str(cause))
                raise Fault("proxy_auth" if auth else "proxy") from None
            if isinstance(reason,(errors.SSLError,ssl.SSLError)):
                raise Fault("tls") from None
            # NameResolutionError derives from NewConnectionError, which in
            # turn derives from ConnectTimeoutError. Check them in that order.
            if isinstance(reason,errors.NameResolutionError):
                raise Fault("dns") from None
            if isinstance(reason,errors.NewConnectionError):
                raise Fault("disconnected") from None
            if isinstance(reason,(errors.TimeoutError,TimeoutError)):
                raise Fault("network_timeout") from None
            raise Fault("disconnected") from None
        if reply.status not in (200,206):
            error=http_error(reply.status,after(reply.headers))
            self.close(reply)
            if error.retry_after is not None and error.retryable:
                with self.lock:
                    self.gates[host]=max(self.gates.get(host,0),time.monotonic()+error.retry_after)
            raise error
        if reply.headers.get("Content-Encoding","identity").lower()!="identity":
            self.close(reply)
            raise Fault("response_invalid","不接受改变传输字节的编码。")
        return reply

    def close(self,response):
        if not response.isclosed():
            response.close()
        response.release_conn()


class RangeBook:
    """Portable, bounded recovery hints for digest-pinned files.

    A record follows the data flush. Hints from another computer do not
    authorize publication. The block digests, first range and publisher's
    whole-file digest are checked again, including after sparse writes.
    """
    RECORD=struct.Struct("<QI32s")

    def __init__(self,part,identity,metadata):
        self.path=safe(part.with_suffix(".ranges"))
        self.header=b"FTR2"+hashlib.sha256(pack([identity,metadata]).encode()).digest()
        self.cap=(metadata["size"]//metadata["block"]+3)*self.RECORD.size

    def load(self,*,allow_torn_header=False):
        self.original=b""
        self.observed_header=self.header
        if not self.path.exists():
            with self.path.open("xb") as stream:
                stream.write(self.header)
                stream.flush()
                os.fsync(stream.fileno())
            return []
        if self.path.stat().st_size>len(self.header)+self.cap*4:
            raise Fault("source_invalid","原分块登记超过预期大小，已保留。")
        with self.path.open("rb") as stream:
            self.observed_header=stream.read(len(self.header))
            if self.observed_header!=self.header:
                # Interrupted first registration: only an exact prefix may
                # be rebuilt. Never infer ownership of an unregistered part.
                if allow_torn_header and self.header.startswith(self.observed_header):
                    return []
                raise Fault("source_changed","断点文件与发布清单不匹配，已保留。")
            data=stream.read(self.cap*4+1)
        if len(data)>self.cap*4:
            raise Fault("source_invalid","原分块登记超过预期大小，已保留。")
        self.original=data
        aligned=len(data)//self.RECORD.size*self.RECORD.size
        return [dict(start=n,length=length,sha=digest.hex())
                for n,length,digest in self.RECORD.iter_unpack(data[:aligned])]

    def reconcile(self,verified):
        # Carry only blocks rehashed from this .part across disks. Rebuild a
        # torn tail as well as pins committed to SQLite just before an exit.
        data=b"".join(self.RECORD.pack(n,length,bytes.fromhex(sha)) for n,length,sha in verified)
        if data==self.original and self.observed_header==self.header:
            return
        with safe(self.path,file=True).open("rb") as stream:
            if stream.read(len(self.header)+len(self.original)+1)!=self.observed_header+self.original:
                raise Fault("source_changed","断点文件已变化，已保留。")
        atomic(self.path,self.header+data)

    def remember(self,start,length,digest):
        with safe(self.path,file=True).open("ab") as stream:
            if (stream.tell()-len(self.header))%self.RECORD.size or stream.tell()+self.RECORD.size>len(self.header)+self.cap:
                raise Fault("source_changed","断点文件已变化，请重新核验。")
            stream.write(self.RECORD.pack(start,length,bytes.fromhex(digest)))

    def close(self):
        with safe(self.path,file=True).open("rb") as stream:
            if stream.read(len(self.header))!=self.header:
                return
        self.path.unlink()


class TransferMeter:
    """Effective rate of *new* payload committed to disk over recent seconds."""
    def __init__(self):
        self.samples=deque([(time.monotonic(),0)])

    def read(self,written,remaining):
        now=time.monotonic()
        points=self.samples
        # Retain one sample before the window, so slow blocks still count.
        while len(points)>1 and points[1][0]<=now-15:
            points.popleft()
        if now-points[-1][0]>=.25:
            points.append((now,written))
        seconds=now-points[0][0]
        if seconds<1 or remaining<=0 or written<=points[0][1]:
            return {}
        rate=max(1,int((written-points[0][1])/seconds))
        return dict(rate=rate,eta=(remaining+rate-1)//rate)


class Transfer:
    """One transfer at a time per destination. Sender selection is never browser code."""
    def __init__(self,store,library,root,web,cancel,report,event,*,workers=4,block=4*MIB,floor=RESERVE):
        self.store=store
        self.library=library
        self.root=safe(root)
        self.web=web
        self.cancel=cancel
        self.report=report
        self.event=event
        self.workers=max(1,min(4,workers))
        self.window=min(2,self.workers)
        self.block=block
        self.floor=floor
        self.lock=threading.Lock()
        self.retry_epoch=0
        self.latest={}

    def _retry(self,operation,urls,cancel):
        for attempt in range(4):
            cancel()
            with self.lock:
                url=urls[0]
            try:
                return operation(url)
            except Exception as exc:
                error=classify(exc)
                # All mirrors were explicitly supplied with one SHA-256.
                # A removed file or unsupported ranges can be local to one
                # host. Never override access denials, TLS or integrity errors.
                unavailable=len(urls)>1 and error.code in ("not_found","range")
                if (not (unavailable or error.retryable) or attempt==3 or (error.retry_after or 0)>60):
                    raise error from exc
                seconds=0 if unavailable else max(2**attempt,error.retry_after or 0)
                with self.lock:
                    if unavailable:
                        self.unsuitable.add(url)
                    replacement=next((u for u in urls if u!=url and u not in self.unsuitable),None)
                    if unavailable and not replacement:
                        raise error from exc
                    # Share the working source across subsequent blocks. A
                    # delayed failure must not rotate a newer choice back.
                    if replacement and urls[0]==url:
                        urls[:]=[replacement,*(u for u in urls if u!=replacement)]
                    switched=urls[0]!=url
                    self.window=max(1,self.window//2)
                    self.retry_epoch+=1
                self.event("retry",dict(code=error.code,attempt=attempt+1,wait=seconds,mirror=switched))
                saved={k:v for k,v in self.latest.items() if k not in ("rate","eta","connections")}
                self.report("等待来源重试",retry=attempt+1,wait=seconds,code=error.code,**saved)
                wait_until(time.monotonic()+seconds,cancel)
        raise Fault("disconnected")

    def _read(self,response,want,cancel,*,check_end=False):
        output=bytearray()
        while len(output)<want or check_end:
            cancel()
            remaining=want-len(output)
            try:
                chunk=response.read(min(256*1024,remaining) if remaining else 1)
            except TimeoutError:
                raise Fault("network_timeout") from None
            except Exception as err:
                if isinstance(err,ssl.SSLError) or type(err).__name__=="SSLError":
                    raise Fault("tls") from None
                if type(err).__name__ in ("ReadTimeoutError","TimeoutError"):
                    raise Fault("network_timeout") from None
                raise Fault("disconnected") from None
            if not chunk:
                if not remaining:
                    break
                raise Fault("disconnected","数据块提前结束。")
            if len(chunk)>remaining:
                raise Fault("response_invalid","来源返回了请求范围以外的内容。")
            output.extend(chunk)
        return bytes(output)

    def fetch(self,target,urls,*,sha256=None,md5=None,size=None,validator=None,
              max_size=64*GIB,legacy_part=None):
        self.latest={}
        self.unsuitable=set()
        urls=list(dict.fromkeys(urls))
        if not urls or len(urls)>3 or (len(urls)>1 and not sha256):
            raise Fault("source_invalid","备用来源必须提供同一文件的 SHA-256。")
        for url in urls:
            allowed(url)
        if ((sha256 and not re.fullmatch("[a-f0-9]{64}",sha256))
                or (md5 and not re.fullmatch("[a-f0-9]{32}",md5))
                or (size is not None and not 0<size<=max_size)
                or not (sha256 or md5 or (validator and size))):
            raise Fault("source_invalid","需要可靠的文件摘要或已登记的版本和长度。")
        target=safe(target)
        if not target.is_relative_to(self.root):
            raise Fault("unsafe_path")
        target.parent.mkdir(parents=True,exist_ok=True)
        key=hashlib.sha256(pack([self.library,str(target),sha256,md5,validator,urls[0] if not (sha256 or md5) else None]).encode()).hexdigest()
        disk_key=(hashlib.sha256(pack([target.relative_to(self.root).as_posix(),sha256,md5,
                                       self.block]).encode()).hexdigest() if (sha256 or md5) else key)
        part=safe(target.parent/(".ft-"+disk_key[:24]+".part"))
        if target.exists():
            sha,check=digests(target,self.cancel,self.report)
            if ((size and size!=target.stat().st_size) or (sha256 and sha256!=sha) or (md5 and md5!=check)):
                raise Fault("hash_mismatch","已有同名文件与清单不符，原件已保留。")
            if not (sha256 or md5):
                pinned=self.store.download_pin(key)
                if not pinned:
                    raise Fault("version_conflict","已有文件须先对照本机保存的摘要核验。")
                if pinned!=sha:
                    raise Fault("hash_mismatch")
            self.store.close_checkpoint(key)
            self.event("reused",{"bytes":target.stat().st_size})
            return target,sha
        initial=min(self.block,256*1024)
        # Weak ETags cannot identify ranges of a byte-exact representation.
        if validator and validator.startswith("W/") and not (sha256 or md5):
            return self._whole(target,urls,sha256,md5,size,validator,max_size,key)
        def probe(url):
            reply=self.web.open(url,{"Range":f"bytes=0-{initial-1}"},self.cancel)
            # A server ignoring Range has already sent the full response.
            # Hand the open stream to the whole-file path, including ownership.
            if reply.status==200:
                if len(urls)>1:
                    try:
                        if part.exists() and part.stat().st_size:
                            raise Fault("range")
                    except BaseException:
                        self.web.close(reply)
                        raise
                return None,None,reply
            try:
                m=re.fullmatch(r"bytes 0-(\d+)/(\d+)",reply.headers.get("Content-Range",""))
                if not m:
                    raise Fault("range")
                end,total=map(int,m.groups())
                if not 0<total<=max_size or end!=min(initial,total)-1 or (size and size!=total):
                    raise Fault("source_changed")
                if validator and version_of(reply.headers,validator)!=validator:
                    raise Fault("source_changed")
                declared=response_size(reply.headers,end+1)
                data=self._read(reply,end+1,self.cancel,check_end=declared is None)
                return data,total,version_of(reply.headers)
            finally:
                self.web.close(reply)
        first,total,version=self._retry(probe,urls,self.cancel)
        if first is None:
            try:
                if part.exists() and part.stat().st_size:
                    raise Fault("range")
            except BaseException:
                self.web.close(version)
                raise
            return self._whole(target,urls,sha256,md5,size,validator,max_size,key,opened=version)
        metadata=dict(size=total,block=self.block,version=None if sha256 or md5 else version,
                      pinned=sha256 or md5 or validator)
        book=RangeBook(part,disk_key,metadata) if (sha256 or md5) else None
        if part.exists() and (not book or not book.path.exists()):
            with self.store.connection() as con:
                if not con.execute("SELECT 1 FROM checkpoint WHERE id=?",(key,)).fetchone():
                    raise Fault("version_conflict","找到了未登记的临时文件，已保留。")
        prior=self.store.checkpoint(key,self.library,metadata)
        local={r["start"]:r for r in prior}
        if book:
            recover=bool(local) or not part.exists() or not part.stat().st_size
            hints={r["start"]:r for r in book.load(allow_torn_header=recover)}
            prior=list({**hints,**local}.values())
        if part.exists() and part.stat().st_size>total:
            raise Fault("source_changed")
        # Only a version-pinned legacy prefix is read; its source is never modified.
        legacy=None
        if legacy_part is not None and (sha256 or md5) and not any(
                part.parent.glob(part.name+".invalid-*")):
            legacy=safe(legacy_part)
            if not legacy.is_file() or not legacy.is_relative_to(self.root):
                legacy=None
        received=0
        verified=0
        readback={} if not (sha256 or md5) else None
        with part.open("r+b" if part.exists() else "x+b") as out:
            confirmed=set()
            positions=[0]+list(range(len(first),total,self.block))
            lengths={n:(len(first) if n==0 else min(self.block,total-n)) for n in positions}
            imported=[]
            for row in prior:
                self.cancel()
                n=row["start"]
                if lengths.get(n)==row["length"]:
                    out.seek(n)
                    data=out.read(row["length"])
                    if len(data)==row["length"] and hashlib.sha256(data).hexdigest()==row["sha"]:
                        if n not in local:
                            imported.append((n,len(data),row["sha"]))
                            if len(imported)>=128:
                                self.store.pin(key,imported)
                                imported.clear()
                        if readback is not None:
                            readback[n]=(len(data),row["sha"])
                        confirmed.add(n)
                        verified+=len(data)
                        self.report("核对已保存的数据块",label=target.name,done=verified,total=total,unit="bytes")
                        continue
                if n in local:
                    self.store.discard_block(key,n)
            if imported:
                self.store.pin(key,imported)
            self.latest=dict(done=verified,total=total,unit="bytes",mode="ranges",reused=verified,label=target.name)
            self.report("核对剩余空间",**self.latest)
            check_room(target.parent,total-verified,self.floor)
            if book:
                book.reconcile((r["start"],r["length"],r["sha"]) for r in prior if r["start"] in confirmed)
                if book.observed_header!=book.header:
                    self.event("checkpoint_rebuilt",{"bytes":verified})
            checked=verified
            def persist(n,data):
                nonlocal verified,checked
                if verified-checked>=64*MIB:
                    check_room(target.parent,total-verified,self.floor)
                    checked=verified
                self.cancel()
                if len(data)!=lengths[n]:
                    raise Fault("range")
                out.seek(n)
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
                digest=hashlib.sha256(data).hexdigest()
                self.store.pin(key,[(n,len(data),digest)])
                if readback is not None:
                    readback[n]=(len(data),digest)
                if book:
                    book.remember(n,len(data),digest)
                confirmed.add(n)
                verified+=len(data)
            if 0 not in confirmed:
                persist(0,first)
                received+=len(first)
            else:
                out.seek(0)
                if out.read(len(first))!=first:
                    raise Fault("source_changed","断点起始内容与来源不匹配。")
            if legacy:
                with legacy.open("rb") as src:
                    if src.read(len(first))==first:
                        for n in positions:
                            if n in confirmed:
                                continue
                            src.seek(n)
                            data=src.read(lengths[n])
                            if len(data)<lengths[n]:
                                break
                            persist(n,data)
                            self.report("核对旧版下载片段",done=verified,total=total,unit="bytes",label=target.name)
            reused=verified-received
            if reused:
                self.event("resume",{"bytes":reused,"blocks":len(confirmed)})
            # Exclude probing, hashing and reuse from the rate and time forecast.
            probe_size=received
            meter=TransferMeter()
            def progress():
                self.latest=dict(done=verified,total=total,unit="bytes",received=received,mode="ranges",
                                 reused=reused,connections=min(self.window,len(positions)-len(confirmed)),
                                 label=target.name,**meter.read(received-probe_size,total-verified))
                self.report("下载并保存数据块",**self.latest)
            progress()
            aborted=threading.Event()
            def cancel():
                if aborted.is_set():
                    raise Fault("cancelled")
                self.cancel()
            def piece(n):
                end=n+lengths[n]-1
                def obtain(url):
                    headers={"Range":f"bytes={n}-{end}"}
                    if version and len(urls)==1:
                        headers["If-Range"]=version
                    response=self.web.open(url,headers,cancel)
                    try:
                        if response.status!=206:
                            raise Fault("source_changed" if version and len(urls)==1 else "range")
                        if response.headers.get("Content-Range")!=f"bytes {n}-{end}/{total}":
                            raise Fault("source_changed")
                        if (len(urls)==1 and version and version_of(response.headers)!=version
                                or validator and version_of(response.headers,validator)!=validator):
                            raise Fault("source_changed")
                        declared=response_size(response.headers,lengths[n])
                        return self._read(response,lengths[n],cancel,check_end=declared is None)
                    finally:
                        self.web.close(response)
                return self._retry(obtain,urls,cancel)
            remaining=iter(n for n in positions if n not in confirmed)
            pending={}
            with futures.ThreadPoolExecutor(max_workers=self.workers) as pool:
                streak=0
                epoch=self.retry_epoch
                def fill():
                    while len(pending)<self.window:
                        cancel()
                        n=next(remaining,None)
                        if n is None:
                            break
                        pending[pool.submit(piece,n)]=n
                try:
                    while True:
                        cancel()
                        fill()
                        if not pending:
                            break
                        done,_=futures.wait(pending,timeout=.2,return_when=futures.FIRST_COMPLETED)
                        for job in done:
                            n=pending.pop(job)
                            data=job.result()
                            # Keep a spare network slot busy during a disk
                            # flush. A single connection stays strictly serial.
                            if self.window>1:
                                fill()
                            received+=len(data)
                            persist(n,data)
                            with self.lock:
                                if self.retry_epoch!=epoch:
                                    streak=0
                                    epoch=self.retry_epoch
                                else:
                                    streak+=1
                                if streak>=self.window:
                                    self.window=min(self.workers,self.window+1)
                                    streak=0
                            progress()
                finally:
                    aborted.set()
                    for job in pending:
                        job.cancel()
        self.cancel()
        if verified!=total or part.stat().st_size!=total:
            raise Fault("range")
        stamp=identity(part)
        sha,actual_md5=digests(part,self.cancel,self.report,blocks=readback)
        if (sha256 and sha!=sha256) or (md5 and actual_md5!=md5):
            # Keep evidence; never re-adopt an invalid prefix on the next attempt.
            bad=part.with_name(part.name+".invalid-"+sha[:12]+"-"+str(time.time_ns()))
            publish(part,bad)
            if book:
                book.close()
            self.store.close_checkpoint(key)
            raise Fault("hash_mismatch","未接入。错误版本已单独保留。")
        self.cancel()
        self.store.download_pin(key,sha)
        self.cancel()
        if identity(part)!=stamp:
            raise Fault("source_changed","下载文件在发布前发生变化，未接入。")
        publish(part,target)
        if book:
            book.close()
        self.store.close_checkpoint(key)
        return target,sha

    def _whole(self,target,urls,sha256,md5,size,validator,max_size,key,*,opened=None):
        def transfer(url):
            nonlocal opened
            self.latest={}
            # This file is disposable only because it was created with 'xb'
            # by this attempt. Existing partial files are never truncated.
            temp=safe(target.parent/(".whole-"+os.urandom(16).hex()+".tmp"))
            mine=False
            if opened is not None:
                response,opened=opened,None
            else:
                response=self.web.open(url,{},self.cancel)
            try:
                total=response_size(response.headers)
                if total is None:
                    raise Fault("response_invalid","来源没有提供完整文件的长度。")
                if (response.status!=200 or not 0<total<=max_size or (size and total!=size)
                        or (validator and version_of(response.headers,validator)!=validator)):
                    raise Fault("source_changed")
                check_room(target.parent,total,self.floor)
                sha=hashlib.sha256()
                check=hashlib.md5()
                done=checked=0
                meter=TransferMeter()
                with temp.open("xb") as out:
                    mine=True
                    while done<total:
                        if done-checked>=64*MIB:
                            check_room(target.parent,total-done,self.floor)
                            checked=done
                        part=self._read(response,min(self.block,total-done),self.cancel)
                        sha.update(part)
                        check.update(part)
                        out.write(part)
                        out.flush()
                        os.fsync(out.fileno())
                        done+=len(part)
                        self.latest=dict(done=done,total=total,unit="bytes",label=target.name,mode="whole",
                                         received=done,connections=1,**meter.read(done,total-done))
                        self.report("整份下载，来源不支持分块",**self.latest)
                self.cancel()
                stamp=identity(temp)
                if ((sha256 and sha.hexdigest()!=sha256) or (md5 and check.hexdigest()!=md5)
                        or digests(temp,self.cancel)[0]!=sha.hexdigest()):
                    raise Fault("hash_mismatch")
                self.store.download_pin(key,sha.hexdigest())
                self.cancel()
                if identity(temp)!=stamp:
                    raise Fault("source_changed","下载文件在发布前发生变化，未接入。")
                publish(temp,target)
                return target,sha.hexdigest()
            finally:
                try:
                    self.web.close(response)
                finally:
                    if mine:
                        temp.unlink(missing_ok=True)
        try:
            self.event("whole_file",{"resume_supported":False})
            return self._retry(transfer,urls,self.cancel)
        finally:
            if opened is not None:
                self.web.close(opened)


def version_of(headers,expected=None):
    tag=headers.get("ETag","")
    modified=headers.get("Last-Modified","")
    if expected and expected in (tag,modified):
        return expected
    return tag if re.fullmatch(r'"[^"]+"',tag) else modified or None
