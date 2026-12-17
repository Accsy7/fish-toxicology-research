"""Assemble a complete candidate from a hash-pinned Windows distribution.

No extraction or test installation. All application code comes from this tree
or the identified input archive. The caller supplies the compiled launcher.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


ROOT = Path(__file__).resolve().parent
VERSION = "20261214.21"
PARENT = "119e8f1a6bf5d81e919bb6c4b9b43cfb753f63e54e21de466b22cfd36bd95adc"
TOP = "FishToxicology/"
APP = "software/app/"
CATALOG = "web-catalog.json.gz"
SEAL = "web-software-seal.json"
PORTABLE = "portable-software.json"
RELEASE = "release-manifest.json"
SERVER = "software/toolkit/tools/serve_workspace.py"
FRONT = "frontend-r10/index.html"
# Only explicit product files. Never walk a working directory into the package.
OVERLAY = (
    "data_preparation.py", "portable_boot.py", "local_library_discovery.py", "library_repair.py",
    "whole_library.py", "current_reader_http.py", "current_synonyms.py",
    "components/current_pubchem_sdf.py", "public_current_base.py",
    "software/toolkit/tools/export_jobs.py",
)


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",",":"))+"\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stamp(data):
    return dict(bytes=len(data), sha256=digest(data))


def text(name):
    return (ROOT/"app"/name).read_text("utf-8")


def replace_section(source, begin, end, value):
    if source.count(begin)!=1:
        raise ValueError("Ambiguous or missing UI section: "+begin)
    start = source.index(begin)
    stop = source.index(end, start)
    return source[:start]+value+source[stop:]


def frontend(source):
    value = replace_section(source, "function libraryDependencyMessage(errors) {",
                            "function LTPCreateClient(options={}) {", text("whole_library_ui.js")+"\n"+text("receipt_checks.js")+"\n")
    return replace_section(value, "<style>dialog.wl-dialog{", "</style>",
                           "<style>"+text("whole_library_dialog.css"))


def export_handler(source):
    """Route direct Excel exports through the portable UI's isolated writer."""
    return replace_section(source, "    def xlsx(self,a):", "    def sql(self,a):", """    def xlsx(self,a):
        jobs=self.export_jobs()
        job=jobs.create(a,'xlsx',direct=True)
        deadline=time.monotonic()+600
        while job['status'] in ('queued','running'):
            if time.monotonic()>deadline:
                raise ValueError('导出仍在后台进行，请在任务列表中查看。')
            time.sleep(0.2)
            job=jobs.get(job['id'])
        if job['status']!='complete':
            raise ValueError(job.get('error') or 'Excel 导出未完成。')
        return self.file(jobs.file(job['id']))

""")


def member_name(name):
    if (not name or "\\" in name or ":" in name or name.startswith("/")
            or any(p in ("",".","..") or p.rstrip(" .")!=p for p in name.split("/"))):
        raise ValueError("Unsafe archive member")
    return name


def document_payload(catalog, locations):
    required = [r for r in catalog["objects"] if r["kind"] in ("pdf","html","xml")
                and not r.get("optional") and not r.get("blocked_reason") and r.get("required",True)]
    if len(required)!=66 or set(locations)!={r["sha256"] for r in required}:
        raise ValueError("Expected exactly the approved personal document set")
    payload = {}
    for row in required:
        name = member_name(row["id"])
        filename, member = locations[row["sha256"]]
        limit = row["bytes"]
        if member is None:
            with Path(filename).open("rb") as stream:
                data = stream.read(limit+1)
        else:
            with ZipFile(filename) as source, source.open(member) as stream:
                data = stream.read(limit+1)
        if len(data)!=limit or digest(data)!=row["sha256"]:
            raise ValueError("Personal document does not match the catalog: "+name)
        payload["recipient-materials/"+name]=data
    if len(payload)!=len(required):
        raise ValueError("Duplicate personal document ID")
    return payload


def reseal(rows, delta):
    by_path = {r["path"]:r for r in rows}
    if len(by_path)!=len(rows):
        raise ValueError("Duplicate control path")
    for name, data in delta.items():
        by_path.setdefault(name, {"path":name}).update(stamp(data))
    return sorted(by_path.values(),key=lambda row:row["path"])


def app_seals(read, changes):
    catalog = json.loads(gzip.decompress(read(CATALOG)))
    old = {r["path"]:r for r in catalog["files"]}
    for path,data in changes.items():
        row = old.get(path)
        if row is None:
            row = dict(path=path, source=path, components=["shared-controls"],
                       mode="copy-software-control")
            catalog["files"].append(row)
            catalog["plan"]["software_files"]+=1
        if row["mode"]!="copy-software-control":
            raise ValueError("A software change cannot replace a material")
        catalog["plan"]["software_bytes"]+=len(data)-row.get("bytes",0)
        row.update(stamp(data))
    raw = encoded(catalog)
    if len(raw)>16*1024**2:
        raise ValueError("Web catalog exceeds reader limit")
    changes[CATALOG] = gzip.compress(raw,compresslevel=6,mtime=0)
    changes[SEAL] = encoded(reseal(json.loads(read(SEAL)), changes))
    portable = json.loads(read(PORTABLE))
    portable["files"] = reseal(portable["files"],changes)
    changes[PORTABLE] = encoded(portable)


