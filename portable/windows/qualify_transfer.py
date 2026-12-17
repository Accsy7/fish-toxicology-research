"""Exercise the installed transfer engine over HTTPS between hosted machines.

Only the artifact ID from this run is accepted. No tokens or redirects enter
the task database, the proof report, the application package or log output.
"""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Lock
import time
from urllib.parse import urlsplit
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from qualify_library import WORK,TEMP,FULL,PROOFS,MIB,ARCHIVE,digest,save,LibraryService,Fault
import transport

repo=os.environ["GITHUB_REPOSITORY"]
assert repo=="Accsy7/fish-toxicology-research"
artifact=os.environ["MEDIA_ID"]
assert re.fullmatch(r"[1-9]\d+",artifact)
check=os.environ["MEDIA_HASH"].removeprefix("sha256:")
assert re.fullmatch("[a-f0-9]{64}",check)
expected=int(os.environ["LIBRARY_SIZE"])
assert (2*1024**3 if FULL else 32*MIB)<expected<3*1024**3
secret=os.environ.pop("GH_TOKEN")
target=WORK/"downloaded.zip"


def locate():
    # The redirect goes to a short-lived data URL. Only api.github.com
    # receives the job token. Do not follow additional redirects.
    conn=http.client.HTTPSConnection("api.github.com",timeout=30)
    try:
        conn.request("GET",f"/repos/{repo}/actions/artifacts/{artifact}/zip",
                     headers={"User-Agent":"FishToxicology-qualification",
                              "Authorization":"Bearer "+secret,"Accept":"application/vnd.github+json"})
        response=conn.getresponse()
        if response.status!=302:
            raise RuntimeError("Artifact lookup returned HTTP "+str(response.status))
        url=response.getheader("Location","")
        p=urlsplit(url)
        if (p.scheme!="https" or not p.hostname or not p.hostname.endswith((
            ".blob.core.windows.net",".actions.githubusercontent.com",".githubusercontent.com"))
                or p.username or p.password or p.fragment or p.port not in (443,None)):
            raise RuntimeError("Unexpected artifact provider")
        # This opt-in fixture is a separate process, never part of the application.
        # A renewal may use a different node. Keep the previously validated
        # addresses usable by in-flight requests in this isolated process only.
        transport.HOSTS=transport.HOSTS | frozenset((p.hostname,))
        transport.allowed(url)
        return url
    finally:
        conn.close()


class Artifact(transport.Web):
    def __init__(self):
        super().__init__()
        self.renew=Lock()
        self.link=locate()
        self.time=time.monotonic()
        self.requests=[]
        self.renewals=0
        self.open_count=self.peak=0

    def open(self,url,headers,cancel):
        assert url==self.initial
        with self.renew:
            if time.monotonic()-self.time>45:
                self.link=locate()
                self.renewals+=1
                self.time=time.monotonic()
            address=self.link
        response=super().open(address,headers,cancel)
        with self.renew:
            self.requests.append((headers["Range"],response.status,int(response.headers.get("Content-Length","0"))))
            response.fish_qualification=True
            self.open_count+=1
            self.peak=max(self.peak,self.open_count)
        return response

    def close(self,reply):
        if getattr(reply,"fish_qualification",False):
            with self.renew:
                self.open_count-=1
        super().close(reply)


def damage_after_crash():
    """The receiving program has stopped without unwinding the worker stack."""
    stats=json.loads((WORK/"crash-stats.json").read_text("utf8"))
    app=LibraryService(WORK/"download-profile")
    try:
        assert app.store.selected() and not target.exists()
        partial,=WORK.glob(".ft-*.part")
        with app.store.connection() as con:
            assert con.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            rows=[dict(row) for row in con.execute("SELECT start,length FROM block ORDER BY start")]
        assert len(rows)>=3 and rows[0]["start"]==0
        assert sum(r["length"] for r in rows)==stats.pop("saved")
        damaged=rows[1]
        with partial.open("r+b") as f:
            f.seek(damaged["start"])
            different=bytes((f.read(1)[0]^1,))
            f.seek(damaged["start"])
            f.write(different)
            f.flush()
            os.fsync(f.fileno())
        (WORK/"ranges.json").write_text(json.dumps(rows),"utf8")
        save("interruption",**stats,durable_bytes=sum(r["length"] for r in rows),
             abrupt_process_exit=True,manager_integrity=True,damaged_offset=damaged["start"],blocks=len(rows))
    finally:
        app.close()


