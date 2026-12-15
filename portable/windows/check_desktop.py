"""Exercise the compiled installed product on a fresh hosted Windows VM only."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import urllib.error
import winreg

if (os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true"
        or os.environ.get("FISH_ISOLATED_LIBRARY_QA")!="1" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"):
    raise SystemExit("Requires the disposable GitHub-hosted Windows job")

HERE=Path(__file__).resolve().parent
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
    assert hashof(INSTALLED/"distribution.json")==hashof(WORK/"product/distribution.json")
    assert not MANIFEST["private_materials"]
    for item in MANIFEST["files"]:
        p=INSTALLED/item["path"]
        assert p.is_relative_to(INSTALLED) and hashof(p)==item["sha256"],p.name
        assert "recipient-materials" not in item["path"]
    assert not (INSTALLED/"runtime").exists()


def install():
    log=TEMP/("setup-"+str(time.time_ns())+".log")
    try:
        subprocess.run([SETUP,"/VERYSILENT","/SUPPRESSMSGBOXES","/SP-","/NORESTART","/LOG="+str(log)],
                       timeout=120,check=True)
        assert read_key()==MAINT and MAINT.is_file()
        inspect_files()
        subprocess.run([REMOVE,"--check-registration"],timeout=15,check=True)
    except BaseException:
        if log.is_file():
            print(log.read_text("utf8",errors="replace")[-1550:])
        raise
    print("PASS: current-user installation, verified files, uninstall registration",len(MANIFEST["files"]))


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
        def api(path,**fields):
            return json.loads(request(host,"/api/"+path,header,json.dumps(fields).encode()))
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


def uninstall():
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


SIMULATED="2.0.0-qa-prior"
PRIOR=INSTALLED.parent/SIMULATED
OLDER=PRIOR/"FishToxicology.exe"


def install_fixture_release():
    # A different version identity, same schema. Never publish this fixture.
    # This tests side-by-side installation and fallback, not a version in the
    # field or a database schema migration from a user's machine.
    assert not PRIOR.exists()
    staging=WORK/"simulated-previous"
    staging.mkdir()
    product=staging/"app"
    shutil.copytree(WORK/"product",product)
    store=product/"software/app/store_v2.py"
    old=store.read_text("utf8")
    source=old.replace('VERSION = "'+VERSION+'"','VERSION = "'+SIMULATED+'"')
    assert old!=source
    store.write_text(source,"utf8")
    stamp=staging/"BuildVersion.cs"
    stamp.write_text('internal static class BuildVersion {public const string Value="'+SIMULATED+'";}',"ascii")
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([compiler,"/nologo","/target:winexe","/codepage:65001","/out:"+str(product/"Uninstall.exe"),
                    HERE/"DesktopRemoval.cs",stamp],check=True)
    previous={**MANIFEST,"version":SIMULATED,"commit":"disposable simulation",
              "files":[dict(path=row["path"],bytes=(product/row["path"]).stat().st_size,
                            sha256=hashof(product/row["path"])) for row in MANIFEST["files"]]}
    (product/"distribution.json").write_text(json.dumps(previous),"utf8")
    compiler=Path(os.environ["ProgramFiles(x86)"])/"Inno Setup 6/ISCC.exe"
    subprocess.run([compiler,"/Qp","/DBuildVersion="+SIMULATED,"/DBuildRoot="+str(product),
                    "/DBuildOutput="+str(staging),WORK/"setup.iss"],check=True,timeout=90)
    setup=next(staging.glob("FishToxicology-Setup-*.exe"))
    subprocess.run([setup,"/VERYSILENT","/SUPPRESSMSGBOXES","/SP-","/NORESTART"],timeout=100,check=True)
    subprocess.run([PRIOR/"Uninstall.exe","--check-registration"],timeout=20,check=True)
    with launch(OLDER) as (_,api):
        assert api("state")["version"]==SIMULATED
        api("configure",connections=3)


def verify_rollback(key):
    with launch(OLDER) as (_,api):
        state=api("state")
        assert state["version"]==SIMULATED and state["library"]==key
        assert api("acceptance",library=key)["passed"]
    subprocess.run([PRIOR/"maintenance/unins000.exe","/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART"],
                   timeout=90,check=True)
    assert not OLDER.exists()
    print("PASS: simulated same-schema side-by-side upgrade, previous launcher retained and usable after rollback")


def main():
    assert not INSTALLED.exists() and not STATE.exists()
    LIBRARY.mkdir()
    VENUE.mkdir()
    untouched=LIBRARY/"自有文件.txt"
    untouched.write_bytes(b"preserved")
    install_fixture_release()
    install()
    assert OLDER.is_file()
    embedded=INSTALLED/"software/app/software/runtime/python/python.exe"
    subprocess.run([embedded,"-I","-B","-X","utf8",HERE/"check_components.py"],timeout=300,check=True)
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
        assert state["jobs"]["active"]==0 and len(state["libraries"])==2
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
    after={p:hashof(p) for p in files}
    uninstall()
    assert all(hashof(p)==sha for p,sha in after.items())
    print("PASS: silent uninstall removed registered program and retained source bytes, state, custom files")
    verify_rollback(key)
    digest=hashof(SETUP)
    print("APPROVED_TESTED_BYTES",SETUP.name,digest)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf8") as report:
            print("### Windows 桌面候选版",VERSION,file=report)
            print("\n已检查的安装包为",SETUP.name,"，共",SETUP.stat().st_size,"字节。",file=report)
            print("\nSHA-256 `"+digest+"`\n",file=report)
            print("- 当前账户安装、同版修复、托盘启动、异常恢复、静默卸载及保留资料均通过。",file=report)
            print("- 同结构的模拟旧版可并存、回退。安装后的浏览器操作及组件读取使用合成资料。",file=report)
            print("- 未签名。尚需接收机验收、实际规模验证及独立发布复核。",file=report)


if __name__=="__main__":
    try:
        main()
    except BaseException:
        for path in sorted((STATE/"runtime/logs").glob("*.log"))[-6:]:
            print(path.name,re.sub("[a-f0-9]{64}","[omitted]",path.read_text("utf8",errors="replace")[-1800:]))
        raise