def assemble(parent, launcher, locations=None):
    def read(path):
        return parent.read(TOP+APP+path)
    changes = {path:text(path).encode() for path in OVERLAY}
    changes[FRONT] = frontend(read(FRONT).decode()).encode()
    changes[SERVER] = export_handler(read(SERVER).decode()).encode()
    network = json.loads(read("public-base-network.json"))
    network["software_version"] = VERSION
    changes["public-base-network.json"] = encoded(network)
    if locations is not None:
        changes.update(document_payload(json.loads(read("sources/material_catalog.json")),locations))
    app_seals(read, changes)
    delta = {APP+key:value for key,value in changes.items()}
    delta["FishToxicology.exe"] = launcher
    guide = (ROOT/"guide.zh-CN.txt").read_text("utf-8")
    notice = ("仅限本人在获准的设备上使用。内含 66 份自用文献，请勿转发或公开上传。"
              if locations is not None else "本包不含自用文献。补装时请选择本人获准使用的原件。")
    for name in ("使用说明.txt","B机操作说明.txt"):
        delta[name] = (notice+"\n\n"+guide).replace("\n","\r\n").encode("utf-8-sig")
    manifest = json.loads(parent.read(TOP+RELEASE))
    manifest.update(id="portable-whole-library-candidate-"+VERSION,
                    parent_software_zip_sha256=PARENT, private_candidate=True,
                    publication_authorized=False, B_acceptance=False,
                    data_included=locations is not None, personal_data_included=locations is not None,
                    personal_document_count=66 if locations is not None else 0,
                    software_changes_only=locations is None, whole_library_scientific_acceptance=False)
    manifest["software_files"] = reseal(manifest["software_files"],delta)
    delta[RELEASE] = encoded(manifest)
    return delta


def write_archive(parent, dest, delta):
    names = [member_name(i.filename) for i in parent.infolist()]
    additions = sorted(TOP+k for k in delta if TOP+k not in names)
    names += additions
    if len(names)!=len({p.casefold() for p in names}) or not all(p.startswith(TOP) for p in names):
        raise ValueError("Archive contains duplicate or unexpected members")
    with ZipFile(dest,"w",compression=ZIP_DEFLATED,compresslevel=5,allowZip64=True) as output:
        for name in names:
            path = member_name(name.removeprefix(TOP))
            if path in delta:
                info = ZipInfo(name,(2026,12,14,0,0,0))
                info.compress_type=ZIP_DEFLATED
                output.writestr(info,delta[path])
            else:
                with parent.open(name) as source, output.open(name,"w") as target:
                    shutil.copyfileobj(source,target,1024**2)


def build(base, output, launcher, launcher_sha256, locations=None):
    if output.exists():
        raise FileExistsError("Choose a new destination. Historical archives are never overwritten.")
    if output.suffix.lower()!=".zip" or (locations is not None and "本人换机" not in output.name):
        raise ValueError("Use a .zip destination. Personal packages require 本人换机 in their name.")
    if not launcher.startswith(b"MZ") or digest(launcher)!=launcher_sha256:
        raise ValueError("Launcher does not match the Windows build")
    with base.open("rb") as source:
        if hashlib.file_digest(source,"sha256").hexdigest()!=PARENT:
            raise ValueError("Expected Windows 20261125.15")
        source.seek(0)
        with ZipFile(source) as parent:
            delta=assemble(parent,launcher,locations)
            output.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent,prefix=".assembly-") as directory:
                temporary=Path(directory)/output.name
                write_archive(parent,temporary,delta)
                with temporary.open("rb") as stream:
                    sha=hashlib.file_digest(stream,"sha256").hexdigest()
                if os.name=="nt":
                    temporary.rename(output)
                else:
                    os.link(temporary,output)
    return {"name":output.name,"bytes":output.stat().st_size,"sha256":sha,"parent_sha256":PARENT,
            "version":VERSION,"personal_documents":66 if locations is not None else 0,
            "launcher_sha256":launcher_sha256,"publication_authorized":False,"B_acceptance":False}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--launcher",type=Path,required=True)
    parser.add_argument("--launcher-sha256",required=True)
    parser.add_argument("--personal-map-stdin",action="store_true",
                        help="Private builds only. Read a digest to [path, archive member or null] map.")
    args=parser.parse_args()
    locations=json.load(sys.stdin) if args.personal_map_stdin else None
    print(json.dumps(build(args.base,args.output,args.launcher.read_bytes(),args.launcher_sha256,locations),
                     ensure_ascii=False,indent=2))
