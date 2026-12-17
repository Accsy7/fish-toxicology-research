"""One durable queue for each desktop profile. No network on startup."""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time

import assets_v2 as assets
import sources_v2 as sources
from diagnostics import Fault, MESSAGES, classify
from store_v2 import COMPONENTS, KINDS, STATES, Store, VERSION, atomic, pack, read_object, safe, tick, uid
from transport import Transfer, Web

MARKER=".fish-intake.json"
OWNER="fish-whole-library-intake-v1"
LEAF="FishToxicology-Library"
APP=Path(__file__).resolve().parent
APP_ROOT=APP.parent.parent if APP.name=="app" else APP.parent
BLOCKED={"missing","unsupported","no_library","permission","network_access","not_found","space","locked",
         "proxy","proxy_auth","portal","redirect"}
PUBLIC={"pubchem","bioassay","ecotox","pathways","names_online"}
LIMITATIONS=["base","epa-toxval","fulltext","kegg-local","molecular-sources","originals",
             "rebuilt-sources","source-catalogs","toxref"]


@contextmanager
def lease(path):
    with safe(path).open("a+b") as f:
        if not f.seek(0,2):
            f.write(b"1")
            f.flush()
        f.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise Fault("locked") from exc
        yield


def recognized(root):
    marker=safe(root/MARKER)
    return marker.is_file() and read_object(marker,65536).get("schema")==OWNER


def new_root(parent,*,sample=False):
    root=safe(parent/LEAF)
    if not root.exists():
        root.mkdir()
        atomic(root/MARKER,pack(dict(schema=OWNER,desktop=VERSION,example=sample)).encode())
    if not recognized(root):
        raise Fault("no_library","同名子目录已有其他内容，请换一个位置。")
    if bool(read_object(root/MARKER).get("example"))!=sample:
        raise Fault("unsafe_path","示例区和研究资料必须分开。")
    return root


def library_stamp(root,*,create=False):
    record=safe(root/".fish-v2/library.json")
    if not record.is_file() and create:
        with lease(root/".fish-intake.lock"):
            if not record.exists():
                atomic(record,pack(dict(format=1,id=uid())).encode())
    if not record.is_file():
        raise Fault("version_conflict","当前盘符对应另一份资料库，请单独接入。")
    meta=read_object(record,4096)
    if meta.get("format")!=1 or not re.fullmatch("[a-f0-9]{32}",str(meta.get("id",""))):
        raise Fault("source_invalid","未能核对资料库标识。")
    return meta["id"]


def validate_quote(args):
    if (not isinstance(args,dict) or set(args) not in ({"source_version"},{"source_version","reuse_generation"})
            or not all(isinstance(v,str) and re.fullmatch("[a-f0-9]{64}",v) for v in args.values())):
        raise Fault("invalid_request","请重新核对来源和空间。")


def scoped(service,record):
    root=safe(record["location"])
    if not root.is_dir() or not recognized(root):
        raise Fault("missing","原资料盘未接入，或资料库标记不存在。")
    if record["normalized"]!=os.path.normcase(str(root))+"|"+library_stamp(root):
        raise Fault("version_conflict","这个路径已换成另一份资料。请单独接入新盘，或换回原盘。")
    sample=record["mode"]=="example"
    if (sample!=bool(read_object(root/MARKER).get("example"))
            or sample!=(root==service.home/"sample"/LEAF)
            or (not sample and (root.is_relative_to(service.home) or root.is_relative_to(APP_ROOT)))):
        raise Fault("unsafe_path")
    return root


