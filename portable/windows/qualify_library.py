"""Two isolated Windows machines. Never use workspace data or a customer profile."""
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
from unittest.mock import patch
import zipfile


if (os.name!="nt" or not __debug__ or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted"
        or os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("FISH_ISOLATED_LIBRARY_QA")!="1"
        or os.getenv("GITHUB_EVENT_NAME") not in ("push","workflow_dispatch")
        or os.getenv("FISH_SCALE") not in ("pilot","full")):
    raise SystemExit("This is an isolated, opt-in hosted qualification only.")
TEMP=Path(os.environ["RUNNER_TEMP"]).resolve()
HERE=Path(__file__).resolve().parent
APP=Path(sys.executable).resolve().parents[3]
if APP.name!="app" or not APP.is_relative_to(Path(os.environ["LOCALAPPDATA"])/"Programs"/"FishToxicology"):
    raise SystemExit("Use the embedded reader of the installed candidate.")
sys.path[:0]=[str(APP),str(HERE)]
from check_components import Adapters,sha,gz
from library_v2 import LibraryService,LEAF,MARKER
import assets_v2 as assets
from catalogue_v2 import Snapshot
from demo_v2 import populate
from diagnostics import Fault
from legacy_v2 import GROUPS
from queries_v2 import Queries
import restore_v2
from store_v2 import VERSION,COMPONENTS,pack,uid,LEGACY_GROUPS
from transport import MIB

FULL=os.environ["FISH_SCALE"]=="full"
COUNT=14760 if FULL else 400+len(LEGACY_GROUPS)
EXTRA_ROWS=1000000 if FULL else 25000
WORK=TEMP/"cross-library"
ARCHIVE=WORK/"synthetic-transfer.zip"
PROOFS=TEMP/"qualification"
PROOFS.mkdir(exist_ok=True)
BUILD=json.loads((APP.parents[1]/"distribution.json").read_bytes())
assert BUILD["version"]==VERSION and not BUILD["private_materials"]
ORIGIN=os.getenv("PUBLISHED_SOURCE")
if ORIGIN:
    assert FULL and VERSION=="2.0.0-rc.10" and ORIGIN=="6b268e257efb0a36264d9996c41d57707799ccb0"
    assert os.environ["VERIFIED_EXE"]=="0367ad2a2bc22f0ee46fff280fd30a7f435e0163de26efb2261b7e6656977f65"
    assert os.environ["VERIFIED_MANIFEST"]=="6055f63551f6c13356e4ecc7deeef0fa95dbdc0f2f873c7f1ddceffe266732ea"
assert BUILD["commit"]==(ORIGIN or os.environ["GITHUB_SHA"])


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def save(label,**fields):
    installed=digest(APP.parents[1]/"distribution.json")
    assert installed==os.environ["VERIFIED_MANIFEST"]
    result=dict(synthetic=True,private_library_accepted=False,version=VERSION,commit=BUILD["commit"],
                exercise_commit=os.environ["GITHUB_SHA"],published=bool(ORIGIN),
                windows_build=sys.getwindowsversion().build,setup_sha256=os.environ["VERIFIED_EXE"],
                distribution_sha256=installed,installed_files=len(BUILD["files"]),
                tier=os.environ["FISH_SCALE"],run=os.environ["GITHUB_RUN_ID"],**fields)
    (PROOFS/(label+".json")).write_text(json.dumps(result,indent=2)+"\n","utf8")
    print(label.upper(),pack(result),flush=True)


def output(name,value):
    assert re.fullmatch("[0-9a-f]+",str(value))
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="ascii") as file:
        print(f"{name}={value}",file=file)


