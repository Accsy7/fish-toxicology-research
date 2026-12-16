"""Compile the public desktop from the checkout and pinned redistributables only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE=Path(__file__).resolve().parent
SOURCE=HERE.parent
sys.path.insert(0,str(SOURCE/'desktop'))
from store_v2 import VERSION

# The launcher, helpers and Windows installer must all follow the same release number.
FILE_VERSION=VERSION.replace("-rc.",".") if "-rc." in VERSION else VERSION+".0"
if len(FILE_VERSION.split("."))!=4 or not all(p.isdecimal() and int(p)<=65535 for p in FILE_VERSION.split(".")):
    raise ValueError("A four-part Windows file version is required")

COMPILER=Path(os.environ.get("SystemRoot","."))/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
PYTHON_URL="https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip"
PYTHON_SHA="52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
EXISTING=(
    "base_release_tools.py","full_recovery.py","public_base_media.py","public_current_base.py","portable_common.py","data_preparation.py","local_library_discovery.py",
    "current_synonyms.py","synonym_materials.py","current_sdf_reader.py","public_ecotox.py",
    "current_pathways.py","rebuild_pathway_sources.py","sources/library_download.py",
    "components/current_bioassay.py","components/current_bioassay_worker.py",
    "components/current_pubchem_sdf.py","components/current_sdf_worker.py","components/native_build.py",
    "addons/synonym-source/synonym_reader.py","addons/synonym-source/synonym_worker.py",
    "addons/reactome-goa/native/reactome-directory/reactome_parser.py",
    "addons/reactome-goa/native/reactome-directory/component-manifest.json",
    "addons/reactome-goa/native/goa/tools/source_component.py",
    "addons/originals/native/sdf/sdf_source_adapter.py","software/toolkit/tools/export_jobs.py",
)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def run(args,**opts):
    subprocess.run([str(x) for x in args],check=True,**opts)


def extract(package,dest):
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            if any(c in item.filename for c in (":","\\","..")) or item.filename.startswith("/"):
                raise ValueError("Unsafe member")
        archive.extractall(dest)


def get_drawer(work,app):
    """Pinned upstream distribution. Only the builder needs network access."""
    import base64
    import tarfile
    import time
    import urllib.error
    url="https://registry.npmjs.org/@rdkit/rdkit/-/rdkit-2026.9.3.tgz"
    expected="95tRQOv/ouVdi132vuLJGiTFhBWkfCM3bTANHWd6l7cBroilbkNfrfpaKiSMuiELy2i98TF1gRnlBTaedbXXqw=="
    notice="https://raw.githubusercontent.com/rdkit/rdkit/Release_2026_09_3/license.txt"
    notice_digest="daeb8d194502cbcf34c05c39541a0d02be65bc9bada5b891c1974cd24e9fca30"
    def fetch(addr,limit):
        for attempt in range(3):
            try:
                with urllib.request.urlopen(addr,timeout=60) as stream:
                    return stream.read(limit)
            except (OSError,urllib.error.URLError):
                if attempt==2:
                    raise
                time.sleep(2**attempt)
    data=fetch(url,12*1024**2)
    if base64.b64encode(hashlib.sha512(data).digest()).decode()!=expected:
        raise ValueError("RDKit.js archive digest mismatch")
    terms=fetch(notice,65536)
    if hashlib.sha256(terms).hexdigest()!=notice_digest:
        raise ValueError("RDKit.js copyright notice digest mismatch")
    archive=work/"dependencies"/"rdkit-2026.9.3.tgz"
    archive.write_bytes(data)
    with tarfile.open(archive,"r:gz") as package:
        for name in ("RDKit_minimal.js","RDKit_minimal.wasm"):
            entry=package.getmember("package/dist/"+name)
            if not entry.isfile() or entry.size>10*1024**2:
                raise ValueError("Unexpected RDKit.js file")
            (app/"ui"/name).write_bytes(package.extractfile(entry).read())
    (app/"licenses"/"RDKit-2026.9.3.txt").write_bytes(terms)
    ledger=app/"licenses"/"versions.json"
    versions=json.loads(ledger.read_bytes())
    versions[archive.name]=sha(archive)
    ledger.write_text(json.dumps(versions,indent=2),"utf8")


def build_catalog(work,app):
    """Build the original catalog workbench with an isolated, hash-locked JSX toolchain."""
    import base64
    import tarfile
    import time
    import urllib.error
    staging=work/"catalog"
    modules=staging/"node_modules"
    source=SOURCE/"desktop/catalog"
    ui=app/"ui"
    ledger=app/"licenses/versions.json"
    versions=json.loads(ledger.read_bytes())
    for item in json.loads((HERE/"catalog-lock.json").read_bytes()):
        name=item["name"]
        archive=work/"dependencies"/item["url"].rsplit("/",1)[1]
        for attempt in range(3):
            try:
                with urllib.request.urlopen(item["url"],timeout=60) as stream:
                    maximum=(64 if name=="vis-network" else 16)*1024**2
                    data=stream.read(maximum+1)
                    if len(data)>maximum:
                        raise ValueError("Browser package exceeds its download limit: "+name)
                break
            except (OSError,urllib.error.URLError):
                if attempt==2:
                    raise
                time.sleep(2**attempt)
        if "sha512-"+base64.b64encode(hashlib.sha512(data).digest()).decode()!=item["integrity"]:
            raise ValueError("Browser dependency digest mismatch: "+name)
        archive.write_bytes(data)
        versions[archive.name]=sha(archive)
        with tarfile.open(archive,"r:gz") as pkg:
            if name=="@esbuild/win32-x64":
                (staging/"esbuild.exe").write_bytes(pkg.extractfile("package/esbuild.exe").read())
                continue
            if name=="vis-network":
                # Same verified graph runtime as the original, without document-wide CSS.
                js=pkg.extractfile("package/standalone/esm/vis-network.js").read()
                if hashlib.sha256(js).hexdigest()!="7f85483daeb84751a59924965831966221205f7c948d9a245f8d3cc43d74716d":
                    raise ValueError("Unexpected graph runtime")
                # Our graph lives inside a shadow root with its own external
                # readers.css. Avoid seven unused global <style> elements
                # rejected by the local page's strict style-src policy.
                for suffix in (b"$6",b"$5",b"$4",b"$3",b"$2",b"$1",b""):
                    inject=b"styleInject(css_248z"+suffix+b");"
                    if js.count(inject)!=1:
                        raise ValueError("Unexpected graph style bootstrap")
                    js=js.replace(inject,b"")
                (staging/"vis-network.js").write_bytes(js)
                (app/"licenses/vis-network-10.1.2.txt").write_bytes(pkg.extractfile("package/LICENSE-MIT").read())
                continue
            if name not in ("react","react-dom","scheduler"):
                raise ValueError(name)
            for member in pkg:
                rel=member.name.removeprefix("package/")
                if not member.isfile() or not (rel.endswith(".js") or rel in ("package.json","LICENSE")):
                    continue
                if (not member.name.startswith("package/") or rel.startswith("/") or ".." in rel
                        or "\\" in rel or ":" in rel):
                    raise ValueError("Unsafe module member")
                dest=modules/name/rel
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(pkg.extractfile(member).read())
        manifest=json.loads((modules/name/"package.json").read_bytes())
        if manifest["name"]!=name or manifest["version"]!=item["version"]:
            raise ValueError("Unexpected browser dependency: "+name)
        shutil.copy2(modules/name/"LICENSE",app/"licenses"/(name+"-"+item["version"]+".txt"))
    ledger.write_text(json.dumps(versions,indent=2),"utf8")
    shutil.copy2(source/"assets/LICENSE-feather.txt",app/"licenses/Feather.txt")
    # No postinstall hooks. Resolve modules only in the temporary builder.
    shutil.copytree(source,staging/"src")
    for entry,target in (("entry.jsx","catalog.js"),("layout-worker.js","catalog-worker.js"),
                         ("observation/layout-worker.js","observation-worker.js"),
                         ("readers.css","readers.css")):
        run([staging/"esbuild.exe",staging/"src"/entry,"--bundle","--minify","--target=chrome100",
             "--loader:.svg=file","--asset-names=catalog-assets/[name]",
             "--outfile="+str(ui/target),"--legal-comments=inline"],cwd=staging,env={**os.environ,"NODE_PATH":""})


def get_runtime(work,app):
    wheels=work/"dependencies"
    wheels.mkdir()
    runtime=app/"software/runtime/python"
    runtime.mkdir(parents=True)
    archive=wheels/"python.zip"
    with urllib.request.urlopen(PYTHON_URL,timeout=70) as src,archive.open("xb") as dest:
        shutil.copyfileobj(src,dest)
    if sha(archive)!=PYTHON_SHA:
        raise ValueError("Unexpected CPython distribution")
    extract(archive,runtime)
    licenses=app/"licenses"
    licenses.mkdir()
    shutil.copy2(runtime/"LICENSE.txt",licenses/"CPython.txt")
    run([sys.executable,"-m","pip","download","--disable-pip-version-check","--only-binary=:all:",
         "--platform","win_amd64","--implementation","cp","--python-version","3.14","--abi","cp314",
         "--no-deps","--require-hashes","-r",HERE/"runtime-lock.txt","-d",wheels])
    site=runtime/"Lib/site-packages"
    vendor=app/"addons/originals/vendor"
    for wheel in wheels.glob("*.whl"):
        indexed=wheel.name.startswith("indexed_gzip-")
        extract(wheel,vendor if indexed else site)
        if wheel.name.startswith("urllib3-"):
            (app/"vendor-wheels").mkdir(exist_ok=True)
            shutil.copy2(wheel,app/"vendor-wheels"/wheel.name)
        with zipfile.ZipFile(wheel) as package:
            names=[n for n in package.namelist() if not n.endswith("/") and
                   Path(n).name.lower().startswith(("license","licence","copying","notice"))]
            if not names:
                raise ValueError("Missing dependency notices: "+wheel.name)
            for i,name in enumerate(names):
                (licenses/(wheel.stem.split("-")[0]+str(i)+".txt")).write_bytes(package.read(name))
    (runtime/"python314._pth").write_text(
        "python314.zip\n.\nLib/site-packages\n../../../addons/originals/vendor\n","ascii")
    (licenses/"versions.json").write_text(json.dumps(
        {p.name:sha(p) for p in sorted(wheels.iterdir())},indent=2),"utf8")
    return runtime/"python.exe"


def compile_windows(work,dest):
    version=work/"BuildVersion.cs"
    version.write_text('internal static class BuildVersion {public const string Value="'+VERSION+'";}',"ascii")
    compiler=[COMPILER,"/nologo","/target:winexe","/platform:anycpu","/optimize+","/codepage:65001",
              "/reference:System.Web.Extensions.dll"]
    builder=work/"BuildIcon.exe"
    icon=dest/"software/app/FishToxicology.ico"
    run([COMPILER,"/nologo","/target:exe","/reference:System.Drawing.dll","/out:"+str(builder),HERE/"BuildIcon.cs"])
    run([builder,icon,work,SOURCE/"desktop/ui/medaka-filled.png"])
    info=work/"Product.cs"
    info.write_text('using System.Reflection; [assembly: AssemblyProduct("FishToxicology")] '
                    '[assembly: AssemblyFileVersion("'+FILE_VERSION+'")] '
                    '[assembly: AssemblyInformationalVersion("'+VERSION+'")]','utf8')
    compiler+=["/win32icon:"+str(icon)]
    run(compiler+["/define:DESKTOP_V2","/out:"+str(dest/"FishToxicology.exe"),
                  SOURCE/"launcher/Launcher.cs",SOURCE/"launcher/StartupWindow.cs",info])
    run(compiler+["/out:"+str(dest/"Uninstall.exe"),HERE/"DesktopRemoval.cs",version,info])
    run(compiler+["/out:"+str(dest/"Restore.exe"),HERE/"Restore.cs",info])
    run(compiler+["/out:"+str(dest/"software/app/Picker.exe"),HERE/"Picker.cs",info])


def package(work,platform_only=False,*,stage_signing=False):
    work.mkdir(parents=True,exist_ok=False)
    dest=work/"product"
    app=dest/"software"/"app"
    app.mkdir(parents=True)
    compile_windows(work,dest)
    for name in EXISTING:
        path=SOURCE/"app"/name
        dst=app/name
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,dst)
    shutil.copy2(SOURCE.parent/"LICENSE",dest/"LICENSE.txt")
    shutil.copy2(SOURCE.parent/"THIRD_PARTY_NOTICES.md",dest/"THIRD_PARTY_NOTICES.md")
    shutil.copy2(HERE/"runtime-lock.txt",app/"runtime-lock.txt")
    python=get_runtime(work,app)
    run([python,"-I","-B","-X","utf8","-c","import duckdb,openpyxl,urllib3,sqlite3,indexed_gzip,ssl; print('Runtime OK',duckdb.__version__,sqlite3.sqlite_version)"])
    if platform_only:
        return
    for name in ("portable_boot.py","store_v2.py","diagnostics.py","transport.py","library_v2.py",
                 "assets_v2.py","sources_v2.py","recovery_v2.py","queries_v2.py","catalogue_v2.py","research_v2.py","network_v2.py","catalog_graph_v2.py","demo_v2.py","exports_v2.py",
                 "restore_v2.py","receiver_v2.py","migration_v2.py","legacy_v2.py","media_v2.py","documents_v2.py","semantic_v2.py","ui/papers.js","profiles_v2.py","reader_links_v2.py","ui/search.js","ui/profiles.js","ui/research.js","ui/depict.js",
                 "ui/index.html","ui/medaka-filled.png","ui/workspace.js","ui/network.js","ui/atlas.js","ui/atlas-render.js","ui/workspace.css",
                 "ui/desktop.js","ui/desktop.css"):
        dst=app/name
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(SOURCE/"desktop"/name,dst)
    get_drawer(work,app)
    build_catalog(work,app)
    shutil.copy2(SOURCE/"desktop/使用说明.txt",dest/"使用说明.txt")
    files=[{"path":p.relative_to(dest).as_posix(),"bytes":p.stat().st_size,"sha256":sha(p)}
           for p in sorted(dest.rglob("*")) if p.is_file()]
    (dest/"distribution.json").write_text(json.dumps(dict(version=VERSION,private_materials=False,
        commit=os.environ.get("GITHUB_SHA"),files=files),ensure_ascii=False,indent=1),"utf8")
    if stage_signing:
        return
    output=work/"dist"
    output.mkdir()
    recipe=work/"setup.iss"
    recipe.write_text((HERE/"setup.iss").read_text("utf8"),"utf-8-sig")
    compiler=Path(os.environ["ProgramFiles(x86)"])/"Inno Setup 6/ISCC.exe"
    run([compiler,"/Qp","/DBuildVersion="+VERSION,"/DFileVersion="+FILE_VERSION,"/DBuildRoot="+str(dest),
         "/DBuildOutput="+str(output),"/DBuildArt="+str(work),recipe])
    setup=next(output.glob("*.exe"))
    print("DESKTOP INSTALLER",setup.name,setup.stat().st_size,sha(setup))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("build",type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--platform-only",action="store_true")
    mode.add_argument("--stage-signing",action="store_true")
    args=parser.parse_args()
    if args.stage_signing:
        if not (os.name=="nt" and os.getenv("GITHUB_ACTIONS")=="true" and
                os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and
                args.build==Path(os.environ["RUNNER_TEMP"])/"sign-build"):
            raise SystemExit("Signing inputs require a hosted staging directory")
        package(args.build,stage_signing=True)
        sys.path.insert(0,str(HERE))
        from check_removal import compile_tool
        stage=args.build.parent/"unsigned"
        stage.mkdir()
        for name in ("product","setup-mark.bmp","setup-side.bmp"):
            (args.build/name).rename(stage/name)
        (stage/"legacy").mkdir()
        compile_tool(stage/"legacy/Uninstall.exe")
    else:
        package(args.build,args.platform_only)
