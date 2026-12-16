"""Long-lived installed reader on a clean hosted Windows VM. Generated data only."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time
import zipfile

if (os.name!="nt" or not __debug__ or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted"
        or os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("FISH_ISOLATED_LIBRARY_QA")!="1"):
    raise SystemExit("Disposable GitHub-hosted Windows runners only.")
# The common guard checks the installed runtime, build commit, QA tier and event.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from qualify_library import FULL,TEMP,digest,save,LibraryService,Queries,Snapshot,Fault,MIB,uid
from queries_v2 import readback
from recovery_v2 import validate

DURATION=3600 if FULL else 45
WORK=TEMP/"reader-endurance"


class Counters(ctypes.Structure):
    _fields_=[("cb",wintypes.DWORD),("faults",wintypes.DWORD),("peak",ctypes.c_size_t),
              ("working",ctypes.c_size_t),("other",ctypes.c_size_t*6),("private",ctypes.c_size_t)]


def resources():
    mem=Counters()
    mem.cb=ctypes.sizeof(mem)
    handles=wintypes.DWORD()
    process=wintypes.HANDLE(-1)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(process,ctypes.byref(mem),mem.cb):
        raise ctypes.WinError()
    if not ctypes.windll.kernel32.GetProcessHandleCount(process,ctypes.byref(handles)):
        raise ctypes.WinError()
    return dict(private=mem.private,working=mem.working,peak=mem.peak,handles=handles.value)


def wait(app,job):
    until=time.monotonic()+60
    while time.monotonic()<until:
        assert not app.failure and app.worker.is_alive()
        row=app.store.get("job",job)
        if row["status"]=="complete":
            with app.control:
                assert not app.post_commit and not app.waiting_for_store
                return json.loads(row["receipt"])
        assert row["status"] in ("running","queued"),(row["status"],row["stage"])
        time.sleep(.04)
    raise AssertionError("Worker did not finish within one minute")


def distribution(timings):
    ms=sorted(timings)
    size=len(ms)
    return dict(samples=size,p50_ms=round(ms[(size-1)//2],3),p95_ms=round(ms[(size*95+99)//100-1],3),
                max_ms=round(ms[-1],3))


def run(app,pool):
    example=app.connect("example")
    sample=example["library"]
    wait(app,example["job"])
    reader=Queries(app)
    snap=Snapshot(app,sample)
    generation=snap.ids["base"]
    location=WORK/"new"
    location.mkdir()
    live=app.connect("new",str(location))["library"]
    doc=WORK/"synthetic.txt"
    doc.write_bytes(b"Endurance check. This is an invented document.\n"*500)
    original=digest(doc)
    wait(app,app.enqueue(live,"personal_import",dict(paths=[str(doc)]),uid()))
    personal=Snapshot(app,live)
    app.store.select(sample)
    activity=dict(rounds=0,queries=0,cached=0,polls=0,exports=0,cancel_retry=0,library_switches=0,
                  rejected_stale_reads=0,archives=0,management_backups=0)
    timings=[]
    state_times=[]

    def poll():
        start=time.monotonic()
        state=app.state()
        elapsed=(time.monotonic()-start)*1000
        assert state["online"] and state["library"]==sample and not state["health"]
        assert any(g["id"]==generation and g["active"] for g in state["versions"])
        return elapsed

    def query(offset):
        start=time.monotonic()
        args=dict(kind="species",term="Specimen",offset=offset,limit=5,generation=generation)
        page=reader.query(sample,args)
        elapsed=(time.monotonic()-start)*1000
        assert page["generation"]==generation and page["example"]
        assert [r["scientific_name"] for r in page["rows"]]==[f"Specimen {i:03d}" for i in range(offset+3,offset+8)]
        return page["cached"],elapsed

    def page_export(fmt):
        data=reader.export(sample,dict(kind="species",term="Oryzias",generation=generation),fmt)
        rows=readback(data,fmt)
        assert [r["scientific_name"] for r in rows]==["Oryzias latipes","Oryzias melastigma"]

    def cycle():
        # Cancel a queued task deterministically before claim, then resume it
        # while reading the database. No race-dependent expectations.
        with app.control:
            job=app.enqueue(sample,"audit",{},uid())
            app.cancel(job)
            assert app.store.get("job",job)["status"]=="cancelled"
            retry=app.retry(sample,job,uid())
        poll()
        query(0)
        checked=wait(app,retry)
        assert not checked["issues"] and not checked["empty"]
        assert app.store.get("job",retry)["attempts"]==1
        app.store.select(live)
        try:
            query(0)
        except Fault as exc:
            assert exc.code=="version_conflict"
        else:
            raise AssertionError("Returned a cached page from the wrong library")
        args=dict(token=personal.token,scope="all",format="zip",query={},tables=[])
        receipt=wait(app,app.enqueue(live,"export_library",args,uid()))
        path=personal.root/".fish-v2"/"exports"/receipt["file"]
        assert digest(path)==receipt["sha256"] and digest(doc)==original
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            manifest=json.loads(archive.read("library-manifest.json"))
            assert any(f["sha256"]==original for f in manifest["files"])
        app.store.select(sample)
        assert reader.query(sample,dict(kind="names",term="Norfloxacin"))["rows"][0]["cid"]==4539
        # A separately reopened copy must pass the same tests as offline recovery.
        validate(app.store.backup())
        snap.ensure()

    for fmt in ("csv","sql","xlsx"):
        page_export(fmt)
    for i in range(40):
        list(pool.map(query,(i,i+50)))
    cycle()
    start=time.monotonic()
    samples=[resources()]
    next_sample=start+(30 if FULL else 5)
    next_cycle=start
    next_export=start
    while time.monotonic()-start<DURATION:
        tick=time.monotonic()
        i=activity["rounds"]
        state=pool.submit(poll)
        offsets=((i*7)%160,2)
        for cached,elapsed in pool.map(query,offsets):
            timings.append(elapsed)
            activity["queries"]+=1
            activity["cached"]+=int(cached)
        state_times.append(state.result(timeout=30))
        activity["polls"]+=1
        activity["rounds"]+=1
        assert len(reader.cache)<=32 and app.worker.is_alive() and not app.failure
        if tick>=next_export:
            page_export(("csv","sql","xlsx")[activity["exports"]%3])
            activity["exports"]+=1
            next_export=tick+(12 if FULL else 4)
        if tick>=next_cycle:
            cycle()
            for label in ("cancel_retry","rejected_stale_reads","archives","management_backups"):
                activity[label]+=1
            activity["library_switches"]+=2
            next_cycle=tick+(55 if FULL else 15)
        if tick>=next_sample:
            samples.append(resources())
            if not FULL or len(samples)%10==0:
                print("WINDOW",round(tick-start),activity,"PROCESS",samples[-1],flush=True)
            next_sample=tick+(30 if FULL else 5)
        time.sleep(max(0,.75-(time.monotonic()-tick)))
    elapsed=time.monotonic()-start
    samples.append(resources())
    assert activity["rounds"]>=(1800 if FULL else 12)
    assert activity["cached"]>activity["rounds"]*0.9
    assert activity["cancel_retry"]>=(55 if FULL else 2)
    assert activity["exports"]>=(200 if FULL else 3)
    assert all(s["private"]>0 and s["handles"]>0 for s in samples)
    high={key:max(r[key] for r in samples) for key in samples[0]}
    growth={key:samples[-1][key]-samples[0][key] for key in ("private","handles")}
    # These budgets are specific to the warm installed service on this small
    # fixture. The separate two-host test measures the million-row library.
    assert high["peak"]<1024*MIB and high["private"]<1024*MIB,high
    assert growth["private"]<128*MIB and growth["handles"]<64,growth
    assert high["handles"]-samples[0]["handles"]<128,high
    latency=distribution(timings)
    status=distribution(state_times)
    assert latency["p95_ms"]<1500 and status["p95_ms"]<2000,(latency,status)
    assert activity["library_switches"]==activity["rejected_stale_reads"]*2
    return sample,generation,dict(seconds=round(elapsed,2),activity=activity,query=latency,status=status,
                                  process=dict(samples=len(samples),baseline=samples[0],last=samples[-1],
                                               high=high,growth=growth),formats=["csv","sql","xlsx","zip"])


def main():
    WORK.mkdir()
    home=WORK/"profile"
    app=LibraryService(home)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            sample,generation,metrics=run(app,pool)
    finally:
        app.close()
    assert not app.worker.is_alive()
    again=LibraryService(home)
    try:
        assert again.store.selected()==sample and not again.state()["jobs"]["active"]
        page=Queries(again).query(sample,dict(kind="species",term="Oryzias",generation=generation))
        assert page["generation"]==generation and len(page["rows"])==2
        validate(again.store.backup())
    finally:
        again.close()
    assert not again.worker.is_alive()
    save("endurance",passed=True,reopened=True,setup_sha256=os.environ["VERIFIED_EXE"],**metrics)


if __name__=="__main__":
    main()
