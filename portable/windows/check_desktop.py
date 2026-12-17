"""Exercise the compiled installed product on a fresh hosted Windows VM only."""
import contextlib
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
import urllib.error
import uuid
import winreg
import zipfile

if (os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true"
        or os.environ.get("FISH_ISOLATED_LIBRARY_QA")!="1" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"):
    raise SystemExit("Requires the disposable GitHub-hosted Windows job")

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from dialog_qa import wizard
from previous_candidate import HISTORY, PRIOR_COMMIT, FILE_SHA as PRIOR_HASH
from release_version import windows_file_version
from desktop_inventory import FILENAME, build_inventory
TEMP=Path(os.environ["RUNNER_TEMP"])
WORK=TEMP/"desktop"
SETUP=next((WORK/"dist").glob("*.exe"))
MANIFEST=json.loads((WORK/"product/distribution.json").read_bytes())
VERSION=MANIFEST["version"]
PROFILE=Path(os.environ["LOCALAPPDATA"])
INSTALLED=PROFILE/"Programs/FishToxicology"/VERSION
STATE=PROFILE/"FishToxicology/Desktop2"
SESSION=STATE/"runtime/session.json"
APP=INSTALLED/"FishToxicology.exe"
REMOVE=INSTALLED/"Uninstall.exe"
MAINT=INSTALLED/"maintenance/unins000.exe"
REG="Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\FishToxicology.Desktop."+VERSION+"_is1"
LIBRARY=TEMP/"资料库接收区"
VENUE=TEMP/"desktop-screens"
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def hashof(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read_key():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,REG,0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:
        return Path(winreg.QueryValueEx(key,"UninstallString")[0].strip('"'))


def inspect_files():
    if os.environ.get("WINDOWS_SIGNED")=="true":
        subprocess.run(["pwsh","-NoProfile","-File",str(HERE/"sign_windows.ps1"),"-Mode","Installed"],check=True)
    assert hashof(INSTALLED/"distribution.json")==hashof(WORK/"product/distribution.json")
    assert not MANIFEST["private_materials"]
    assert MANIFEST["windows_file_version"]==windows_file_version(VERSION)
    subprocess.run(["pwsh","-NoProfile","-NonInteractive","-File",HERE/"check_file_versions.ps1",
                    "-Root",INSTALLED,"-Setup",SETUP],check=True,timeout=30)
    for item in MANIFEST["files"]:
        p=INSTALLED/item["path"]
        assert p.is_relative_to(INSTALLED) and hashof(p)==item["sha256"],p.name
        assert "recipient-materials" not in item["path"]
    # The installed help must point to the actual removal entry for this
    # version, even when a previous build remains installed side by side.
    help_text=(INSTALLED/"使用说明.txt").read_text("utf-8-sig")
    relative=rf"%LOCALAPPDATA%\Programs\FishToxicology\{VERSION}"
    assert help_text.startswith(f"FishToxicology {VERSION}　")
    assert ("候选版" in help_text.splitlines()[0])==("-rc." in VERSION)
    assert [line.split()[-1] for line in help_text.splitlines() if r"%LOCALAPPDATA%\Programs" in line]==[
        relative,relative+r"\Uninstall.exe"]
    assert Path(os.path.expandvars(relative))==INSTALLED and REMOVE.is_file()
    assert not (INSTALLED/"runtime").exists()
    app=INSTALLED/"software/app"
    inventory=(app/"licenses"/FILENAME).read_bytes()
    assert inventory==build_inventory(app,VERSION,os.environ["GITHUB_SHA"])
    return inventory


def install():
    log=TEMP/("setup-"+str(time.time_ns())+".log")
    try:
        subprocess.run([SETUP,"/VERYSILENT","/SUPPRESSMSGBOXES","/SP-","/NORESTART","/LOG="+str(log)],
                       timeout=120,check=True)
        assert read_key()==MAINT and MAINT.is_file()
        inventory=inspect_files()
        subprocess.run([REMOVE,"--check-registration"],timeout=15,check=True)
    except BaseException:
        if log.is_file():
            print(log.read_text("utf8",errors="replace")[-1550:])
        raise
    print("PASS: current-user installation, verified files, uninstall registration and inventory",len(MANIFEST["files"]))
    return inventory


def request(host,path,headers=None,data=None):
    r=urllib.request.Request(host+path,headers=headers or {},data=data)
    with OPENER.open(r,timeout=60) as response:
        return response.read()


def denied(host,path,headers=None):
    try:
        request(host,path,headers,b"{}")
    except urllib.error.HTTPError as err:
        assert err.code==403
        return
    raise AssertionError("Unexpected cross-site or unauthenticated access")


@contextlib.contextmanager
def launch(exe=APP,*,tray=False):
    proc=subprocess.Popen([exe,"--no-browser" if tray else "--headless","--port","18144"],stdin=subprocess.DEVNULL)
    try:
        until=time.monotonic()+65
        while time.monotonic()<until:
            if proc.poll() is not None:
                raise AssertionError("Launcher exited "+str(proc.returncode))
            try:
                state=json.loads(SESSION.read_text("utf-8-sig"))
                if state.get("ready") and state["launcher_pid"]==proc.pid:
                    break
            except (OSError,ValueError):
                pass
            time.sleep(.15)
        else:
            raise AssertionError("Launcher readiness deadline")
        host="http://127.0.0.1:"+str(state["port"])
        html=request(host,"/").decode()
        session=re.search(r'name="fish-session" content="([a-f0-9]{64})"',html)[1]
        header={"Content-Type":"application/json","X-Fish-Session":session}
        denied(host,"/api/state")
        denied(host,"/api/configure",dict(header,Origin="https://example.invalid"))
        denied(host,"/api/configure",dict(header,Host="localhost"))
        denied(host,"/api/portable-launch/shutdown",header)
        def api(endpoint,**fields):
            return json.loads(request(host,"/api/"+endpoint,header,json.dumps(fields).encode()))
        yield host,api
    finally:
        if proc.poll() is None:
            try:
                subprocess.run([exe,"--headless","--quit"],check=True,timeout=28)
                assert proc.wait(timeout=5)==0
                final=json.loads(SESSION.read_text("utf-8-sig"))
                assert final["status"]=="stopped" and not final["token"]
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def uninstall(interactive=False):
    if interactive:
        wizard("desktop-confirm",REMOVE)
    else:
        subprocess.run([MAINT,"/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART"],check=True,timeout=120)
    until=time.monotonic()+12
    while time.monotonic()<until and (APP.exists() or MAINT.exists() or REMOVE.exists()):
        time.sleep(.2)
    assert not any((APP.exists(),MAINT.exists(),REMOVE.exists(),(INSTALLED/"Restore.exe").exists()))
    try:
        read_key()
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("Stale uninstall registration")


PRIOR=INSTALLED.parent/HISTORY
OLDER=PRIOR/"FishToxicology.exe"
PREVIOUS=TEMP/"previous"
PRIOR_SETUP=PREVIOUS/"dist"/("FishToxicology-Setup-"+HISTORY+"-x64.exe")


def install_prior():
    assert not PRIOR.exists() and HISTORY!=VERSION
    if os.environ.get("PRIOR_RELEASE_REQUIRED")=="1":
        assert hashof(PRIOR_SETUP)==PRIOR_HASH,"Full qualification needs the actual published rc.10 installer"
    rebuild=PREVIOUS/"product/distribution.json"
    if not rebuild.exists():
        assert hashof(PRIOR_SETUP)==PRIOR_HASH
    subprocess.run([PRIOR_SETUP,"/VERYSILENT","/SUPPRESSMSGBOXES","/SP-","/NORESTART"],timeout=120,check=True)
    subprocess.run([PRIOR/"Uninstall.exe","--check-registration"],timeout=20,check=True)
    manifest=json.loads((PRIOR/"distribution.json").read_bytes())
    assert manifest["version"]==HISTORY and manifest["commit"]==PRIOR_COMMIT
    assert not manifest["private_materials"]
    for item in manifest["files"]:
        assert hashof(PRIOR/item["path"])==item["sha256"]
    with launch(OLDER) as (_,api):
        assert api("state")["version"]==HISTORY
        api("configure",connections=3)
    print("PRIOR_INSTALL",HISTORY,"rebuild" if rebuild.exists() else "original",hashof(PRIOR_SETUP))


def query_prior(api,key,version):
    state=api("state")
    assert state["library"]==key and state["version"]==version and state["connections"]==3
    assert state["jobs"]["total"]>=1 and all(j["status"]=="complete" for j in state["jobs"]["items"])
    names=next(c for c in state["versions"] if c["component"]=="names" and c["active"])
    result=api("query",library=key,args=dict(kind="names",generation=names["id"],limit=25,
                                          term="Historical Name",offset=0))
    assert len(result["rows"])==1 and int(result["rows"][0]["cid"])==37143
    return names["id"]


def installed_job(api,key,kind,**args):
    job=api("task",library=key,kind=kind,args=args,request_id=uuid.uuid4().hex)["job"]
    end=time.monotonic()+60
    while time.monotonic()<end:
        row=next(j for j in api("state")["jobs"]["items"] if j["id"]==job)
        if row["status"]=="complete":
            return row["receipt"]
        assert row["status"] in ("queued","running"),(kind,row.get("error"))
        time.sleep(.12)
    raise AssertionError("Installed job timeout: "+kind)


def installed_backup(api,key,version):
    state=api("state")
    assert state["version"]==version
    location=next(lib["location"] for lib in state["libraries"] if lib["id"]==key)
    token=api("inventory",library=key,args=dict(limit=1))["token"]
    saved=installed_job(api,key,"export_library",format="zip",scope="all",token=token,tables=[],query={})
    archive=Path(location)/".fish-v2"/"exports"/saved["file"]
    assert hashof(archive)==saved["sha256"]
    with zipfile.ZipFile(archive) as z:
        info=json.loads(z.read("library-manifest.json"))
        assert info["software"]==version and set(info["receipts"])=={"personal","names"}
        assert len(info["files"])>25 and z.testzip() is None
    return archive,saved,len(info["files"])


def restore_as_new(api,directory,source,saved,version,*,handoff=True):
    # Both installers support handoffs. Also exercise the original digest
    # path with a separate destination and the same unmodified ZIP.
    folder=TEMP/directory
    folder.mkdir()
    dest=api("connect",kind="new",path=str(folder))["library"]
    args=dict(path=str(source),sha256=saved["sha256"])
    preview=dict(args)
    if handoff:
        ticket=saved["handoff"]
        assert ticket["archive_sha256"]==saved["sha256"] and ticket["archive_bytes"]==source.stat().st_size
        invalid=dict(ticket,files=ticket["files"]+1)
        try:
            api("restore-plan",library=dest,args=dict(args,handoff=json.dumps(invalid)))
        except urllib.error.HTTPError as exc:
            with exc:
                assert json.loads(exc.read())["error"]["code"]=="handoff"
        else:
            raise AssertionError("Altered handoff accepted")
        preview["handoff"]=json.dumps(ticket)
    plan=api("restore-plan",library=dest,args=preview)
    assert plan["review"]["via"]==("handoff" if handoff else "digest")
    assert plan["sha256"]==saved["sha256"]
    args["review"]=plan["review"]
    installed_job(api,dest,"restore_library",token=plan["token"],**args)
    query_prior(api,dest,version)
    return dest


def verify_rollback(key):
    # After removing the new candidate the original launcher must still read current management data.
    root=TEMP/"历史版本资料"
    root.mkdir()
    source=root/"合成别名.gz"
    source.write_bytes(gzip.compress(b"37143\tHistorical Name\n"))
    with launch(OLDER) as (_,api):
        state=api("state")
        assert state["version"]==HISTORY and state["library"]==key
        assert api("acceptance",library=key)["passed"]
        api("configure",connections=3)
        history=api("connect",kind="new",path=str(root))["library"]
        api("task",library=history,kind="names_local",args=dict(path=str(source)),request_id=uuid.uuid4().hex)
        end=time.monotonic()+40
        while api("state")["jobs"]["active"]:
            assert time.monotonic()<end
            time.sleep(.12)
        generation=query_prior(api,history,HISTORY)
        notes=[root/f"合成笔记 {i}.txt" for i in range(30)]
        for i,note in enumerate(notes):
            note.write_text(f"Synthetic cross-version document {i}","utf8")
        installed_job(api,history,"personal_import",paths=[str(n) for n in notes])
        prior_zip,prior_saved,file_count=installed_backup(api,history,HISTORY)
        assert prior_saved["handoff"]["files"]==file_count
    before={p:hashof(p) for p in root.rglob("*") if p.is_file() and not p.name.endswith(".lock")}
    config={p:hashof(p) for p in (STATE/"manager").glob("*.sqlite")}
    wizard("setup",SETUP,"/LANG=en","/SP-","/NORESTART")
    assert read_key()==MAINT
    inspect_files()
    assert all(hashof(p)==sha for p,sha in config.items())
    assert all(hashof(p)==sha for p,sha in before.items())
    with launch() as (_,api):
        assert query_prior(api,history,VERSION)==generation
        digest_only=restore_as_new(api,"只用摘要",prior_zip,prior_saved,VERSION,handoff=False)
        manual=installed_job(api,digest_only,"verify_library")["verification"]
        assert manual["archive_matches"] and manual["inventory_compared"] and not manual["handoff_checked"]
        assert manual["inventory_sha256"]==prior_saved["handoff"]["inventory_sha256"]
        restored=restore_as_new(api,"接收旧备份",prior_zip,prior_saved,VERSION)
        first=installed_job(api,restored,"verify_library")["verification"]
        assert first["archive_matches"] and not first["restarted"] and not first["verified_recovery"]
    # Reopen the real installed process without its source disk.
    detached=root.with_name("历史资料已移开")
    root.rename(detached)
    try:
        with launch() as (_,api):
            query_prior(api,restored,VERSION)
            proof=installed_job(api,restored,"verify_library")["verification"]
            assert proof["verified_recovery"] and proof["restarted"] and proof["files"]==file_count
            assert proof["inventory_compared"] and proof["handoff_checked"]
            origin={k:prior_saved["handoff"][k] for k in ("version","versions_sha256","archive_bytes")}
            assert proof["backup_origin"]==origin
            assert proof["inventory_sha256"]==manual["inventory_sha256"]
            api("select",library=digest_only)
            legacy_proof=installed_job(api,digest_only,"verify_library")["verification"]
            assert legacy_proof["verified_recovery"] and not legacy_proof["handoff_checked"]
            assert legacy_proof["backup_origin"]==origin
            assert legacy_proof["inventory_sha256"]==proof["inventory_sha256"]
            api("select",library=restored)
            assert {c["kind"] for c in proof["checks"]}=={"names","personal"}
            current_zip,current_saved,again=installed_backup(api,restored,VERSION)
            assert again==file_count and current_saved["handoff"]["inventory_sha256"]==proof["inventory_sha256"]
            try:
                api("select",library=history)
            except urllib.error.HTTPError as exc:
                with exc:
                    assert exc.code==404 and json.loads(exc.read())["error"]["code"]=="missing"
            else:
                raise AssertionError("Detached source was selected")
            assert api("state")["library"]==restored
    finally:
        detached.rename(root)
    with launch() as (host,api):
        assert api("state")["library"]==restored
        pair=TEMP/"handoff-ui.json"
        pair.write_text(json.dumps(dict(ticket=prior_saved["handoff"],confirmed=proof,manual=legacy_proof,
                                        initial=first),ensure_ascii=False),"utf8")
        try:
            subprocess.run(["node",str(HERE/"desktop.cjs"),host,str(LIBRARY),str(VENUE),"inventory",str(pair)],
                           timeout=120,check=True)
        finally:
            pair.unlink(missing_ok=True)
        api("select",library=history)
        assert query_prior(api,history,VERSION)==generation
    wizard("desktop-cancel",REMOVE)
    assert read_key()==MAINT
    inspect_files()
    assert all(hashof(p)==sha for p,sha in before.items())
    uninstall(interactive=True)
    assert all(hashof(p)==sha for p,sha in before.items())
    with launch(OLDER) as (_,api):
        assert query_prior(api,history,HISTORY)==generation
        previous=restore_as_new(api,"旧版回读新备份",current_zip,current_saved,HISTORY)
        api("select",library=history)
    with launch(OLDER) as (_,api):
        api("select",library=previous)
        proof_back=installed_job(api,previous,"verify_library")["verification"]
        assert proof_back["verified_recovery"] and proof_back["files"]==file_count and proof_back["readback_ok"]
        assert proof_back["handoff_checked"] and proof_back["inventory_compared"]
        assert proof_back["inventory_sha256"]==proof["inventory_sha256"]
        api("select",library=history)
    subprocess.run([PRIOR/"maintenance/unins000.exe","/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART"],
                   timeout=100,check=True)
    assert not OLDER.exists() and all(hashof(p)==sha for p,sha in before.items())
    print("PASS: rc.10 to current and back, historic generation and query, interactive setup, cancel and uninstall")
    print("PASS: installed cross-version ZIP restore in both directions, including cold read after detaching source")
    return dict(files=file_count,prior_to_current=True,prior_media_detached=True,current_to_prior=True,
                detached_selection_refused=True,source_reconnected=True,paged_inventory=True,
                returned_receipt=True,backup_origin_checked=True,receipt_mismatch_blocked=True,receipt_manual_distinguished=True,
                prior_sha256=prior_saved["sha256"],current_sha256=current_saved["sha256"],
                inventory_sha256=proof["inventory_sha256"],cold_readback=True,
                handoff_both_ways=True,digest_only_readback=True,modified_handoffs_rejected=True)


def main():
    assert not INSTALLED.exists() and not STATE.exists()
    LIBRARY.mkdir()
    VENUE.mkdir()
    untouched=LIBRARY/"自有文件.txt"
    untouched.write_bytes(b"preserved")
    install_prior()
    inventory=install()
    assert OLDER.is_file()
    embedded=INSTALLED/"software/app/software/runtime/python/python.exe"
    subprocess.run([embedded,"-I","-B","-X","utf8",HERE/"check_components.py"],timeout=300,check=True)
    components=json.loads((TEMP/"component-results.json").read_bytes())
    assert components["tests"]>=11 and components["names"]["rows"]==250000
    print("PASS: installed component parsers, indexes, queries, origin readback, repeat adoption")
    retained=INSTALLED/"custom-note.txt"
    retained.write_text("custom")
    with launch() as (host,api):
        state=api("state")
        assert state["libraries"]==[] and state["jobs"]["total"]==0
        assert state["connections"]==3 and state["version"]==VERSION
        duplicate=subprocess.run([OLDER,"--headless"],timeout=12)
        assert duplicate.returncode==2 and api("state")["version"]==VERSION
        subprocess.run(["node",str(HERE/"desktop.cjs"),host,str(LIBRARY),str(VENUE)],
                       check=True,timeout=370)
        state=api("state")
        assert state["jobs"]["active"]==0 and len(state["libraries"])==3
        personal=[Path(item["location"]) for item in state["libraries"] if item["mode"]!="example"]
        assert len(personal)==2 and len({p.stat().st_dev for p in personal})==2
        migrated=next(p for p in personal if not p.is_relative_to(LIBRARY))
        assert migrated.is_relative_to((PROFILE/"Temp").resolve()) and (migrated/".fish-intake.json").is_file()
        key=state["library"]
        assert api("summary")["example"]
        check=api("acceptance",library=key)
        assert check["passed"] and not check["full_library_accepted"],check
        assert check["example"]
        print("PASS: installed embedded runtime, local browser, XLSX SQL CSV, isolated profile")
        backup=Path(api("backup")["path"])
        assert backup.is_file()
    inspect_files()
    data=STATE/"manager/tasks.sqlite"
    files=[data,backup,untouched,retained,*[p for p in LIBRARY.rglob("*") if p.is_file()],
           *[p for p in migrated.rglob("*") if p.is_file()],
           *[p for p in (STATE/"sample").rglob("*") if p.is_file()]]
    before={p:hashof(p) for p in files}
    install()
    assert all(hashof(p)==sha for p,sha in before.items())
    with launch(tray=True) as (host,api):
        state=api("state")
        assert state["library"]==key and state["connections"]==2
        assert api("acceptance",library=key)["passed"]
        print("PASS: in-place repair, notification-area startup, saved generation, settings, file readback")
    inspect_files()
    original=hashof(data)
    # Point only this disposable VM's profile at a malformed, generated file.
    # No original task database or WAL is truncated to induce the failure.
    malformed=data.parent/("tasks-"+"8"*32+".sqlite")
    with malformed.open("xb") as out:
        out.write(b"invalid fixture"*128)
    with (data.parent/"active-store.json").open("x",encoding="utf8") as out:
        json.dump(dict(database=malformed.name),out)
    failed=subprocess.run([APP,"--headless"],timeout=20)
    assert failed.returncode==2
    report=json.loads(SESSION.read_text("utf-8-sig"))
    assert "恢复管理记录" in report["reason"],report.get("reason")
    assert hashof(data)==original
    print("PASS: damaged-management startup shows the specific recovery action")
    restored=os.environ.copy()
    restored["FISH_V2_STATE"]=str(STATE)
    subprocess.run([embedded,"-I","-B","-X","utf8",INSTALLED/"software/app/recovery_v2.py",
                    "--restore",backup.name],env=restored,timeout=30,check=True)
    assert hashof(data)==original
    with launch() as (_,api):
        assert api("state")["library"]==key
        assert api("acceptance",library=key)["passed"]
    assert hashof(data)==original
    files.extend((STATE/"manager").glob("tasks-*.sqlite"))
    print("PASS: restored the verified online backup offline and retained the prior management database")
    # Simulate a cleanup tool removing the selector on this disposable profile.
    # The previous, healthy tasks.sqlite must never silently take its place.
    selector=data.parent/"active-store.json"
    selected=data.parent/json.loads(selector.read_bytes())["database"]
    selected_sha=hashof(selected)
    offline=selector.with_suffix(".offline")
    selector.rename(offline)
    try:
        failed=subprocess.run([APP,"--headless"],timeout=20)
        assert failed.returncode==2
        report=json.loads(SESSION.read_text("utf-8-sig"))
        assert "恢复管理记录" in report["reason"],report.get("reason")
        assert not selector.exists() and hashof(data)==original and hashof(selected)==selected_sha
    finally:
        offline.rename(selector)
    with launch() as (_,api):
        assert api("state")["library"]==key
        assert api("acceptance",library=key)["passed"]
    print("PASS: missing recovery selector blocks stale fallback; both copies retained, selected copy reopened")
    after={p:hashof(p) for p in files}
    uninstall()
    assert all(hashof(p)==sha for p,sha in after.items())
    print("PASS: silent uninstall removed registered program and retained source bytes, state, custom files")
    compatibility=verify_rollback(key)
    digest=hashof(SETUP)
    metrics=json.loads((VENUE/"ui.json").read_bytes())
    history=metrics["historical"]
    library=LIBRARY/"FishToxicology-Library"
    with zipfile.ZipFile(library/".fish-v2/exports/retained-files.zip") as archive:
        selection=json.loads(archive.read("library-manifest.json"))
        assert selection["scope"]=="files" and selection["versions"]=={"names":history["revision"]}
        entry,=selection["files"]
        assert entry["component"]=="names" and archive.testzip() is None
        assert archive.read("library/"+entry["path"])==(library/entry["path"]).read_bytes()
    history["zip_readback"]=True
    print("PASS: retained-version export manifest and original file bytes verified")
    assert {(r["section"],r["ratio"]) for r in metrics["scale"]}=={
        (section,ratio) for section in ("catalog","home") for ratio in (1.25,1.5,2)}
    assert metrics["figure"]["loaded"]>=metrics["figure"]["drawn"]==metrics["figure"]["svgEdges"]>0
    assert metrics["atlas"]["full"]["nodes"]==1058673 and metrics["atlas"]["full"]["lines"]==4356543
    proofs=TEMP/"desktop-proof"
    proofs.mkdir()
    (proofs/FILENAME).write_bytes(inventory)
    import base64
    from html import escape
    previews=TEMP/"desktop-preview"
    previews.mkdir()
    files={}
    for name in ("home","catalog-search","catalog-comparison","catalog-comparison-source","network","removal-info",
                 "network-common","network-figure","network-source","estimate-partial","migration-preview","reception","catalog-mobile",
                 "handoff-check","handoff-check-narrow"):
        image=VENUE/(name+".png")
        data=image.read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n")
        (previews/image.name).write_bytes(data)
        files[image.name]=hashof(image)
    gallery=previews/"index.html"
    logo=base64.b64encode((HERE.parent/"desktop/ui/medaka-filled.png").read_bytes()).decode("ascii")
    html=(HERE/"preview.html").read_text("utf8").replace("__VERSION__",escape(VERSION)).replace("__MEDAKA__",logo)
    gallery.write_text(html,encoding="utf8")
    gallery_screens=TEMP/"gallery-screens"
    gallery_screens.mkdir()
    subprocess.run(["node",str(HERE/"check_preview.cjs"),str(previews),str(gallery_screens)],timeout=90,check=True)
    record=dict(schema=1,commit=os.environ["GITHUB_SHA"],run=os.environ["GITHUB_RUN_ID"],
                version=VERSION,synthetic=True,private_library_accepted=False,setup_sha256=digest,
                windows_file_version=MANIFEST["windows_file_version"],version_resources=5,installed_help_checked=True,
                inventory_sha256=hashlib.sha256(inventory).hexdigest(),inventory_reconstructed=True,
                distribution_sha256=hashof(WORK/"product/distribution.json"),installed_files=len(MANIFEST["files"]),
                prior_version=HISTORY,prior_setup=hashof(PRIOR_SETUP),published_prior=hashof(PRIOR_SETUP)==PRIOR_HASH,
                prior_reopened=True,prior_query_preserved=True,in_place_reinstall=True,compatibility=compatibility,
                cross_volume=True,management_recovery=True,selector_loss_blocked=True,uninstall_retained_data=True,
                components=components,screenshots=files,metrics=metrics,gallery_sha256=hashof(gallery))
    (proofs/"desktop.json").write_text(json.dumps(record,sort_keys=True)+"\n",encoding="utf-8")
    print("APPROVED_TESTED_BYTES",SETUP.name,digest)
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="ascii") as outputs:
        print("setup="+digest,file=outputs)
        print("distribution="+record["distribution_sha256"],file=outputs)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf8") as report:
            print("### Windows 桌面候选版",VERSION,file=report)
            print("\n已检查的安装包为",SETUP.name,"，共",SETUP.stat().st_size,"字节。",file=report)
            print("\nSHA-256 `"+digest+"`\n",file=report)
            print("- 当前账户安装、同版修复、托盘启动、异常恢复、静默卸载及保留资料均通过。",file=report)
            prior="原安装包" if hashof(PRIOR_SETUP)==PRIOR_HASH else "固定提交重构建"
            print("- 已验证 rc.10（"+prior+"）接续、回退、图形安装和卸载确认。使用合成资料。",file=report)
            trust="已复核 Windows 发布者签名和时间戳" if os.environ.get("WINDOWS_SIGNED")=="true" else "无 Windows 发布者签名"
            print("- "+trust+"。接收机实库和发布决定另行确认。",file=report)


if __name__=="__main__":
    try:
        main()
    except BaseException:
        for path in sorted((STATE/"runtime/logs").glob("*.log"))[-6:]:
            print(path.name,re.sub("[a-f0-9]{64}","[omitted]",path.read_text("utf8",errors="replace")[-1800:]))
        raise