def run(first):
    if first:
        WORK.mkdir()
    app=LibraryService(WORK/"download-profile")
    try:
        if first:
            folder=WORK/"download"
            folder.mkdir()
            key=app.connect("new",str(folder))["library"]
        else:
            key=app.store.selected()
        assert key and not target.exists()
        web=Artifact()
        web.initial=web.link
        events=[]
        def report(phase,**fields):
            if first and fields.get("received",0)>=(160 if FULL else 12)*MIB:
                # Only aggregate counters survive. No URLs, access tokens, or headers.
                with web.renew:
                    assert all(code==206 and n>0 for _,code,n in web.requests)
                    status=dict(https=True,requests=len(web.requests),seconds=round(time.monotonic()-started,3),
                                renewals=web.renewals,max_open_responses=web.peak,block_size=worker.block,
                                range_bytes=sum(n for _,_,n in web.requests),saved=fields["done"],
                                retries=sum(op=="retry" for op,data in events))
                with (WORK/"crash-stats.json").open("x",encoding="utf8") as receipt:
                    json.dump(status,receipt)
                    receipt.flush()
                    os.fsync(receipt.fileno())
                # Deliberately bypass all Python cleanup in this isolated child.
                os._exit(73)
        def event(name,fields):
            events.append((name,fields))
        started=time.monotonic()
        worker=transport.Transfer(app.store,key,WORK,web,lambda:None,report,event)
        try:
            result,actual=worker.fetch(target,[web.initial],sha256=check,max_size=3*1024**3)
        except Fault as fault:
            print("TRANSFER_STATUS",fault.code,"range responses",len(web.requests),flush=True)
            raise
        else:
            assert not first and actual==check and result==target
        duration=round(time.monotonic()-started,3)
        assert web.requests and all(code==206 and n>0 for _,code,n in web.requests)
        assert not web.open_count
        metrics=dict(https=True,requests=len(web.requests),seconds=duration,renewals=web.renewals,
                     max_open_responses=web.peak,block_size=worker.block,
                     range_bytes=sum(n for _,_,n in web.requests),
                     retries=sum(op=="retry" for op,fields in events))
        rows=json.loads((WORK/"ranges.json").read_text("utf8"))
        fetched={int(re.fullmatch(r"bytes=(\d+)-\d+",label)[1]) for label,_,_ in web.requests}
        assert 0 in fetched and rows[1]["start"] in fetched
        repeated=set(r["start"] for r in rows[2:])&fetched
        assert not repeated,"A known good range was fetched twice"
        reused=sum(r["length"] for i,r in enumerate(rows) if i!=1)
        assert [data["bytes"] for op,data in events if op=="resume"]==[reused]
        assert not list(WORK.glob(".ft-*.part")) and not list(WORK.glob(".ft-*.ranges"))
        assert expected<target.stat().st_size<=expected+2*MIB
        assert digest(target)==check
        with zipfile.ZipFile(target) as raw:
            assert raw.namelist()==[ARCHIVE.name] and raw.getinfo(ARCHIVE.name).file_size==expected
            with raw.open(ARCHIVE.name) as src,ARCHIVE.open("xb") as dest:
                shutil.copyfileobj(src,dest,4*MIB)
        assert digest(ARCHIVE)==os.environ["LIBRARY_HASH"]
        before=len(web.requests)
        assert worker.fetch(target,[web.initial],sha256=check)==(target,check)
        assert len(web.requests)==before
        interrupted=json.loads((PROOFS/"interruption.json").read_text("utf8"))
        seconds=round(interrupted["seconds"]+duration,3)
        size=target.stat().st_size
        save("transfer",**metrics,artifact_sha256=check,artifact_bytes=size,library_bytes=expected,
             combined_seconds=seconds,effective_MiB_s=round(size/MIB/seconds,2),
             verified_reuse_bytes=reused,damaged_block_refetched=True,first_block_reprobed=True,
             intact_extra_refetches=len(repeated),completed_reopen_http_requests=0)
    finally:
        app.close()


if __name__=="__main__":
    assert sys.argv[1] in ("interrupt","crash","resume")
    if sys.argv[1]=="interrupt":
        child=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).resolve()),"crash"],
                             env={**os.environ,"GH_TOKEN":secret},timeout=1500)
        assert child.returncode==73,child.returncode
        damage_after_crash()
    else:
        run(sys.argv[1]=="crash")