def seed_archive(q):
    # The manifest has exactly the historical shape, all contents are generated.
    cat=q.root/".fish-v2/catalog"
    (cat/"sources").mkdir(exist_ok=True,parents=True)
    data=q.root/"data"
    data.mkdir()
    records=[]
    db=data/"fish.sqlite3"
    with closing(sqlite3.connect(db)) as connection:
        populate(connection)
        # Exercise the production SQLite reader with a deep, ordered result
        # set. These are artificial references, not additional source files.
        connection.execute("""WITH RECURSIVE seq(i) AS
          (SELECT 1 UNION ALL SELECT i+1 FROM seq WHERE i<?)
          INSERT INTO observations(record_id,domain,taxon_id,chemical_id,
              property_name,source_id,support_type,value,unit,species,source_row)
          SELECT printf('ZZ-%08d',i),'properties',1,'D01','scale fixture','S20',
            'pending_verification',i%9000,'test unit','Specimen',i FROM seq""",(EXTRA_ROWS,))
        connection.commit()
    anchor=digest(db)
    for i in range(COUNT):
        k="base" if i<400 else LEGACY_GROUPS[(i-400)%len(LEGACY_GROUPS)]
        ext="tsv" if k=="kegg-local" and i==400+LEGACY_GROUPS.index(k) else "dat"
        f=db if i==0 else data/f"item-{i:05d}.{ext}"
        if i==1:
            # Exercise a single Zip64 member, not a sparse file or a length assertion.
            # A fixed pattern keeps generation CPU low. Both containers use STORE.
            block=hashlib.shake_256(b"FishToxicology synthetic size boundary").digest(4*MIB)
            with f.open("xb") as handle:
                for _ in range(513 if FULL else 8):
                    handle.write(block)
        elif i:
            f.write_bytes(f"fixture-{i}\t{k}\n".encode())
        records.append([None,"data/"+f.name,None,[k],f.stat().st_size,digest(f)])
    while len(records)<14760:
        # Pilot only. Out-of-scope entries cannot qualify as a full run.
        records.append([None,f"ignored/{len(records)}.dat",None,[],0,sha(b"")])
    listing=gz(pack(records))
    (cat/"reader-files.json.gz").write_bytes(listing)
    originals=q.root/"materials"
    originals.mkdir()
    documents=[]
    for i in range(66):
        name=f"paper-{i}"
        body=b"%PDF-1.7\n"+name.encode()
        (originals/name).write_bytes(body)
        documents.append(dict(kind="pdf",id=name,filename=name+".pdf",paths=[],
                              bytes=len(body),sha256=sha(body)))
    docs=pack(dict(objects=documents)).encode()
    (cat/"sources/material_catalog.json").write_bytes(docs)
    with patch.multiple(assets,BASE_LIST=sha(listing),BASE_SHA=anchor,BASE_SIZE=db.stat().st_size,DOC_LIST=sha(docs)):
        q.wait(q.app.enqueue(q.key,"adopt_legacy",dict(path=str(q.root),owner="",groups=list(GROUPS),max_copy=0),uid()))
        q.wait(q.app.enqueue(q.key,"documents",{},uid()))
    note=q.top/"sample.txt"
    note.write_text("A generated personal note for cross-machine qualification.","utf8")
    q.wait(q.app.enqueue(q.key,"personal_import",dict(paths=[str(note)]),uid()))
    url="https://zenodo.org/isolated/synthetic"
    q.web.data[url]=b"only a generated standalone example"
    q.wait(q.app.enqueue(q.key,"archive",dict(urls=[url],sha256=sha(q.web.data[url])),uid()))
    return anchor


def inventory(snap):
    # Relative paths change on restore. Counts alone cannot prove completeness.
    files={c:sorted(pin.data["files"].values()) for c,pin in sorted(snap.pins.items())}
    assert set(files)==set(COMPONENTS),sorted(set(COMPONENTS)-set(files))
    assert len(files["base"])==400 and len(files["documents"])==66
    assert sum(snap.pins[c].data["count"] for c in files if c=="base" or c.startswith("legacy-"))==COUNT
    tables=sorted((t["component"],t["name"],tuple(t["columns"])) for t in snap.discover().values())
    assert len(tables)>10
    summary=dict(groups=len(GROUPS),components=len(files),declared=COUNT,files=sum(map(len,files.values())),
                 tables=len(tables),name_rows=snap.pins["names"].data["count"])
    assert summary["name_rows"]>=(250000 if FULL else 256)
    return sha(pack([files,tables]).encode()),summary


