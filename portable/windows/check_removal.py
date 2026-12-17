"""Windows runner only. Real compiled preview + removal, synthetic files, no recipient data."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile


HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from dialog_qa import wizard
from release_version import write_product_attributes
sys.path.insert(0,str(HERE.parent/"desktop"))
from store_v2 import VERSION
CSC=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def compile_tool(dest,fixture=None):
    args=[str(CSC),"/nologo","/target:winexe","/platform:anycpu","/optimize+","/codepage:65001",
          "/reference:System.Web.Extensions.dll","/reference:System.IO.Compression.dll","/out:"+str(dest),str(HERE/"LegacyRemoval.cs")]
    if fixture:
        args.extend(["/define:FIXTURE",str(fixture)])
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        metadata=Path(tmp)/"Product.cs"
        write_product_attributes(metadata,VERSION)
        subprocess.run(args+[str(metadata)],check=True)


def check():
    if os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted":
        raise SystemExit("Only for a hosted Windows runner")
    runner=Path(os.environ["RUNNER_TEMP"])
    public=runner/"Uninstall.exe"
    if os.environ.get("WINDOWS_SIGNED")=="true":
        signed=runner/"signed/legacy/Uninstall.exe"
        if not signed.is_file() or public.exists():
            raise RuntimeError("Expected only this run's signed legacy tool")
        shutil.copy2(signed,public)
    else:
        compile_tool(public)
    with tempfile.TemporaryDirectory(dir=runner) as d:
        work=Path(d)
        root=work/"资料 空格"/"FishToxicology"
        synthetic=work/"Uninstall-fixture.exe"
        def write(rel,content):
            dest=root/rel
            dest.parent.mkdir(exist_ok=True,parents=True)
            dest.write_bytes(content)
        def invoke(code,*args,exe=synthetic,archive=None):
            arguments=[str(exe),*args,str(root)]
            if archive is not None:
                arguments.append(str(archive))
            operation=subprocess.run(arguments,capture_output=True,timeout=25)
            assert operation.returncode==code,(operation.returncode,operation.stdout,operation.stderr)
            return operation.stdout
        kept=["FishToxicology-Library/important.bin","user/personal/notes.txt","runtime/exports/sheet.xlsx",
              "runtime/whole-library-reports/data.json","software/app/recipient-materials/docs",
              "software/app/data/catalog.json","software/app/research/user.tsv",
              "software/app/reader-files.json.gz","software/app/sources/material_catalog.json"]
        program=["FishToxicology.exe","software/app/code.py","software/app/nested/a.dll","使用说明.txt"]
        rows=[]
        for index,name in enumerate(kept+program):
            data=b"data"+bytes([index])
            write(name,data)
            rows.append(dict(path=name,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))
        raw=json.dumps(dict(schema="fish-portable-release-v1",id="fixture",software_files=rows),ensure_ascii=False).encode()
        control=root/"release-manifest.json"
        control.write_bytes(raw)
        fixture=work/"Test.cs"
        archived=raw.replace(b'"fixture"',b'"alternate"')
        assert archived!=raw
        original=work/"safe.zip"
        with zipfile.ZipFile(original,"x",compression=zipfile.ZIP_DEFLATED) as output:
            output.writestr("FishToxicology/release-manifest.json",archived)
            output.writestr("FishToxicology/app/ignored-fixture.dat",b"ignore")
        original_bytes=original.read_bytes()
        archive_pin=hashlib.sha256(hashlib.sha256(original_bytes).digest()).hexdigest()
        fixture.write_text('class Synthetic{public const string ManifestHash="'+hashlib.sha256(raw).hexdigest()+
                           '";public const string ArchivePin="'+archive_pin+'";}',"ascii")
        compile_tool(synthetic,fixture)
        interactive=work/"interactive"/"FishToxicology"
        shutil.copytree(root,interactive)
        custom=interactive/"software/app/custom.dat"
        custom.write_bytes(b"unlisted user file")
        baseline={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in interactive.rglob("*") if p.is_file()}
        wizard("portable-cancel",synthetic,interactive)
        assert all(hashlib.sha256(p.read_bytes()).hexdigest()==digest for p,digest in baseline.items())
        wizard("portable-confirm",synthetic,interactive)
        assert all(not (interactive/name).exists() for name in program+["release-manifest.json"])
        assert all(hashlib.sha256(p.read_bytes()).hexdigest()==baseline[p] for p in
                   [custom,*[interactive/name for name in kept]])
        print("PASS: legacy confirmation cancelled, then completed with user files and manifest exceptions preserved")
        invoke(2,"--preview",exe=public)
        invoke(2,"--fixture-confirm",exe=public)
        assert (root/program[0]).is_file()
        control.write_bytes(archived)
        invoke(2,"--preview")
        invoke(2,"--preview",exe=public,archive=original)
        modified=work/"changed.zip"
        modified.write_bytes(original_bytes+b"other")
        invoke(2,"--fixture-confirm",archive=modified)
        preview=json.loads(invoke(0,"--preview",archive=original))
        assert preview["version"]=="alternate" and preview["files"]==len(program)
        control.write_bytes(archived.replace(b"alternate",b"alteredxx"))
        invoke(2,"--fixture-confirm",archive=original)
        assert (root/program[0]).is_file()
        assert not (work/"FishToxicology/app/ignored-fixture.dat").exists()
        assert original.read_bytes()==original_bytes
        control.write_bytes(raw+b" ")
        invoke(2,"--fixture-confirm")
        assert (root/program[0]).is_file()
        control.write_bytes(raw)
        preview=json.loads(invoke(0,"--preview"))
        assert preview["files"]==len(program) and preview["held"]==0,preview
        write("software/app/custom.dat",b"custom")
        link=work/"link"
        os.link(root/program[1],link)
        outside=work/"external"
        outside.mkdir()
        # Simulate a junction pointing to a byte-identical file outside the install.
        path=root/"software/app/nested"
        real=path.with_name("original")
        path.rename(real)
        shutil.copy2(real/"a.dll",outside/"a.dll")
        subprocess.run(["powershell.exe","-NoProfile","-Command",
                        "New-Item -ItemType Junction -Path $env:FISH_JUNCTION -Target $env:FISH_OUTSIDE | Out-Null"],
                       check=True,env={**os.environ,"FISH_JUNCTION":str(path),"FISH_OUTSIDE":str(outside)})
        write(program[3],b"other")
        changed=json.loads(invoke(0,"--preview"))
        assert changed["held"]==3 and changed["files"]==1,changed
        invoke(4,"--fixture-confirm")
        assert not (root/program[0]).exists()
        assert (root/program[1]).read_bytes()==link.read_bytes()
        assert (root/program[3]).read_bytes()==b'other'
        assert (outside/'a.dll').is_file() and (root/'software/app/custom.dat').is_file()
        assert control.exists()
        path.rmdir()
        real.rename(path)
        link.unlink()
        write(program[3],b"data"+bytes([len(rows)-1]))
        control.write_bytes(archived)
        invoke(0,"--fixture-confirm",archive=original)
        assert original.read_bytes()==original_bytes
        print("PASS: trusted ZIP fallback, different ZIP, wrong manifest, no extraction, no modification")
        assert all((root/name).is_file() for name in kept)
        assert all(not (root/name).exists() for name in program)
        assert not control.exists()
        assert (outside/"a.dll").is_file()
        print("PASS: untrusted manifest, preview, same-size change, hardlink, junction, restart, retained data")
        print("Uninstall.exe SHA256 "+hashlib.sha256(public.read_bytes()).hexdigest())


if __name__=="__main__":
    check()