class Context:
    def __init__(self,service,row,stop):
        self.service=service
        self.store=service.store
        self.row=row
        self.args=json.loads(row["source"])
        self.job=row["id"]
        self.key=row["library"]
        self.library=self.store.get("library",self.key)
        self.kind=row["kind"]
        self.root=scoped(service,self.library)
        self.owner=safe(self.library["owner"]) if self.library.get("owner") else None
        self.private=safe(self.root/".fish-v2")
        self.stop=stop
        self.family=self.job
        seen=set()
        with self.store.connection() as con:
            while True:
                if self.family in seen:
                    raise Fault("damaged_state","任务接续关系异常。")
                seen.add(self.family)
                parent=con.execute("SELECT parent_id,library,kind FROM job WHERE id=?",(self.family,)).fetchone()
                if not parent or parent[1]!=self.key or parent[2]!=self.kind:
                    raise Fault("damaged_state")
                if not parent[0]:
                    break
                self.family=parent[0]
        self._transfer=None

    def cancel(self):
        if self.service.stopping.is_set():
            raise Fault("interrupted")
        if self.stop.is_set():
            raise Fault("cancelled")

    def report(self,stage,**fields):
        self.cancel()
        self.store.update(self.job,stage,**fields)

    def emit(self,fields):
        phase=fields.get("phase")
        if phase=="download":
            self.report("获取原件",done=fields.get("object_bytes"),total=fields.get("object_total"),
                        unit="bytes",label=fields.get("object"))
        elif phase=="retry":
            self.report("等待来源恢复",retry=fields.get("attempt"),wait=fields.get("wait"),label=fields.get("object"))
        elif phase:
            self.report(phase,done=fields.get("completed"),total=fields.get("total"),
                        unit="files",label=fields.get("object"))

    @staticmethod
    def ready(item,message,**other):
        kind={"names":"names","base":"species","ecotox":"ecotox","pubchem":"pubchem",
              "bioassay":"cid","pathways":"reactome"}.get(item["component"])
        receipt=dict(message=message,**other)
        if kind and item["receipt"].get("count",0)>0:
            receipt.update(lookup=kind,revision=item["revision"])
        return receipt

    def event(self,name,data):
        self.store.event(self.job,name,data)

    @property
    def transfer(self):
        if self._transfer is None:
            if self.service.web is None:
                self.service.web=Web()
            self._transfer=Transfer(self.store,self.key,self.root,self.service.web,self.cancel,
                                    self.report,self.event,workers=self.service.connections())
        return self._transfer

    def plan(self,inspect):
        self.report("核对本地归档版本" if self.kind=="ecotox_local" else "核对官方发布版本")
        plan=self.store.plan(self.job,self.row["parent_id"],inspect)
        if self.args.get("source_version") and self.args["source_version"]!=sources.source_version(self.kind,plan):
            raise Fault("source_changed","来源已更新，本次未开始传输，请重新估算。")
        return plan

    def verify_previous(self):
        row=self.store.get("generation",self.args["generation"])
        if row["library"]!=self.key:
            raise Fault("invalid_request")
        component=row["component"]
        current=self.store.current(self.key,component)
        expected=current["id"] if current else None
        if self.args.get("expected")!=expected:
            raise Fault("version_conflict")
        receipt=json.loads(row["receipt"])
        n=assets.recheck(self,component,row["revision"],receipt)
        if self.kind=="verify" and row["id"]!=expected:
            raise Fault("version_conflict","只能在当前使用的版本上执行核验。")
        change=dict(component=component,receipt=receipt,revision=row["revision"],expected=expected)
        text="已切换到选定版本" if self.kind=="rollback" else "文件校验通过"
        return dict(message=f"{text}，核对 {n:,} 项。"),[change]

    def save_hint(self,component):
        if self.kind in ("restore_library","repair_library","migrate_library") or self.library["mode"]=="example" or component.startswith("legacy-") or component in ("base","documents","personal"):
            return
        current=self.store.current(self.key,component)
        if not current:
            return
        meta=current["receipt"]
        # No local usernames, absolute paths, query terms or remote addresses.
        # Hints only locate data. A new computer runs the native reader checks.
        if component=="names":
            path=meta["binding"]
        elif component=="bioassay":
            path=Path(meta["proof"]).parents[1].as_posix()
        elif component=="ecotox":
            path=Path(meta["database"]).parent.as_posix()
        elif component=="archive":
            path=meta["path"]
        else:
            path=meta["folder"]
        hint=dict(format=1,component=component,relative=path)
        atomic(self.private/"selection"/(component+".json"),pack(hint).encode())

    def hint(self,component):
        file=safe(self.private/"selection"/(component+".json"))
        if not file.exists():
            return None
        h=read_object(file,16384)
        if h.get("format")!=1 or h.get("component")!=component:
            raise Fault("source_invalid","资料位置提示无效。")
        return assets.member(self.root,h["relative"])

    def read_names_hint(self,bp):
        rel=assets.relative(self.root,bp)
        if re.fullmatch(r"current-pubchem-synonyms/[a-f0-9]{32}/query/synonym-binding\.json",rel):
            return assets.names_receipt(self,bp)
        found=re.fullmatch(r"\.fish-v2/indexes/(local|public)/([a-f0-9]{64})/[a-f0-9]{32}/synonym-binding\.json",rel)
        if not found:
            raise Fault("source_invalid","同义词索引位置未通过检查。")
        return assets.names_receipt(self,bp,source_sha=found[2])

    def audit(self,*,check_documents=True):
        notes=[]
        changes=[]
        def examine(name,fn):
            self.cancel()
            try:
                change=fn()
            except Exception as ex:
                err=classify(ex)
                if err.code in ("cancelled","interrupted","damaged_state","internal","space"):
                    raise
                notes.append(dict(component=name,error=err.public(local=True)))
            else:
                if change:
                    changes.append(change)
                    info=change["receipt"]
                    notes.append(dict(component=name,label=info["label"],
                                      partial=info.get("count",0)<info.get("required",0)))
                elif name!="archive":
                    # Only a discovery with no binding, hint or matching source
                    # may return None. A missing registered file is an error.
                    notes.append(dict(component=name,label="尚未接入",optional=True))

        def single(folders,pattern):
            result=[]
            for folder in folders:
                if safe(folder).is_dir():
                    result.extend(p for p in folder.iterdir() if re.fullmatch(pattern,p.name) and safe(p).is_dir())
            if len(result)>1:
                raise Fault("version_conflict","找到多个版本，请保留当前接入并在版本页选择。")
            return result[0] if result else None

        for component in ("base","names","documents",*sources.FOLDERS):
            self.report("检查资料库",label=component)
            current=self.store.current(self.key,component)
            if current:
                def check():
                    assets.recheck(self,component,current["revision"],current["receipt"],force=False)
                    info=current["receipt"]
                    if (component=="base" and info.get("count",0)<400 and
                            not info.get("example") and info.get("database","").split("/")[0] in
                            ("base-data","public-base-data","prepared-materials","data")):
                        more=assets.base(self)
                        if set(info["files"])<set(more["receipt"]["files"]):
                            return more
                    return dict(component=component,revision=current["revision"],receipt=current["receipt"],
                                expected=current["id"])
                examine(component,check)
            elif component=="base":
                examine(component,lambda:assets.base(self,optional=True))
            elif component=="names":
                def legacy_names():
                    bp=self.hint("names")
                    if bp:
                        return self.read_names_hint(bp)
                    d=single([self.root/"current-pubchem-synonyms"],"[a-f0-9]{32}")
                    return assets.names_receipt(self,d/"query"/assets.BINDING) if d else None
                examine(component,legacy_names)
            elif component=="documents":
                # A checklist alone is not consent to scan and bind personal
                # materials during a later batch of public downloads.
                if (check_documents and not self.owner and safe(self.private/"documents").is_dir()
                        and safe(self.private/"catalog/sources/material_catalog.json").is_file()):
                    examine(component,lambda:assets.documents(self,registered_only=True))
                else:
                    notes.append(dict(component=component,label="需单独确认导入",optional=True))
            else:
                sub=sources.FOLDERS[component]
                def legacy():
                    d=self.hint(component) or single([self.root/sub,self.private/"versions"/sub],"[a-f0-9]{64}")
                    if not d:
                        return None
                    if d.parent.name!=sub or not re.fullmatch("[a-f0-9]{64}",d.name):
                        raise Fault("source_invalid")
                    return sources.index_receipt(self,d,component)
                examine(component,legacy)
        for c in COMPONENTS:
            if c!="archive" and not c.startswith("legacy-"):
                continue
            row=self.store.current(self.key,c)
            if row:
                def prior():
                    assets.recheck(self,c,row["revision"],row["receipt"],force=False)
                    return dict(component=c,revision=row["revision"],receipt=row["receipt"],expected=row["id"])
                examine(c,prior)
        personal=self.store.current(self.key,"personal")
        if personal:
            def personal_check():
                assets.recheck(self,"personal",personal["revision"],personal["receipt"],force=False)
                return dict(component="personal",revision=personal["revision"],receipt=personal["receipt"],
                            expected=personal["id"])
            examine("personal",personal_check)
        def archive_hint():
            path=self.hint("archive")
            if not path:
                return None
            if not re.fullmatch(r"\.fish-v2/archives/[a-f0-9]{64}/source\.bin",assets.relative(self.root,path)):
                raise Fault("source_invalid")
            got=assets.verify(self,path,path.parent.name)
            return assets.generation(self,"archive",{path:got},label="已校验的资料文件 · 尚未建库",
                                     count=1,path=assets.relative(self.root,path))
        if not any(c["component"]=="archive" for c in notes):
            examine("archive",archive_hint)
        issues=sum(1 for c in notes if c.get("error") or c.get("partial"))
        empty=not changes and not issues
        if empty:
            message="当前还没有可核对的资料。可在资料库按需获取或接入已有资料。"
        else:
            attention=f"其中 {issues} 类需处理。" if issues else ""
            checked=sum(1 for c in notes if not c.get("optional"))
            message=f"已检查 {checked} 类资料。{attention}未执行整库验收。"
        return dict(message=message,issues=issues,empty=empty,checked=notes,complete_library=False),changes

    def work(self):
        if self.kind in ("verify","rollback"):
            return self.verify_previous()
        if self.kind=="verify_library":
            from receiver_v2 import verify_library
            return verify_library(self),[]
        if self.kind=="audit":
            return self.audit()
        if self.kind in PUBLIC and self.args.get("reuse_generation"):
            component="names" if self.kind=="names_online" else self.kind
            row=self.store.current(self.key,component)
            if not row or row["id"]!=self.args["reuse_generation"]:
                raise Fault("version_conflict","待复用的版本已切换，请重新估算。")
            n=assets.recheck(self,component,row["revision"],row["receipt"],force=False)
            return self.ready(row,f"已核对并复用本版 {n:,} 个文件，无需重新下载。",reused=True),[]
        if self.kind in PUBLIC and self.args.get("only_missing"):
            component="names" if self.kind=="names_online" else self.kind
            row=self.store.current(self.key,component)
            if row and row["receipt"].get("count",0)>=row["receipt"].get("required",0):
                assets.recheck(self,component,row["revision"],row["receipt"],force=False)
                return self.ready(row,"检查时已找到并核验此来源，已复用现有版本。",reused=True),[]
        if self.kind=="export_library":
            from exports_v2 import run
            return run(self)
        if self.kind=="example":
            return dict(message="示例库可用，仅供熟悉操作。"),assets.example(self)
        if self.library["mode"]=="example":
            raise Fault("no_library","请先创建或选择正式资料库。")
        if self.kind=="catalog_zip":
            from media_v2 import import_catalog
            return import_catalog(self)
        if self.kind=="base_media":
            from media_v2 import recover
            return recover(self)
        if self.kind in ("restore_library","repair_library"):
            from restore_v2 import restore
            return restore(self)
        if self.kind=="migrate_library":
            from migration_v2 import run
            return run(self)
        if self.kind=="adopt_legacy":
            from legacy_v2 import adopt
            return adopt(self)
        if self.kind=="personal_embed":
            from semantic_v2 import build
            return build(self)
        if self.kind in ("personal_index","personal_restore","personal_import"):
            from documents_v2 import build
            return build(self)
        if self.kind in ("names_local","names_online"):
            change=assets.names(self,self.kind=="names_online")
        elif self.kind=="base":
            change=assets.base(self)
        elif self.kind=="documents":
            change=assets.documents(self)
        elif self.kind=="ecotox_local":
            change=sources.frozen_source(self,"ecotox")
        elif self.kind in sources.FOLDERS:
            change=sources.frozen_source(self,self.kind)
        elif self.kind=="archive":
            change=sources.archive(self)
        else:
            raise Fault("unsupported")
        return self.ready(change,change["receipt"]["label"]),[change]