def sender():
    WORK.mkdir()
    q=Adapters()
    q.timeout=2700
    started=time.monotonic()
    try:
        q.setUp()
        anchor=seed_archive(q)
        print("Generated all 14 groups",COUNT,flush=True)
        q.seed_names(250000 if FULL else 0)
        q.seed_ecotox()
        q.seed_bioassay()
        q.web.data.clear()
        q.seed_pubchem()
        q.seed_pathways()
        snap=Snapshot(q.app,q.key)
        token,stats=inventory(snap)
        print("Packing",stats,flush=True)
        task=dict(format="zip",scope="all",tables=[],query={},token=snap.token)
        with patch.object(restore_v2,"BASE_SHA",anchor):
            receipt=json.loads(q.wait(q.app.enqueue(q.key,"export_library",task,uid()))["receipt"])
        source=snap.root/".fish-v2/exports"/receipt["file"]
        assert digest(source)==receipt["sha256"]
        with zipfile.ZipFile(source) as z:
            assert len(z.infolist())==stats["files"]+1
            assert z.getinfo("library/data/item-00001.dat").file_size==(513 if FULL else 8)*4*MIB
        source.rename(ARCHIVE)
        ticket=receipt["handoff"]
        assert ticket["files"]==stats["files"] and ticket["archive_sha256"]==receipt["sha256"]
        assert len(ticket["components"])==len(COMPONENTS) and len(pack(ticket))<16384
        assert not any(s in pack(ticket) for s in (str(snap.root),"item-00001","cross-machine","Norfloxacin"))
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf8") as file:
            print("handoff="+pack(ticket),file=file)
        save("sender",**stats,bytes=ARCHIVE.stat().st_size,sha256=receipt["sha256"],handoff=ticket,
             inventory=token,seconds=round(time.monotonic()-started,2))
        for key,value in (("files",stats["files"]),("library_digest",receipt["sha256"]),
                          ("anchor",anchor),("inventory",token),("size",ARCHIVE.stat().st_size)):
            output(key,value)
    finally:
        q.doCleanups()


def peak_working_set():
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[("cb",wintypes.DWORD),("faults",wintypes.DWORD),
                  ("peak",ctypes.c_size_t),("remaining",ctypes.c_size_t*7)]
    value=Counters()
    value.cb=ctypes.sizeof(value)
    get=ctypes.windll.psapi.GetProcessMemoryInfo
    get.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    get.restype=wintypes.BOOL
    if not get(wintypes.HANDLE(-1),ctypes.byref(value),value.cb):
        raise ctypes.WinError()
    return int(value.peak)


