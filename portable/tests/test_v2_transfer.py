"""Only a loopback HTTP server answers the desktop download tests."""
from collections import Counter
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'app')]

import transport
from store_v2 import Store
from diagnostics import Fault

SOURCE="https://ftp.ncbi.nlm.nih.gov/synthetic-inert"
ALTERNATE="https://zenodo.org/synthetic-inert"
BLOCK=64*1024
PAYLOAD=b"".join(bytes([i])*BLOCK for i in range(14))+b"last"
EXPECTED=hashlib.sha256(PAYLOAD).hexdigest()


class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        span=self.headers.get("Range")
        first,last=(0,len(PAYLOAD)-1) if not span else map(int,re.findall(r"\d+",span))
        last=min(len(PAYLOAD)-1,last)
        fixture=self.server.fixture
        with fixture.lock:
            fixture.count[first]+=1
            number=fixture.count[first]
            fixture.active+=1
            fixture.peak=max(fixture.peak,fixture.active)
        try:
            if fixture.delay:
                time.sleep(fixture.delay)
            mode=fixture.mode
            if mode=="long-throttle":
                self.send_response(429)
                self.send_header("Retry-After","3600")
                self.end_headers()
                return
            if mode=="denied":
                self.send_error(403)
                return
            if mode=="throttle" and number==1 and first==BLOCK:
                self.send_response(429)
                self.send_header("Retry-After","1")
                self.end_headers()
                return
            if mode=="unavailable" and first==0 and number==1:
                self.send_error(503)
                return
            if mode in ("whole","weak","whole-short","whole-bad-length"):
                self.send_response(200)
                first,last=0,len(PAYLOAD)-1
            else:
                self.send_response(206)
                begin=first+1 if mode=="wrong-offset" and first else first
                self.send_header("Content-Range",f"bytes {begin}-{last}/{len(PAYLOAD)}")
            self.send_header("ETag",'W/"v1"' if mode=="weak" else
                             '"v2"' if mode in ("changed","same-date") and first else '"v1"')
            if mode=="same-date":
                self.send_header("Last-Modified","Wed, 21 Oct 2015 07:28:00 GMT")
            data=PAYLOAD[first:last+1]
            if mode in ("bad-length","whole-bad-length"):
                self.send_header("Content-Length","-1")
            elif mode=="wrong-first" and first==0:
                self.send_header("Content-Length",str(len(data)+1))
            elif mode=="wrong-piece" and first>0:
                self.send_header("Content-Length",str(len(data)+1))
            elif mode=="extra" and first:
                data+=b"unexpected"
            elif mode!="no-length":
                self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            if mode=="whole-short" and number==1:
                data=data[:500]
            if mode=="short" and first==BLOCK and number==1:
                data=data[:100]
            if mode=="corrupt" and first==BLOCK:
                data=b'X'*len(data)
            try:
                self.wfile.write(data)
            except (ConnectionError,OSError):
                pass
        finally:
            with fixture.lock:
                fixture.active-=1


class Loopback:
    def __init__(self):
        self.count=Counter()
        self.hosts=[]
        self.lock=threading.Lock()
        self.active=self.peak=0
        self.mode=""
        self.delay=0
        self.httpd=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
        self.httpd.fixture=self
        self.thread=threading.Thread(target=lambda:self.httpd.serve_forever(.025),daemon=True)
        self.thread.start()

    def open(self,url,headers,cancel):
        self.hosts.append(url)
        conn=http.client.HTTPConnection("127.0.0.1",self.httpd.server_port,timeout=5)
        conn.request("GET","/example",headers=headers)
        reply=conn.getresponse()
        if reply.status>=400:
            err=transport.http_error(reply.status,transport.after(reply.headers))
            self.close(reply)
            raise err
        return reply

    def close(self,reply):
        reply.close()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()