class LibraryService:
    def __init__(self,home):
        self.session=uid()
        self.home=safe(home)
        self.home.mkdir(parents=True,exist_ok=True)
        self.lock=lease(self.home/".service.lock")
        self.lock.__enter__()
        try:
            self.store=Store(self.home/"manager")
        except BaseException:
            self.lock.__exit__(None,None,None)
            raise
        self.web=None
        self.stopping=threading.Event()
        self.wake=threading.Event()
        self.control=threading.RLock()
        self.count_lock=threading.Lock()
        self.page_counts={}
        self.probing=threading.Lock()
        self.active=None
        self.failure=None
        self.waiting_for_store=False
        self.post_commit=None
        self.worker=threading.Thread(target=self._loop,daemon=True,name="Desktop2")
        self.worker.start()

    def close(self):
        self.stopping.set()
        self.wake.set()
        self.worker.join(timeout=6)
        if not self.worker.is_alive():
            self.lock.__exit__(None,None,None)

    def _loop(self):
        while not self.stopping.is_set():
            self.wake.wait()
            self.wake.clear()
            while not self.stopping.is_set():
                try:
                    with self.control:
                        try:
                            row=self.store.claim()
                        except sqlite3.OperationalError as exc:
                            if classify(exc).code!="busy":
                                raise
                            self.waiting_for_store=True
                            row=None
                        else:
                            self.waiting_for_store=False
                        if self.waiting_for_store:
                            # Let status and stop operations through while an
                            # external writer holds the management database.
                            self.wake.set()
                            break
                        if row is None:
                            break
                        cancel=threading.Event()
                        self.active=(row["id"],cancel)
                    self._run(row,cancel)
                except Exception as exc:
                    self.failure=classify(exc).public(local=True)
                    return
                finally:
                    with self.control:
                        self.active=None
            if self.waiting_for_store:
                self.stopping.wait(0.25)

    def _finish(self,*args,**kwargs):
        # Retry only rolled-back SQLite transactions. Never repeat a network
        # transfer, export, extraction or migration to recover a write lock.
        for attempt in range(3):
            try:
                return self.store.finish(*args,**kwargs)
            except sqlite3.OperationalError as exc:
                if attempt==2 or classify(exc).code!="busy":
                    raise
                time.sleep(0.1*(attempt+1))

    def _run(self,row,cancel):
        job=row["id"]
        committed=False
        try:
            ctx=Context(self,row,cancel)
            # The UI must not show completion until the library lease has
            # closed, including any optional hint written after activation.
            with ExitStack() as publishing, lease(ctx.root/".fish-intake.lock"):
                scoped(self,ctx.library)
                ctx.cancel()
                ctx.holds=publishing
                ctx.migration=None
                if ctx.kind in ("migrate_library","adopt_legacy","base_media","restore_library","repair_library","export_library","audit","base","verify","rollback"):
                    with self.store.digest_batch():
                        receipt,changes=ctx.work()
                else:
                    receipt,changes=ctx.work()
                publishing.enter_context(self.control)
                ctx.cancel()
                scoped(self,ctx.library)
                final=self._finish(job,"complete",receipt,changes=changes,migration=ctx.migration)
                committed=True
                # SQLite selected the generation atomically. An optional copy
                # hint can never turn a successful commit into a second finish.
                if final=="complete":
                    for change in changes:
                        try:
                            ctx.save_hint(change["component"])
                        except Exception as exc:
                            self.store.event(job,"hint_skipped",dict(code=classify(exc).code))
        except Exception as ex:
            err=classify(ex)
            if committed:
                # A failed secondary write or lease close cannot roll back
                # the already committed generation or finish the job twice.
                self.post_commit=(job,err.code)
                return
            status=("blocked" if err.code in BLOCKED else err.code if err.code in (
                    "cancelled","interrupted") else "failed")
            self._finish(job,status,error=err)

    def connect(self,kind,location="",owner="",request_id=None):
        if kind=="example":
            folder=safe(self.home/"sample")
            folder.mkdir(exist_ok=True)
            root=new_root(folder,sample=True)
            key=self.store.connect(root,"example",stamp=library_stamp(root,create=True))
            job=self.enqueue(key,"example",{},request_id or uid())
            return dict(library=key,job=job)
        if kind not in ("new","attach") or not isinstance(location,str):
            raise Fault("invalid_request")
        loc=safe(location.strip())
        if not loc.is_dir():
            raise Fault("missing","请选择本机已存在的文件夹。")
        if loc.is_relative_to(self.home) or loc.is_relative_to(APP_ROOT):
            raise Fault("unsafe_path","请选择独立于程序和管理记录的资料目录。")
        if any(recognized(p) for p in loc.parents if p!=p.parent):
            raise Fault("unsafe_path","请直接选择资料库，避免嵌套创建。")
        if kind=="new":
            if recognized(loc) or safe(loc/LEAF).exists():
                raise Fault("version_conflict","资料库已存在，请改用「接入旧库」。")
            root=new_root(loc)
        else:
            root=loc if recognized(loc) else safe(loc/LEAF)
            if not recognized(root) or read_object(root/MARKER).get("example"):
                raise Fault("no_library","请选择带有 .fish-intake.json 的原资料库或它的上级目录。")
        bundle=safe(owner.strip()) if owner else None
        if bundle and not safe(bundle/"software/app").is_dir():
            raise Fault("missing","请选择已解压的旧版 FishToxicology 软件目录。")
        if not bundle:
            for p in (root.parent,root.parent/"FishToxicology"):
                if safe(p/"software/app/reader-files.json.gz").is_file():
                    bundle=p
                    break
        key=self.store.connect(root,"created" if kind=="new" else "attached",owner=bundle,
                               stamp=library_stamp(root,create=True))
        notice=None
        if bundle:
            try:
                self.store.import_legacy(key,bundle)
            except Exception as ex:
                notice=classify(ex).public(local=True)
        job=self.enqueue(key,"audit",{},request_id or uid()) if kind=="attach" else None
        return dict(library=key,job=job,notice=notice)

    def connections(self):
        with self.store.connection() as con:
            row=con.execute("SELECT value FROM settings WHERE key='connections'").fetchone()
        return int(row[0]) if row else 4

    def configure(self,limit):
        if type(limit) is not int or not 1<=limit<=4:
            raise Fault("invalid_request")
        with self.store.connection(write=True) as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES('connections',?)",(str(limit),))

    def estimate(self,key,kind):
        if not key or key!=self.store.selected() or kind not in PUBLIC:
            raise Fault("invalid_request")
        item=self.store.get("library",key)
        if item["mode"]=="example":
            raise Fault("invalid_request")
        scoped(self,item)
        if not self.probing.acquire(blocking=False):
            raise Fault("busy","正在读取一份公开清单，请稍后再查。")
        try:
            next_check=0.
            def cancel(*,force=False):
                nonlocal next_check
                if self.stopping.is_set():
                    raise Fault("interrupted")
                now=time.monotonic()
                if force or now>=next_check:
                    if key!=self.store.selected():
                        raise Fault("version_conflict")
                    next_check=now+0.15
            component="names" if kind=="names_online" else kind
            result=sources.estimate(kind,cancel,root=scoped(self,item),
                                    current=self.store.current(key,component),store=self.store)
            cancel(force=True)
            volume=scoped(self,item)
            result["free"]=shutil.disk_usage(volume).free
            result["volume"]=str(volume.stat().st_dev)
            result["checked"]=tick()
            return result
        finally:
            self.probing.release()

    def enqueue(self,key,kind,args,request_id):
        if self.failure:
            raise Fault("damaged_state","任务服务已停止，请先备份记录。")
        if not key or key!=self.store.selected():
            raise Fault("version_conflict","资料库已切换，请刷新。")
        record=self.store.get("library",key)
        scoped(self,record)
        if (kind=="example" and record["mode"]!="example") or (
                record["mode"]=="example" and kind not in ("example","verify","rollback","audit","export_library")):
            raise Fault("invalid_request","示例与个人资料必须分开管理。")
        fields={"catalog_zip":{"path"},"base_media":{"owner","path"},"restore_library":{"path","token","sha256"},
                "repair_library":{"path","token","sha256"},"migrate_library":{"path","token","quote"},
                "adopt_legacy":{"path","owner","groups","max_copy"},
                "export_library":{"token","scope","format","query","tables"},
                "personal_import":{"paths"},"personal_restore":{"path"},"personal_index":{"generation"},
                "personal_embed":{"generation","port","model","local_consent"},
                "ecotox_local":{"path","sha256"},"names_local":{"path"},"verify":{"generation","expected"},"rollback":{"generation","expected"},
                "archive":{"urls","sha256"}}
        if kind in ("restore_library","repair_library") and isinstance(args,dict) and "review" in args:
            fields[kind].add("review")
        if kind in PUBLIC and args:
            validate_quote(args)
        elif not isinstance(args,dict) or set(args)!=fields.get(kind,set()):
            raise Fault("invalid_request")
        if kind=="personal_import":
            from documents_v2 import FORMATS
            paths=args["paths"]
            if not isinstance(paths,list) or not 1<=len(paths)<=64 or not all(isinstance(p,str) for p in paths):
                raise Fault("invalid_request","请选择 1 至 64 份文档。")
            for p in paths:
                if safe(p,file=True).suffix.lower().lstrip(".") not in FORMATS:
                    raise Fault("document","不支持此文档格式。")
        if kind in ("personal_embed","personal_index") and not args.get("generation"):
            raise Fault("version_conflict")
        if kind in ("names_local","ecotox_local","personal_restore","catalog_zip"):
            safe(args["path"],file=True)
        if kind=="export_library" and isinstance(args["query"],dict):
            from exports_v2 import backup_id,check_backup,destination,output_name
            query=args["query"]
            output_name(args["format"],query,False,"preview")
            if query.get("backup_folder"):
                from catalogue_v2 import Snapshot
                folder=destination(Snapshot(self,key,args["token"]),args)
                if "backup_id" in query:
                    check_backup(folder,query["backup_id"])
                else:
                    # Non-interactive callers may enqueue without opening the
                    # preview. Pin the directory now, before the worker runs.
                    args=dict(args,query=dict(query,backup_id=backup_id(folder)))
        if kind in ("restore_library","repair_library") and "review" in args:
            from restore_v2 import confirm_review
            from store_v2 import identity
            confirm_review(key,args,identity(args["path"]))
        if kind=="migrate_library" and (not all(isinstance(x,str) for x in args.values()) or
                not re.fullmatch("[0-9a-f]{64}",args["quote"]) or not 1<=len(args["path"])<=2048):
            raise Fault("invalid_request")
        if kind in ("export_library","restore_library","repair_library","migrate_library"):
            from catalogue_v2 import stamp
            if args["token"]!=stamp(self,key)[0]:
                raise Fault("version_conflict")
        job=self.store.enqueue(key,kind,args,request_id)
        self.wake.set()
        return job

    def queue_sources(self,key,kinds,request,quotes=None):
        if self.failure:
            raise Fault("damaged_state")
        if (not key or key!=self.store.selected() or not isinstance(kinds,list) or not kinds
                or len(kinds)>len(PUBLIC) or any(not isinstance(k,str) or k not in PUBLIC for k in kinds)
                or len(set(kinds))!=len(kinds) or not isinstance(request,str)
                or not re.fullmatch(r"[a-f0-9-]{32,36}",request)):
            raise Fault("invalid_request","请确认资料库并选择公开来源。")
        record=self.store.get("library",key)
        scoped(self,record)
        if record["mode"]=="example":
            raise Fault("invalid_request","示例库不能接入下载资料。")
        if quotes is not None:
            if not isinstance(quotes,dict) or set(quotes)!=set(kinds):
                raise Fault("invalid_request")
            for quote in quotes.values():
                validate_quote(quote)
        queue=["audit"]+[k for k in ("names_online","ecotox","pathways","bioassay","pubchem") if k in kinds]
        with self.store.connection(write=True) as db:
            if not db.execute("SELECT 1 FROM settings WHERE key='selected' AND value=?",(key,)).fetchone():
                raise Fault("version_conflict")
            prior=db.execute("""SELECT id,kind,source FROM job WHERE library=?
                             AND json_extract(source,'$.batch')=? AND parent_id IS NULL ORDER BY rowid""",
                             (key,request)).fetchall()
            if prior:
                if [r["kind"] for r in prior]!=queue:
                    raise Fault("version_conflict")
                for row in prior:
                    pinned=json.loads(row["source"])
                    quote={k:v for k,v in pinned.items() if k not in ("batch","only_missing")}
                    if quote!=(quotes or {}).get(row["kind"],{}):
                        raise Fault("version_conflict","同一批任务的来源版本发生变化，请重新估算。")
                return [r["id"] for r in prior]
            active={r[0] for r in db.execute("SELECT component FROM current WHERE library=?",(key,))}
            result=[]
            for kind in queue:
                if db.execute("""SELECT 1 FROM job WHERE library=? AND kind=?
                              AND status IN ('queued','running','cancelling')""",(key,kind)).fetchone():
                    raise Fault("busy","已有同类任务正在处理，请在任务记录中查看。")
                component="names" if kind=="names_online" else kind
                data=dict(batch=request,only_missing=component not in active,**(quotes or {}).get(kind,{}))
                result.append(self.store.enqueue(key,kind,data,request+"-"+kind,transaction=db))
        self.wake.set()
        return result

    def cancel_batch(self,key,batch):
        if not batch or not key or key!=self.store.selected():
            raise Fault("version_conflict")
        with self.control:
            with self.store.connection(write=True) as db:
                ids=[r[0] for r in db.execute("""SELECT id FROM job WHERE library=?
                      AND json_extract(source,'$.batch')=? AND status IN ('queued','running','cancelling')""",(key,batch))]
                for job in ids:
                    self.store.cancel(job,key,transaction=db)
            if self.active and self.active[0] in ids:
                self.active[1].set()
        return len(ids)

    def retry(self,key,job,request_id):
        if self.failure:
            raise Fault("damaged_state","任务服务已停止，请先备份记录。")
        if key!=self.store.selected() or self.store.get("job",job)["library"]!=key:
            raise Fault("version_conflict")
        scoped(self,self.store.get("library",key))
        new=self.store.retry(job,request_id)
        self.wake.set()
        return new

    def cancel(self,job,key=None):
        with self.control:
            status=self.store.cancel(job,key if key is not None else self.store.selected())
            if self.active and self.active[0]==job:
                self.active[1].set()
        return status

    def state(self,offset=0,history=None):
        with self.control:
            key=self.store.selected()
            jobs=self.store.jobs(key,offset)
            for item in jobs["items"]:
                if self.waiting_for_store and item["status"]=="queued":
                    item["stage"]="管理记录被占用，等待后自动继续"
                if self.post_commit and self.post_commit[0]==item["id"]:
                    item["post_commit"]=self.post_commit[1]
        result=dict(version=VERSION,library=key,libraries=self.store.libraries(),
                    jobs=jobs,versions=self.store.versions(key) if key else [],
                    home=str(self.home),installation=str(APP_ROOT),connections=self.connections(),cache=self.store.count_cache(),
                    unavailable=LIMITATIONS,health=self.failure,space=None,online=False,documents=[])
        if key:
            if history is not None:
                if not isinstance(history,dict) or set(history)-{"offset","term","component"}:
                    raise Fault("invalid_request")
                result["history"]=self.store.version_page(key,**history)
            item=self.store.get("library",key)
            result["owner"]=item.get("owner")
            try:
                root=scoped(self,item)
                disk=shutil.disk_usage(root)
                result.update(online=True,space=dict(free=disk.free,total=disk.total,volume=str(root.stat().st_dev)))
                result["checklists"]=all(assets.member(root,".fish-v2/catalog/"+name).is_file()
                    for name in ("reader-files.json.gz","sources/material_catalog.json"))
                personal=self.store.current(key,"personal")
                if personal:
                    result["semantic"]=personal["receipt"].get("semantic")
                doc=self.store.current(key,"documents")
                if doc:
                    result["documents"]=[{k:v for k,v in d.items() if k in ("id","kind","name")}
                                         for d in doc["receipt"]["items"]]
            except Exception as ex:
                result["location_error"]=classify(ex).public(local=True)
        return result

    def summary(self):
        # Explicit allowlist. Never export provider URLs, paths, queries, raw
        # events, error detail, workstation identifiers, filenames or row data.
        key=self.store.selected()
        data=self.store.jobs(key,limit=50)
        count={}
        jobs=[]
        for item in data["items"]:
            code=(item["error"] or {}).get("code")
            status=item["status"] if item["status"] in STATES else "unknown"
            count[status]=count.get(status,0)+1
            jobs.append(dict(kind=item["kind"] if item["kind"] in KINDS else "unknown",
                             status=status,error=code if isinstance(code,str) and code in MESSAGES else None,
                             elapsed_ms=max(0,item["updated"]-item["created"])))
        return dict(version=VERSION,example=bool(key and self.store.get("library",key)["mode"]=="example"),
                    recent=count,total_tasks=data["total"],tasks=jobs,
                    active_components=[r["component"] for r in self.store.versions(key) if r["active"] and r["component"] in COMPONENTS],
                    full_library_accepted=False)