def exercise_reader(q,snap):
    """Time fresh snapshot construction, page reads and the warm pinned cache."""
    t,=[t for t in snap.discover().values() if t["component"]=="base" and
        t["name"]=="observations" and not t.get("derived")]
    count=3400+EXTRA_ROWS
    rounds=25 if FULL else 8
    deep=count-51
    def timed(call):
        values=[]
        for i in range(rounds):
            start=time.perf_counter()
            call(i)
            values.append(round((time.perf_counter()-start)*1000,3))
        ordered=sorted(values)
        return dict(samples=len(values),first_ms=values[0],p50_ms=ordered[(rounds-1)//2],
                    p95_ms=ordered[(95*rounds+99)//100-1],max_ms=ordered[-1])
    def page(**args):
        return Snapshot(q.app,q.key,snap.token).query(dict(table=t["id"],limit=25,**args))
    def by_id(i):
        record=f"ZZ-{EXTRA_ROWS-i:08d}"
        rows=page(filters=[dict(field="record_id",op="eq",value=record)])["rows"]
        assert len(rows)==1 and rows[0]["record_id"]==record
    def deep_page(i):
        result=page(offset=deep+i,with_total=True)
        assert result["total"]==count and len(result["rows"])==25 and result["more"]
        assert result["rows"][0]["record_id"]==f"ZZ-{EXTRA_ROWS-50+i:08d}"
    def cached(i):
        result=q.reader.query(q.key,dict(kind="names",term="Norfloxacin"))
        assert result["cached"] and result["rows"][0]["cid"]==4539
    q.reader.reset()
    cold_start=time.perf_counter()
    answer=q.reader.query(q.key,dict(kind="names",term="Norfloxacin"))
    cold_ms=round((time.perf_counter()-cold_start)*1000,3)
    assert not answer["cached"]
    # Counts must be reusable across pages and independent of page/sort.
    with q.app.count_lock:
        q.app.page_counts.clear()
    indexed=timed(by_id)
    pages=timed(deep_page)
    assert len(q.app.page_counts)==1
    with patch("research_v2.bounded",side_effect=AssertionError("duplicate count scan")):
        assert page(offset=25,with_total=True,sort="record_id",desc=True)["total"]==count
    cache=timed(cached)
    # Compare the same immutable last page with and without a full size scan.
    # Count actual path resolutions. Timing alone cannot catch a warmed cache.
    import catalogue_v2
    original_member=catalogue_v2.member
    visits=0
    def counted(*args):
        nonlocal visits
        visits+=1
        return original_member(*args)
    total_files=sum(1 for _ in snap.files())
    last=total_files-25
    assert last>0
    with patch.object(catalogue_v2,"member",counted):
        started=time.perf_counter()
        exhaustive=Snapshot(q.app,q.key,snap.token).inventory(dict(limit=25,offset=last))
        scan_ms=round((time.perf_counter()-started)*1000,3)
        assert visits==total_files==exhaustive["total"] and exhaustive["bytes"]>0
        visits=0
        def file_page(i):
            result=Snapshot(q.app,q.key,snap.token).inventory(dict(page_only=True,limit=25,offset=last))
            assert result["items"]==exhaustive["items"] and result["total"]==total_files
            assert result["selection_key"]==exhaustive["selection_key"] and result["bytes"] is None
        inventory_page=timed(file_page)
        assert visits==rounds*25
        inventory_page.update(full_scan_ms=scan_ms,files=total_files,paths_per_page=visits//rounds,
                              offset=last,matched=True)
    # An unplugged disk and a different library presented at its old location
    # must never receive a previously cached answer. Only fixture files move.
    original=snap.root
    away=WORK/"unplugged"
    original.rename(away)
    try:
        for reason in ("missing","version_conflict"):
            if reason=="version_conflict":
                original.mkdir()
                shutil.copyfile(away/MARKER,original/MARKER)
                marker=original/".fish-v2"/"library.json"
                marker.parent.mkdir()
                marker.write_text(pack(dict(format=1,id=uid())),"utf8")
            for read in (lambda:cached(0),lambda:deep_page(0)):
                try:
                    read()
                except Fault as exc:
                    assert exc.code==reason,(reason,exc.code)
                else:
                    raise AssertionError("unexpected cache hit after removal")
    finally:
        if original.exists():
            original.rename(WORK/"other-device")
        away.rename(original)
    cached(0)
    deep_page(0)
    peak=peak_working_set()
    # Broad limits detect a stalled path or a full materialization. These
    # are CI tripwires, not a performance promise on a user's own computer.
    limits=dict(indexed=5000,deep_page=8000,warm=2000,inventory_page=3000,working_set=2*1024**3)
    passed=0<peak<limits["working_set"] and all(m["p95_ms"]<limits[k] for k,m in
        (("indexed",indexed),("deep_page",pages),("warm",cache),("inventory_page",inventory_page)))
    save("performance",rows=count,offset=deep,indexed=indexed,deep_page=pages,warm=cache,inventory_page=inventory_page,
         first_lookup_ms=cold_ms,receiver_process_peak_bytes=peak,limits=limits,passed=passed,
         count_reused=True,changed_device_blocked=True,removal_blocked=True,reconnected=True)
    assert passed


def receive(stage):
    from documents_v2 import read
    home=WORK/"new-profile"
    root=WORK/"接收库"
    anchor=os.environ["BASE_HASH"]
    expected=os.environ["LIBRARY_HASH"]
    q=Adapters()
    q.timeout=3000
    q.app=LibraryService(home)
    started=time.monotonic()
    try:
        def run(kind,**args):
            return json.loads(q.wait(q.app.enqueue(q.key,kind,args,uid()))["receipt"])
        if stage=="restore":
            assert q.app.store.selected() is None and digest(ARCHIVE)==expected
            root.mkdir()
            q.key=q.app.connect("new",str(root))["library"]
            # Substitute only the generated database anchor in this isolated process.
            # The application on disk and every per-member validation stay unchanged.
            with patch.object(restore_v2,"BASE_SHA",anchor):
                raw=os.environ["HANDOFF"]
                ticket=json.loads(raw)
                altered=pack(dict(ticket,files=ticket["files"]-1))
                try:
                    restore_v2.plan(q.app,q.key,dict(path=str(ARCHIVE),handoff=altered))
                except Fault as exc:
                    assert exc.code=="handoff"
                else:
                    raise AssertionError("Modified handoff was accepted")
                plan=restore_v2.plan(q.app,q.key,dict(path=str(ARCHIVE),handoff=raw))
                assert plan["sha256"]==expected and plan["review"]["via"]=="handoff" and not plan["partial"]
                assert plan["files"]==int(os.environ["FILE_COUNT"]) and not plan["retained"]
                args=dict(path=str(ARCHIVE),token=plan["token"],sha256="0"*64)
                job=q.wait(q.app.enqueue(q.key,"restore_library",args,uid()),"failed")
                assert json.loads(job["error"])["code"]=="hash_mismatch"
                assert not Snapshot(q.app,q.key).ids
                args.update(sha256=expected,review=plan["review"])
                run("restore_library",**args)
            snap=Snapshot(q.app,q.key)
            token,counts=inventory(snap)
            assert token==os.environ["INVENTORY"]
            assert Queries(q.app).acceptance(q.key)["passed"]
            staged=run("verify_library")["verification"]
            assert staged["archive_sha256"]==expected and staged["archive_matches"]
            assert not staged["restarted"] and not staged["verified_recovery"]
            # No access to the producer's profile. Move the received media out of
            # the way before a different process opens the restored profile.
            ARCHIVE.rename(TEMP/"detached-receiver-media.zip")
            save("restored",**counts,inventory=token,wrong_digest_rejected=True,wrong_handoff_rejected=True,
                 seconds=round(time.monotonic()-started,2))
            return
        assert stage=="restart" and not ARCHIVE.exists()
        q.key=q.app.store.selected()
        q.reader=Queries(q.app)
        snap=Snapshot(q.app,q.key)
        token,counts=inventory(snap)
        assert token==os.environ["INVENTORY"]
        verified=0
        for i,(component,rel,actual) in enumerate(snap.files(),1):
            path=assets.member(snap.root,rel)
            assert path.is_relative_to(snap.root/".fish-v2/restored"/expected[:24])
            if i%2500==0:
                print("Verified",i,"files",flush=True)
            assert digest(path)==actual
            verified+=path.stat().st_size
        assert i==int(os.environ["FILE_COUNT"])
        proof=run("verify_library")["verification"]
        assert proof["verified_recovery"] and proof["restarted"] and proof["archive_matches"],proof
        assert proof["files"]==i and proof["bytes"]==verified and proof["archive_sha256"]==expected
        handoff=json.loads(os.environ["HANDOFF"])
        assert proof["handoff_checked"] and proof["inventory_compared"]
        assert all(proof[k]==handoff[k] for k in ("inventory_sha256","components","files","bytes"))
        if not ORIGIN:
            assert proof["backup_origin"]=={k:handoff[k] for k in ("version","versions_sha256","archive_bytes")}
        assert all(c["ok"] for c in proof["checks"])
        assert proof["schema"]==2 and proof["file_integrity"] and proof["readback_ok"]
        assert proof["coverage_complete"] and proof["has_baseline"] and not proof["inactive"]
        assert {c["kind"] for c in proof["checks"]}=={
            "species","names","sdf","pdf","personal","pubchem","cid","ecotox","reactome","goa"}
        for private in ("cross-machine","paper-3","Norfloxacin","Oryzias",str(snap.root)):
            assert private not in json.dumps(proof)
        save("verification",report=proof)
        snap.ensure()
        checks=q.reader.acceptance(q.key)
        assert checks["passed"] and not checks["example"]
        assert q.query("species","Oryzias melastigma")[0]["scientific_name"]=="Oryzias melastigma"
        assert q.query("names","Norfloxacin")[0]["cid"]==4539
        assert q.query("cid","4539")[0]["AID"]=="8"
        assert q.query("aid","8")[0]["CID"]=="4539"
        assert q.query("pubchem","4539")[0]["formula"]=="C2H4"
        assert q.reader.sdf(q.key,dict(term="4539",generation=snap.ids["pubchem"])).startswith(b"4539\n")
        assert q.query("reactome","One")[0]["pathway_id"]=="R-DRE-1"
        assert q.query("goa","ABC")[0]["go_id"]=="GO:0000001"
        assert q.query("ecotox","Fixture")[0]["species"]=="Species Test"
        assert q.reader.document(q.key,"paper-3")==b"%PDF-1.7\npaper-3"
        note=snap.pins["personal"].data["items"][0]
        item=dict(generation=snap.ids["personal"],id=note["id"])
        assert "cross-machine" in read(q.app,q.key,item)["rows"][0]["text"]
        assert b"cross-machine" in read(q.app,q.key,item,original=True)[0]
        with closing(sqlite3.connect(snap.pins["base"].get("database").as_uri()+"?mode=ro&immutable=1",uri=True)) as database:
            record=database.execute("""SELECT t.scientific_name,c.chemical_id,o.source_id,o.source_row FROM observations o
              JOIN chemicals c ON c.chemical_id=o.chemical_id JOIN taxa t ON t.taxon_id=o.taxon_id
              JOIN sources s ON o.source_id=s.source_id WHERE record_id='EX-001'""").fetchone()
            assert record==("Oryzias melastigma","D01","S01",0),record
        with patch.object(restore_v2,"BASE_SHA",anchor):
            repacked=run("export_library",format="zip",scope="all",tables=[],query={},token=snap.token)
            path=snap.root/".fish-v2/exports"/repacked["file"]
            assert digest(path)==repacked["sha256"]
            with zipfile.ZipFile(path) as check:
                checkdoc=restore_v2.header(check)
            assert len(checkdoc["files"])==i
        snap.ensure()
        exercise_reader(q,snap)
        snap.ensure()
        save("restart",**counts,inventory=token,verified_bytes=verified,verified_files=i,
             reading=[c["kind"] for c in checks["checks"]]+["sdf","aid",
                       "personal","documents","observation_join"],media_detached=True,
             exports=["xlsx","sql","csv","zip"],repacked=repacked["sha256"],
             seconds=round(time.monotonic()-started,2))
    finally:
        q.app.close()


if __name__=="__main__":
    if sys.argv[1]=="sender":
        sender()
    else:
        receive(sys.argv[1])