class Downloads(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        self.addCleanup(temp.cleanup)
        top=Path(temp.name)
        self.root=top/"资料"
        self.root.mkdir()
        self.store=Store(top/"system")
        self.lib=self.store.connect(self.root,"created")
        self.net=Loopback()
        self.addCleanup(self.net.stop)
        self.events=[]
        self.stop=False
        self.cutoff=0

    def download(self,name="a",*,workers=4,urls=(SOURCE,),legacy=None,floor=0):
        def cancel():
            if self.stop:
                raise Fault("cancelled")
        def progress(phase,**info):
            if phase=="整份下载，来源不支持分块":
                self.assertEqual(info["mode"],"whole")
                self.assertEqual(info["done"],info["received"])
            if phase=="下载并保存数据块":
                self.assertEqual(info["mode"],"ranges")
                self.assertEqual(info["done"],info["received"]+info["reused"])
                with self.store.connection() as db:
                    saved=db.execute("""SELECT sum(b.length) FROM block b JOIN checkpoint c ON b.id=c.id
                                        WHERE c.library=?""",(self.lib,)).fetchone()[0]
                self.assertEqual(saved,info["done"])
                if self.cutoff and saved>=self.cutoff:
                    self.stop=True
        obj=transport.Transfer(self.store,self.lib,self.root,self.net,cancel,progress,
                               lambda k,d:self.events.append((k,d)),block=BLOCK,workers=workers,floor=floor)
        return obj.fetch(self.root/name,urls,sha256=EXPECTED,legacy_part=legacy)

    def test_proxy_auth_tls_dns_and_connect_errors_are_distinct_and_private(self):
        import socket
        import ssl
        import urllib3
        from unittest.mock import Mock
        from diagnostics import classify
        web=transport.Web()
        errors=urllib3.exceptions
        secret="private-proxy-marker"
        proxy="http://user:"+secret+"@proxy.invalid:8000"
        with patch("urllib.request.getproxies",return_value={"https":proxy}), \
                patch("urllib.request.proxy_bypass",return_value=False), \
                patch.object(urllib3,"ProxyManager",side_effect=ValueError(proxy)), \
                self.assertRaises(Fault) as invalid:
            web.open(SOURCE,{},lambda:None)
        self.assertEqual(invalid.exception.code,"proxy")
        self.assertNotIn(secret,str(invalid.exception.public(local=True)))
        pool=Mock()
        dns=socket.gaierror(-2,secret)
        self.assertEqual(classify(dns).code,"dns")
        with patch.object(web,"_pool",return_value=pool),patch.object(web,"_admit"):
            for exc,code,transient in [
                (errors.ProxyError(proxy,OSError("Tunnel connection failed: 407 "+secret)),"proxy_auth",False),
                (errors.ProxyError(proxy,OSError(secret)),"proxy",False),
                (errors.ProxyError(proxy,ssl.SSLError(secret)),"tls",False),
                (errors.NameResolutionError("host",None,dns),"dns",True),
                (errors.NewConnectionError(None,secret),"disconnected",True),
                (errors.ConnectTimeoutError(secret),"network_timeout",True),
                (errors.SSLError(secret),"tls",False)]:
                with self.subTest(code=code):
                    pool.request.side_effect=exc
                    with self.assertRaises(Fault) as failure:
                        web.open(SOURCE,{},lambda:None)
                    self.assertEqual(failure.exception.code,code)
                    self.assertEqual(failure.exception.retryable,transient)
                    self.assertNotIn(secret,str(failure.exception.public(local=True)))
            pool.request.side_effect=None
            for status,code in [(403,"network_access"),(407,"proxy_auth"),(511,"portal"),(302,"redirect")]:
                reply=Mock(status=status,headers={"Location":proxy})
                pool.request.return_value=reply
                with self.assertRaises(Fault) as failure:
                    web.open(SOURCE,{},lambda:None)
                self.assertEqual(failure.exception.code,code)
                self.assertFalse(failure.exception.retryable)
                self.assertNotIn(secret,str(failure.exception.public(local=True)))
                reply.release_conn.assert_called_once()

    def test_tls_failure_in_body_never_rotates_to_a_mirror(self):
        import ssl
        from unittest.mock import Mock
        stream=Mock()
        stream.read.side_effect=ssl.SSLError("test-only TLS failure")
        transfer=transport.Transfer(self.store,self.lib,self.root,self.net,lambda:None,
                                    lambda *a,**kw:None,lambda *a:None)
        sources=[SOURCE,ALTERNATE]
        with self.assertRaises(Fault) as failure:
            transfer._retry(lambda url:transfer._read(stream,1,lambda:None),sources,lambda:None)
        self.assertEqual(failure.exception.code,"tls")
        self.assertEqual(sources,[SOURCE,ALTERNATE])
        stream.read.assert_called_once()

    def test_rate_excludes_reused_bytes_and_handles_slow_blocks(self):
        with patch.object(transport.time,"monotonic",side_effect=[0,.5,2,18,70,90]):
            meter=transport.TransferMeter()
            self.assertEqual(meter.read(0,1500),{})
            self.assertEqual(meter.read(1000,5001),dict(rate=500,eta=11))
            self.assertEqual(meter.read(2600,3401),dict(rate=100,eta=35))
            self.assertEqual(meter.read(5200,801),dict(rate=50,eta=17))
            self.assertEqual(meter.read(6001,0),{})

    def test_moved_disk_without_a_profile_uses_only_valid_saved_blocks(self):
        self.cutoff=6*BLOCK
        with self.assertRaises(Fault):
            self.download(workers=1)
        old=self.root
        self.root=old.parent/"另一台电脑"/"资料副本"
        shutil.copytree(old,self.root)
        self.net.count.clear()
        self.stop=False
        self.cutoff=0
        self.store=Store(old.parent/"另一套管理记录")
        self.lib=self.store.connect(self.root,"attached")
        part=next(self.root.glob("*.part"))
        with part.open("rb+") as f:
            f.seek(2*BLOCK)
            f.write(b"modified")
        with next(self.root.glob("*.ranges")).open("ab") as f:
            f.write(b"torn")
        path,sha=self.download()
        self.assertEqual(sha,EXPECTED)
        self.assertEqual(path.read_bytes(),PAYLOAD)
        self.assertEqual(self.net.count[2*BLOCK],1)
        self.assertNotIn(3*BLOCK,self.net.count)
        self.assertNotIn(4*BLOCK,self.net.count)
        self.assertFalse(list(self.root.glob("*.ranges")))
        self.assertTrue(list(old.glob("*.ranges")))
        self.assertTrue(list(old.glob("*.part")))

    def test_torn_range_header_requires_a_matching_local_checkpoint_or_empty_part(self):
        self.cutoff=4*BLOCK
        with self.assertRaises(Fault):
            self.download(workers=1)
        book=next(self.root.glob("*.ranges"))
        part=next(self.root.glob("*.part"))
        saved=part.read_bytes()
        valid=book.read_bytes()
        self.stop=False
        self.cutoff=0
        book.write_bytes(b"unrelated")
        with self.assertRaises(Fault) as bad:
            self.download(workers=1)
        self.assertEqual(bad.exception.code,"source_changed")
        self.assertEqual(book.read_bytes(),b"unrelated")
        book.write_bytes(valid[:11])
        old,self.store=self.store,Store(self.root.parent/"empty-manager")
        original_key,self.lib=self.lib,self.store.connect(self.root,"attached")
        with self.assertRaises(Fault) as orphan:
            self.download(workers=1)
        self.assertEqual(orphan.exception.code,"source_changed")
        self.assertEqual(part.read_bytes(),saved)
        self.assertEqual(book.read_bytes(),valid[:11])
        self.store,self.lib=old,original_key
        self.net.count.clear()
        self.assertEqual(self.download(workers=1)[1],EXPECTED)
        self.assertNotIn(BLOCK,self.net.count)
        self.assertIn(("checkpoint_rebuilt",dict(bytes=len(saved))),self.events)
        self.assertFalse(part.exists() or book.exists())
        # A crash before the first block can also leave a truncated header.
        (self.root/"a").rename(self.root/"verified-a")
        book.write_bytes(valid[:6])
        self.assertEqual(self.download(workers=1)[1],EXPECTED)
        self.assertIn(("checkpoint_rebuilt",dict(bytes=0)),self.events)

    def test_torn_tail_survives_two_moves_and_a_second_interruption(self):
        self.cutoff=5*BLOCK
        with self.assertRaises(Fault) as caught:
            self.download(workers=1)
        self.assertEqual(caught.exception.code,"cancelled")
        torn=next(self.root.glob("*.ranges"))
        with torn.open("ab") as stream:
            stream.write(b"half a record")
        original=torn.read_bytes()
        for stage in (1,2):
            prior=self.root
            self.root=prior.parent/("copy"+str(stage))
            shutil.copytree(prior,self.root)
            self.store=Store(prior.parent/("manager"+str(stage)))
            self.lib=self.store.connect(self.root,"attached")
            self.stop=False
            self.net.count.clear()
            if stage==1:
                self.cutoff=10*BLOCK
                with self.assertRaises(Fault) as caught:
                    self.download(workers=1)
                self.assertEqual(caught.exception.code,"cancelled")
                self.assertEqual(set(self.net.count),{0,*(i*BLOCK for i in range(5,10))})
            else:
                self.cutoff=0
                path,sha=self.download(workers=1)
                self.assertEqual(sha,EXPECTED)
                self.assertEqual(path.read_bytes(),PAYLOAD)
                self.assertEqual(set(self.net.count),{0,*(i*BLOCK for i in range(10,15))})
        self.assertEqual(torn.read_bytes(),original)

    def test_migration_carries_only_portable_pairs_and_reuses_verified_ranges(self):
        import library_v2 as lib
        import migration_v2 as migrate
        service=lib.LibraryService(self.root.parent/"checkpoints")
        self.addCleanup(service.close)
        parent=self.root
        self.lib=service.connect("new",str(parent))["library"]
        self.store=service.store
        self.root=parent/lib.LEAF
        name=".fish-v2/archives/"+EXPECTED+"/source.bin"
        self.cutoff=5*BLOCK
        with self.assertRaises(Fault):
            self.download(name,workers=1)
        unstamped=(self.root/name).parent/(".ft-"+"d"*24+".part")
        unstamped.write_bytes(b"not portable")
        target=self.root.parent/"target"
        target.mkdir()
        preview=migrate.plan(service,self.lib,str(target))
        self.assertEqual((preview["files"],preview["partial"],preview["skipped"]),(0,1,1))
        args={k:preview[k] for k in ("path","token","quote")}
        job=service.enqueue(self.lib,"migrate_library",args,lib.uid())
        start=time.monotonic()
        while time.monotonic()-start<30:
            record=self.store.get("job",job)
            if record["status"] not in ("running","queued"):
                break
            time.sleep(.05)
        self.assertEqual(record["status"],"complete",record.get("error"))
        new=json.loads(record["receipt"])["destination"]
        self.assertNotEqual(self.lib,new)
        self.store.select(new)
        old=self.root
        self.lib=new
        self.root=target/lib.LEAF
        self.assertFalse((self.root/unstamped.relative_to(old)).exists())
        self.stop=False
        self.cutoff=0
        self.net.count.clear()
        path,sha=self.download(name,workers=1)
        self.assertEqual(path.read_bytes(),PAYLOAD)
        self.assertEqual(sha,EXPECTED)
        self.assertEqual(set(self.net.count),{0,*(i*BLOCK for i in range(5,15))})
        with self.store.connection() as db:
            saved=db.execute("""SELECT c.library,sum(b.length) FROM block b JOIN checkpoint c ON b.id=c.id
                                GROUP BY c.library""").fetchall()
        self.assertEqual(len(saved),1)
        self.assertNotEqual(saved[0][0],new)
        self.assertEqual(saved[0][1],5*BLOCK)
        self.assertEqual(unstamped.read_bytes(),b"not portable")
        self.assertTrue(list(old.rglob("*.ranges")))

    def test_interruption_local_damage_and_restart_only_refetch_bad_blocks(self):
        self.cutoff=BLOCK*5
        with self.assertRaises(Fault) as ctx:
            self.download(workers=1)
        self.assertEqual(ctx.exception.code,"cancelled")
        self.assertFalse((self.root/"a").exists())
        part=next(self.root.glob("*.part"))
        with part.open("r+b") as out:
            out.seek(2*BLOCK)
            out.write(b"changed")
        self.stop=False
        self.cutoff=0
        self.store=Store(self.store.home)
        path,sha=self.download()
        self.assertEqual(path.read_bytes(),PAYLOAD)
        self.assertEqual(sha,EXPECTED)
        self.assertEqual(self.net.count[2*BLOCK],2)
        self.assertEqual(self.net.count[BLOCK],1)
        self.assertEqual(self.net.count[3*BLOCK],1)
        self.assertTrue(any(k=="resume" for k,d in self.events))
        count=sum(self.net.count.values())
        self.download()
        self.assertEqual(sum(self.net.count.values()),count)

    def test_validator_only_first_download_rejects_a_changed_block_before_pinning(self):
        changed=False
        def damage(phase,**state):
            nonlocal changed
            if phase=="下载并保存数据块" and state["done"]==len(PAYLOAD) and not changed:
                part,=self.root.glob("*.part")
                with part.open("r+b") as f:
                    f.seek(2*BLOCK)
                    f.write(b"bad")
                    f.flush()
                    os.fsync(f.fileno())
                changed=True
        obj=transport.Transfer(self.store,self.lib,self.root,self.net,lambda:None,damage,
                               lambda *a:None,block=BLOCK,floor=0)
        dest=self.root/"verified"
        options=dict(validator='"v1"',size=len(PAYLOAD))
        with self.assertRaises(Fault) as err:
            obj.fetch(dest,[SOURCE],**options)
        self.assertTrue(changed)
        self.assertEqual(err.exception.code,"hash_mismatch")
        self.assertFalse(dest.exists())
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM download").fetchone()[0],0)
        self.assertEqual(obj.fetch(dest,[SOURCE],**options)[1],EXPECTED)
        self.assertEqual(self.net.count[BLOCK],1)
        self.assertEqual(self.net.count[2*BLOCK],2)
        self.assertEqual(self.net.count[3*BLOCK],1)

    def test_late_file_change_between_readback_and_publication_is_rejected(self):
        pin=self.store.download_pin
        for mode in ("ranged","whole"):
            self.net.mode=mode
            obj=transport.Transfer(self.store,self.lib,self.root,self.net,lambda:None,lambda *a,**k:None,
                                   lambda *a:None,block=BLOCK,floor=0)
            directory=self.root/mode
            target=directory/"asset"
            def change(key,sha):
                result=pin(key,sha)
                temp,=[f for f in directory.iterdir() if f.suffix in (".part",".tmp")]
                with temp.open("ab") as out:
                    out.write(b"changed")
                return result
            with patch.object(self.store,"download_pin",side_effect=change),self.assertRaises(Fault) as err:
                obj.fetch(target,[SOURCE],validator='"v1"',size=len(PAYLOAD))
            self.assertEqual(err.exception.code,"source_changed")
            self.assertFalse(target.exists())

    def test_validator_only_recovery_after_publish_before_registration(self):
        for mode in ("ranged","whole"):
            self.net.mode=mode
            obj=transport.Transfer(self.store,self.lib,self.root,self.net,lambda:None,lambda *a,**k:None,
                                   lambda *a:None,block=BLOCK,floor=0)
            target=self.root/mode
            options=dict(validator='"v1"',size=len(PAYLOAD))
            self.assertEqual(obj.fetch(target,[SOURCE],**options)[1],EXPECTED)
            obj.store=Store(self.store.home)
            count=sum(self.net.count.values())
            self.assertEqual(obj.fetch(target,[SOURCE],**options)[1],EXPECTED)
            self.assertEqual(sum(self.net.count.values()),count)
            target.write_bytes(b"!"*len(PAYLOAD))
            with self.assertRaises(Fault) as err:
                obj.fetch(target,[SOURCE],**options)
            self.assertEqual(err.exception.code,"hash_mismatch")

    def test_http_fallback_version_and_permissions(self):
        for mode,code in [("denied","network_access"),("changed","source_changed"),
                          ("wrong-offset","source_changed"),("corrupt","hash_mismatch")]:
            self.net.mode=mode
            with self.assertRaises(Fault) as ctx:
                self.download()
            self.assertEqual(ctx.exception.code,code)
            self.assertFalse((self.root/"a").exists())
            if mode=="denied":
                self.assertEqual(len(self.net.hosts),1)
        self.net.mode="whole"
        self.assertEqual(self.download("whole")[0].read_bytes(),PAYLOAD)

    def test_whole_reuses_first_response_and_retries_only_after_failure(self):
        self.net.mode="whole"
        self.assertEqual(self.download("full")[1],EXPECTED)
        self.assertEqual(self.net.count,{0:1})
        self.net.mode="whole-short"
        self.net.count.clear()
        with patch.object(transport,"wait_until",side_effect=lambda when,cancel:cancel()):
            self.assertEqual(self.download("truncated")[0].read_bytes(),PAYLOAD)
        self.assertEqual(self.net.count,{0:2})
        self.assertFalse(list(self.root.glob(".whole-*")))

    def test_wrong_lengths_are_not_confused_with_bad_input_or_published(self):
        for i,mode in enumerate(("bad-length","whole-bad-length","wrong-first","wrong-piece","extra")):
            self.net.mode=mode
            dest="wire-"+str(i)
            with self.assertRaises(Fault) as error:
                self.download(dest,workers=1)
            self.assertEqual(error.exception.code,"response_invalid",mode)
            self.assertFalse((self.root/dest).exists())
            self.net.mode="no-length"
            self.assertEqual(self.download(dest,workers=1)[1],EXPECTED)

    def test_weak_validator_uses_whole_and_date_does_not_mask_tag_change(self):
        obj=transport.Transfer(self.store,self.lib,self.root,self.net,lambda:None,lambda *a,**k:None,
                               lambda *a:None,block=BLOCK,floor=0,workers=1)
        self.net.mode="weak"
        self.assertEqual(obj.fetch(self.root/"weak",[SOURCE],validator='W/"v1"',size=len(PAYLOAD))[1],EXPECTED)
        self.assertEqual(sum(self.net.count.values()),1)
        self.net.mode="same-date"
        with self.assertRaises(Fault) as e:
            obj.fetch(self.root/"date",[SOURCE],validator="Wed, 21 Oct 2015 07:28:00 GMT",size=len(PAYLOAD))
        self.assertEqual(e.exception.code,"source_changed")
        self.assertFalse((self.root/"date").exists())

    def test_long_backoff_and_range_downgrade_leave_partial_pair_intact(self):
        self.cutoff=2*BLOCK
        with self.assertRaises(Fault):
            self.download(workers=1)
        saved={p:p.read_bytes() for p in self.root.iterdir()}
        self.assertEqual(len(saved),2)
        self.stop=False
        self.cutoff=0
        for mode,code in [("long-throttle","rate_limited"),("whole","range")]:
            self.net.mode=mode
            self.net.count.clear()
            with self.assertRaises(Fault) as e:
                self.download()
            self.assertEqual(e.exception.code,code)
            if mode=="long-throttle":
                self.assertEqual(e.exception.retry_after,3600)
            self.assertEqual(self.net.count,{0:1})
            self.assertEqual(saved,{p:p.read_bytes() for p in self.root.iterdir()})
        self.net.mode=""
        self.assertEqual(self.download()[1],EXPECTED)

    def test_pinned_mirror_survives_retirement_and_resumes_without_repeating_intact_blocks(self):
        self.cutoff=4*BLOCK
        with self.assertRaises(Fault):
            self.download(workers=1)
        self.stop=False
        self.cutoff=0
        self.net.count.clear()
        self.net.hosts.clear()
        original=self.net.open
        def ranges(url,headers,cancel):
            if url==SOURCE:
                self.net.mode="whole"
            else:
                self.net.mode=""
            return original(url,headers,cancel)
        with patch.object(self.net,"open",side_effect=ranges):
            path,sha=self.download(workers=1,urls=(SOURCE,ALTERNATE))
        self.assertEqual((sha,path.read_bytes()),(EXPECTED,PAYLOAD))
        self.assertEqual(self.net.hosts.count(SOURCE),1)
        self.assertNotIn(BLOCK,self.net.count)
        self.assertEqual(self.net.count[0],2)
        self.assertTrue(any(k=="retry" and r["mirror"] and r["code"]=="range" for k,r in self.events))
        for code in ("not_found","network_access","tls","source_changed","proxy","proxy_auth","portal","redirect"):
            visited=[]
            def answer(url,headers,cancel):
                visited.append(url)
                if url==SOURCE:
                    raise Fault(code)
                return original(url,headers,cancel)
            with patch.object(self.net,"open",side_effect=answer):
                if code=="not_found":
                    self.assertEqual(self.download(code,urls=(SOURCE,ALTERNATE))[1],EXPECTED)
                    self.assertEqual(visited.count(SOURCE),1)
                else:
                    with self.assertRaises(Fault) as ex:
                        self.download(code,urls=(SOURCE,ALTERNATE))
                    self.assertEqual(ex.exception.code,code)
                    self.assertEqual(visited,[SOURCE])
                    self.assertFalse((self.root/code).exists())

    def test_no_range_mirror_cycle_and_no_mixed_unchecked_output(self):
        real=self.net.open
        def decline(url,headers,cancel):
            if headers["Range"].startswith("bytes=0-"):
                return real(url,headers,cancel)
            raise Fault("range")
        with patch.object(self.net,"open",side_effect=decline) as opened:
            with self.assertRaises(Fault) as ex:
                self.download(workers=1,urls=(SOURCE,ALTERNATE))
        self.assertEqual(ex.exception.code,"range")
        self.assertEqual(opened.call_count,3)
        self.assertFalse((self.root/"a").exists())
        self.net.mode="corrupt"
        with self.assertRaises(Fault) as bad:
            self.download(workers=1,urls=(SOURCE,ALTERNATE))
        self.assertEqual(bad.exception.code,"hash_mismatch")
        self.assertFalse((self.root/"a").exists())
        self.net.mode=""
        self.assertEqual(self.download()[1],EXPECTED)

    def test_short_body_rate_limit_and_approved_mirror(self):
        with patch.object(transport,"wait_until",side_effect=lambda when,cancel:cancel()):
            for mode in ("unavailable","throttle","short"):
                self.net.mode=mode
                self.net.count.clear()
                self.assertEqual(self.download(mode,urls=(SOURCE,ALTERNATE))[1],EXPECTED)
        self.assertIn(ALTERNATE,self.net.hosts)
        self.assertEqual(len([k for k,d in self.events if k=="retry"]),3)
        with self.assertRaises(Fault):
            self.download("x",urls=("http://127.0.0.1/",))
        with self.assertRaises(Fault) as exc:
            self.download("y",floor=2**61)
        self.assertEqual(exc.exception.code,"space")

    def test_legacy_prefix_read_only_and_unverified_overwrite_denied(self):
        old=self.root/"legacy.part"
        old.write_bytes(PAYLOAD[:BLOCK*5+3])
        before=old.read_bytes()
        self.assertEqual(self.download(legacy=old)[0].read_bytes(),PAYLOAD)
        self.assertEqual(old.read_bytes(),before)
        self.assertNotIn(BLOCK,self.net.count)
        (self.root/"b").write_bytes(b"preserve")
        with self.assertRaises(Fault) as exc:
            self.download("b")
        self.assertEqual(exc.exception.code,"hash_mismatch")
        self.assertEqual((self.root/"b").read_bytes(),b"preserve")

    def test_record_serial_and_adaptive_elapsed(self):
        self.net.delay=.045
        measured=[]
        for n in (1,4):
            self.net.peak=0
            start=time.perf_counter()
            self.assertEqual(self.download("test"+str(n),workers=n)[1],EXPECTED)
            measured.append(dict(limit=n,peak=self.net.peak,seconds=round(time.perf_counter()-start,4)))
        self.assertEqual(measured[0]["peak"],1)
        self.assertGreater(measured[1]["peak"],1)
        self.assertLessEqual(measured[1]["peak"],4)
        print("LOOPBACK_METRICS "+json.dumps(dict(bytes=len(PAYLOAD),server_delay_ms=45,runs=measured)))

    def test_production_size_blocks_integrity_and_elapsed(self):
        from unittest.mock import patch
        # Use the actual block size. Do not make a timing ratio a pass criterion.
        payload=bytes(range(256))*(48*4096)+b"tail"
        expected=hashlib.sha256(payload).hexdigest()
        self.net.delay=.045
        samples={1:[],4:[]}
        with patch.object(sys.modules[__name__],"PAYLOAD",payload):
            # Alternate which mode goes first and keep every elapsed time.
            for attempt,limit in enumerate((1,4,4,1,1,4)):
                destination=self.root/f"larger-{attempt}-{limit}"
                self.net.count.clear()
                self.net.peak=0
                obj=transport.Transfer(self.store,self.lib,self.root,self.net,lambda:None,
                        lambda *a,**k:None,lambda *a:None,workers=limit,floor=0)
                start=time.perf_counter()
                out,got=obj.fetch(destination,[SOURCE],sha256=expected)
                duration=round(time.perf_counter()-start,4)
                calls=sum(self.net.count.values())
                self.assertEqual(calls,1+(len(payload)-256*1024+obj.block-1)//obj.block)
                self.assertEqual(got,expected)
                self.assertEqual(out.stat().st_size,len(payload))
                self.assertGreater(self.net.peak,0 if limit==1 else 1)
                self.assertLessEqual(self.net.peak,limit)
                # The second request should use verified local bytes without HTTP.
                self.assertEqual(obj.fetch(destination,[SOURCE],sha256=expected)[1],expected)
                self.assertEqual(sum(self.net.count.values()),calls)
                samples[limit].append((self.net.peak,calls,duration))
        runs=[]
        for limit,group in samples.items():
            elapsed=[s[2] for s in group]
            runs.append(dict(limit=limit,peak=max(s[0] for s in group),requests=max(s[1] for s in group),
                             repeat_requests=0,seconds=sorted(elapsed)[1],sample_seconds=elapsed))
        print("BLOCK_METRICS "+json.dumps(dict(bytes=len(payload),block=obj.block,server_delay_ms=45,runs=runs)))
