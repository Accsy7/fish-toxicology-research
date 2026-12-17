"""Portable TaskEngine integration for verified library materials."""
import collections
import concurrent.futures
import contextlib
import hashlib
import importlib
import json
import os
import pathlib
import re
import shutil
import time
import uuid
from urllib.parse import quote, urlsplit, parse_qs

from data_preparation import Cancelled, TaskError, _safe

APP = pathlib.Path(__file__).resolve().parent
GROUPS = {"base": "基础发行介质", "sources": "原始文献及官方资料", "inputs": "组件、分子及同义词输入", "binding":"资料登记与查询"}
EPA_SHA = "f5a125e036b5978140f4e4c413f2a8439789778ea01cee00d1d63bb2d4d567da"
OWNER = "fish-whole-library-intake-v1"
RESERVE = 15 * 1024**3
MEDIA_BYTES = 213552651816
PUBLIC_COMPONENTS = {
    "pathways": ("Reactome 与 GOA", "current_pathways"),
    "synonyms": ("PubChem 同义词", "current_synonyms"),
    "ecotox": ("ECOTOX 鱼类毒性数据", "public_ecotox"),
    "bioassay": ("PubChem 生物活性", "components.current_bioassay"),
    "pubchem": ("PubChem 分子结构", "components.current_pubchem_sdf"),
}


def public_components(scope):
    if scope=="public":
        return list(PUBLIC_COMPONENTS)
    if scope=="synonyms-local":
        return ["synonyms"]
    return [scope] if scope in PUBLIC_COMPONENTS else []


def public_documents():
    from sources import material_sources
    return [r for r in material_sources.catalog()["objects"] if r["kind"] in ("pdf","html","xml")
            and not r.get("blocked_reason") and not r.get("optional") and r.get("required",True)]


def public_source_plan(component):
    module=importlib.import_module(PUBLIC_COMPONENTS[component][1])
    if component=="pubchem":
        return module.preview()
    return module.inspect(lambda:None)


def install_public_components(components,home,target,cancel,emit,plans,context):
    for component in components:
        cancel()
        label, name=PUBLIC_COMPONENTS[component]
        emit(dict(phase="正在安装"+label,object=label))
        try:
            plan=plans[component]
            if plan.get("preflight_error"):
                raise ValueError(plan["preflight_error"])
            module=importlib.import_module(name)
            if component=="pubchem":
                from current_sdf_reader import activate
                snapshot=module.inspect(cancel,emit)
                if snapshot["listing_id"]!=plan["listing_id"]:
                    raise ValueError("PubChem 在来源检查后更新了目录，请重新检查后开始。")
                context["pubchem_snapshot_id"]=snapshot["snapshot_id"]
                rows=module.run(target,cancel,emit,snapshot=snapshot)
                cancel()
                activate(home,target,rows)
                yield from rows
            elif component=="ecotox":
                yield module.install(home,target,cancel,emit,release=plan)
            else:
                yield module.install(home,target,cancel,emit,plan=plan)
        except Cancelled:
            raise
        except Exception as exc:
            message=str(exc).strip() or type(exc).__name__
            lines=message.splitlines()
            cause=next((line.strip() for line in reversed(lines)
                        if re.search(r"(?:Error|Exception):",line)),lines[-1])
            yield {"id":"current-"+component+"-failure","label":label,"status":"failed",
                   "reason":cause,"diagnostic":message}


def personal_media(source):
    if source is None:
        return False
    marker=_safe(source/"fish-personal-media.json")
    if not marker.is_file() or marker.stat().st_size>65536:
        return False
    try:
        value=json.loads(marker.read_bytes())
    except (OSError,ValueError):
        return False
    return isinstance(value,dict) and value.get("schema")=="fish-toxicology.personal-library-media.v1"


def all_groups_registered(rows):
    from portable_material_bindings import LABELS
    known={r.get("scope") for r in rows if r.get("group")=="binding" and r.get("status")=="verified" and r.get("binding_saved")}
    return set(LABELS).issubset(known)


def atomic_json(path, value):
    path = _safe(path)
    temp = _safe(path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp"))
    with temp.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    deadline = time.monotonic() + 3
    while True:
        try:
            os.replace(temp, path)
            return
        except OSError as exc:
            if getattr(exc,"winerror",None) not in (5,32,33) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def closest(path):
    while not path.exists():
        if path.parent==path:
            raise ValueError("目标盘未挂载，请连接目标存储或重新选择目录")
        path = path.parent
    return path


def recognized_library(target):
    try:
        marker=_safe(target/".fish-intake.json",False)
        return (marker.is_file() and marker.stat().st_size<=65536 and
                json.loads(marker.read_bytes()).get("schema")==OWNER)
    except (OSError, ValueError, AttributeError, TaskError):
        return False


@contextlib.contextmanager
def own_target(target, existing_only=False):
    import msvcrt
    if existing_only and not recognized_library(target):
        raise ValueError("没有找到已安装的资料库，请重新选择。")
    if not existing_only:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.mkdir()
        except FileExistsError:
            if not recognized_library(target):
                raise ValueError("目标子目录已有其他内容，请换一个接收目录。")
        else:
            atomic_json(target / ".fish-intake.json", {"schema": OWNER})
    lock = _safe(target / ".fish-intake.lock")
    with lock.open("a+b") as stream:
        if stream.seek(0,2)==0:
            stream.write(b"1")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("另一个实例正在使用同一个接收目录。") from exc
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def compact(row, group):
    allowed = ("id","label","status","reason","diagnostic","path","receipt","material","scope","restart_required",
            "bytes","sha256","method","document_kind","source_page","required","binding_saved","binding_changed","optional","acquisition","route","whole_library_ready","query_acceptance","files","missing_count")
    result = {k:row[k] for k in allowed if k in row and isinstance(row[k], (str,int,bool,type(None)))}
    if not result.get("id") or not result.get("status"):
        raise ValueError("组件回执缺少对象标识或实际状态")
    result["group"] = group
    result["label"] = str(result.get("label") or result["id"])
    result["reason"] = str(result.get("reason") or "")
    return result


def summary(rows):
    return [{"group":g,"label":title,
             "counts":dict(collections.Counter(r["status"] for r in rows if r["group"]==g)),
             "reasons":list(dict.fromkeys(r["reason"][:450] for r in rows if r["group"]==g and r["status"] in ("blocked","failed") and r.get("reason")))[:3]}
            for g,title in GROUPS.items()]


class WholeLibrary:
    def __init__(self, home, components):
        self.home = home
        self.components = components
        self.context = components.context
        self.history = home / "runtime" / "whole-library-reports"

    def activate_reactome(self, root, cancel, emit):
        root=_safe(root,False)
        prep=self.components.settings().get("preparation",{})
        instance_id=prep.get("bindings",{}).get("reactome-goa")
        inst=prep.get("instances",{}).get(instance_id,{})
        live=self.components.controller.snapshot()
        proof=live.get("active_receipt") or {}
        if (live.get("ready") and proof.get("verified") and inst.get("root") and
                pathlib.Path(inst["root"])==root and proof.get("binding_instances",{}).get("reactome-goa")==instance_id and
                proof.get("source_generation")==live.get("active_generation") and
                {"reactome_directory","goa"}.issubset(proof.get("verified_profiles",[]))):
            return {"status":"complete","actual_reader_verified":True,"active_receipt":proof,"reused":True}
        spec=self.components.inspect({"action":"register-existing-built-directory","group_id":"reactome-goa",
                    "version_id":"reactome-goa-20261027","source":{"kind":"existing-built-directory","path":str(root)},
                    "binding_effect":"activate-for-workspace"})
        if not spec["ready"]:
            raise ValueError("Reactome/GOA 预检未通过："+str(spec["preview"]["blockers"])[:500])
        spec["_job_id"]=spec["job_id"]=uuid.uuid4().hex
        result=self.components.run(spec,cancel,emit)
        if not result.get("actual_reader_verified"):
            raise ValueError("Reactome/GOA 尚未取得实际查询读取回执")
        return result

    def capabilities(self):
        import local_library_discovery as discovery
        installed={"current_"+key+"_installed":discovery.component_active(self.home,key)
                   for key in PUBLIC_COMPONENTS if key!="synonyms"}
        pin=discovery.selected_pin(self.home)
        installed["current_synonyms_installed"]=bool(pin)
        installed["synonyms_directory"]=str(pathlib.Path(pin['binding']).parents[3]) if pin else None
        libraries=[str(root) for root in discovery.libraries(self.home)]
        return {"implemented":True,"enabled":True,"supported_actions":["obtain"],"groups":GROUPS,**installed,
                "bundled_documents":(APP/"recipient-materials").is_dir(),
                "nearby_libraries":libraries[:32],
                "discovery":discovery.optional(self.home/"runtime/library-discovery.json"),
                "default_target":str(self.home),"default_library_path":str(self.home/"FishToxicology-Library")}

    def paths(self, request):
        if (set(request)-{"target","source_dir","allow_network","action","scope","kegg_personal_access","existing_library"} or request.get("action","obtain")!="obtain"
                or request.get("scope","whole") not in ("base","whole","public","documents","synonyms-local",*PUBLIC_COMPONENTS)):
            raise TaskError(400, "invalid_request", "整库任务参数不适用")
        parent = _safe(request.get("target", self.home))
        existing=request.get("existing_library",False)
        if type(existing) is not bool or (existing and request.get("scope")!="documents"):
            raise TaskError(400,"invalid_request","资料库选择仅适用于文献补装。")
        # A marked library may have been renamed on the recipient's computer.
        target = parent if recognized_library(parent) or parent.name.casefold()=="fishtoxicology-library" else _safe(parent / "FishToxicology-Library")
        parent = target.parent
        if target==parent or any(p.name.casefold()=="fishtoxicology-library" or recognized_library(p)
                                 for p in target.parents):
            raise TaskError(400,"nested_library","请选择资料库本身或它的上级目录，不能在资料库内新建第二份。")
        if existing and not recognized_library(target):
            raise TaskError(400,"invalid_target","这里没有找到已安装的资料库。请选择 FishToxicology-Library 文件夹。")
        if (parent != self.home and parent.is_relative_to(self.home)) or self.home.is_relative_to(target):
            raise TaskError(400, "protected_target", "请选择项目默认位置或软件外的资料目录。")
        if parent.exists() and not parent.is_dir():
            raise TaskError(400, "invalid_target", "目标必须是文件夹")
        source = _safe(request["source_dir"],False) if request.get("source_dir") else None
        if source and (not source.is_dir() or source.is_relative_to(target) or target.is_relative_to(source)):
            raise TaskError(400, "invalid_source", "请选择与接收子目录互不包含的原件或发行介质目录")
        online=request.get("allow_network", True)
        if type(online) is not bool:
            raise TaskError(400, "invalid_request", "联网选项无效")
        scope=request.get("scope")
        if scope=="synonyms-local":
            if source:
                raise TaskError(400,"invalid_source","请选择上次安装使用的资料位置。")
            online=False
        elif scope=="documents":
            if not online and not source and not (APP/"recipient-materials").is_dir():
                raise TaskError(400,"invalid_request","离线补装文献时请选择已有原件目录。")
        elif public_components(scope) and (not online or (source and scope!="public")):
            raise TaskError(400,"invalid_request","当前版资料安装需要联网并使用官方来源。")
        kegg = request.get("kegg_personal_access", False)
        if type(kegg) is not bool or (kegg and (not online or request.get("scope")=="base")):
            raise TaskError(400, "invalid_request", "KEGG 本人访问仅适用于联网安装全量库。")
        return target, source, online

    def sources(self,target,source,online,run,cancel,emit,objects=None):
        from sources import material_sources
        folders=[APP/"recipient-materials"] if (APP/"recipient-materials").is_dir() else []
        if source:
            folders.append(source)
        roots=material_sources.index_local(folders,cancel)
        for o in material_sources.catalog()["objects"] if objects is None else objects:
            cancel()
            ident=o["id"]
            common={"id":ident,"label":o.get("label",ident),"bytes":o.get("bytes"),"sha256":o.get("sha256")}
            for url in o.get("urls",[]):
                docket=re.fullmatch(r"https://downloads\.regulations\.gov/(EPA-HQ-[A-Z]+-[0-9]{4}-[0-9]{4}-[0-9]{4})/content\.pdf",url)
                if docket:
                    common["source_page"]="https://www.regulations.gov/document/"+docket[1]
                    break
            if o.get("optional") or o.get("required") is False:
                yield {**common,"status":"optional","required":False,"reason":"个人或示例材料，默认安装跳过"}
                continue
            if o.get("blocked_reason"):
                yield {**common,"status":"excluded","required":False,"reason":o["blocked_reason"]}
                continue
            if not run:
                dest=material_sources.installed_path(target,o)
                if dest.is_file():
                    with material_sources.D.protected(dest) as stream:
                        intact=material_sources.verify(stream,o,cancel)
                    yield {**common,"status":"verified" if intact else "failed","path":str(dest),
                           "reason":"已复核落盘文件" if intact else "落盘文件与冻结原件不符"}
                    continue
                if o["bytes"] in roots:
                    state, reason="available","可从本地原件核对"
                elif o.get("urls") and online:
                    state, reason="available","可按固定 SHA 从登记来源核验取件"
                else:
                    state, reason="blocked","需选择有权使用的原件目录或启用可用官方来源"
                yield {**common,"status":state,"reason":reason}
                continue
            try:
                got=material_sources.obtain(ident,target,local_roots=roots,
                                            allow_network=online,cancel=cancel,emit=emit)
                status="verified" if got.get("status")=="ready" else "blocked"
                attempts=got.get("attempts") or []
                reason=got.get("reason") or ("已按清单校验文件" if status=="verified" else
                         str(attempts[-1].get("reason") or attempts[-1].get("error") or "缺少匹配原件") if attempts and isinstance(attempts[-1],dict)
                         else "缺少匹配原件或可用固定来源")
                yield {**common, **{k:str(got[k]) for k in ("path","method") if got.get(k)},"status":status,"reason":reason}
            except Cancelled:
                raise
            except Exception as exc:
                yield {**common,"status":"failed","reason":str(exc)[:500]}

    def collect(self, group, target, source, online, run, cancel, emit, previous=(), *, kegg_personal_access=False):
        if group=="sources":
            result=self.sources(target,source,online,run,cancel,emit)
        elif group=="binding":
            import portable_material_bindings as bindings
            result=bindings.run(target,source,cancel,emit,results=previous,activate_rg=lambda p:self.activate_reactome(p,cancel,emit),allow_network=online) if run else bindings.inspect(target,source)
        else:
            mod=importlib.import_module("base_media_install" if group=="base" else "components.frozen_components")
            where=target if group=="base" else target/"component-inputs"
            options={"allow_network":online}
            if group=="inputs":
                options["kegg_personal_access"]=kegg_personal_access
            result=mod.run(where,source,cancel,emit,**options) if run else mod.inspect(where,source,**options)
        yield from result

    def inspect(self, request):
        if request.get("scope")=="repair":
            import library_repair
            return library_repair.inspect(self,request)
        if request.get("scope")=="reconnect":
            import local_library_discovery as discovery
            folder=_safe(request.get("target",""),False)
            known=discovery.is_library(folder) or bool(discovery.installation(folder))
            return {"adapter":"whole-library","action":"obtain","source":{"kind":"existing-library","scope":"reconnect","allow_network":False},
                    "versions":{},"directories":{"target":str(folder)},"revisions":self.context()["revisions"],
                    "binding_effect":"on-restart","ready":known,"space":{},"preview":{"groups":[]},
                    "blockers":[] if known else ["此处未找到已安装的资料库。请选择旧 FishToxicology 或 FishToxicology-Library 文件夹。"]}
        target,source,online=self.paths(request)
        kegg=request.get("kegg_personal_access",False)
        free=shutil.disk_usage(closest(target)).free
        blockers=[]
        if free<RESERVE: blockers.append("目标盘可用空间低于软件的 15 GiB 保留空间")
        direct=request.get("scope") not in ("public","documents") and personal_media(source)
        if direct and not target.exists() and free<MEDIA_BYTES+RESERVE:
            # Missing subsets can still be investigated; reserve only the exact
            # next copy at runtime. A completed carrier needs the stated room.
            space_note="空目录按完整介质的逻辑体积估算，当前空间可能不足；可换盘或仅恢复实际存在的资料。"
        else:
            space_note=""
        marker=target/".fish-intake.json"
        if target.exists() and (not marker.is_file() or json.loads(_safe(marker,False).read_bytes()).get("schema")!=OWNER):
            blockers.append("接收子目录已有其他内容，请换一个目标目录")
        rows=[]
        scope=request.get("scope","whole")
        base_only=scope=="base"
        current_full=scope=="whole" and online and not direct
        current_component=public_components(scope)
        documents=scope in ("public","documents")
        estimate=None
        plans={}
        if current_full:
            from portable_material_bindings import LABELS
            audit=json.loads((APP/"current-reader-audit.json").read_bytes())["groups"]
            if {row["id"] for row in audit}!=set(LABELS):
                raise ValueError("本版公开来源说明与查询组件不对应。")
            gaps=[r for r in audit if not r["full_network_ready"]]
            if gaps:
                blockers.append(f"{len(audit)} 组查询资料中，还有 {len(gaps)} 组缺少完整的公网安装路径。")
                blockers.extend(r["label"]+"："+r["reason"] for r in gaps if r["id"] in ("base","fulltext","toxref"))
        elif current_component or documents:
            estimate=sum(r["bytes"] for r in public_documents()) if documents else 0
            space_note="传输量按当前官方目录估算，索引和临时文件另占空间。"
            if "pubchem" in current_component:
                space_note+="上一版同规模分子属性和定位索引共 13.90 GB，可作为额外磁盘占用的参考。"
            if documents:
                space_note+=("本版随包提供文献原件，安装时逐件校验。" if (APP/"recipient-materials").is_dir()
                             else "部分官方文献来源曾返回 403，可选择已有原件文件夹。")
            local=scope=="synonyms-local"
            if local:
                import current_synonyms
                space_note="复测使用所选资料目录中已下载的同义词原件，仅重建缺少的索引。"
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(3,len(current_component)))) as pool:
                checks={c:(pool.submit(current_synonyms.local_plan,target) if local else pool.submit(public_source_plan,c)) for c in current_component}
                for c,check in checks.items():
                    try:
                        source_plan=check.result()
                        plans[c]=source_plan
                        estimate+=source_plan["estimated_bytes"] if "estimated_bytes" in source_plan else source_plan["bytes"]
                    except Exception as exc:
                        reason=PUBLIC_COMPONENTS[c][0]+"来源检查失败："+str(exc)
                        if scope=="public":
                            plans[c]={"preflight_error":reason}
                        else:
                            blockers.append(reason)
            if not target.exists() and free < RESERVE+estimate:
                blockers.append("当前空间不足以存放所选原件及保留空间。")
        for group in (() if current_component or current_full or documents else ("base",) if base_only else ("binding",) if direct else GROUPS):
            try:
                if base_only:
                    import public_base_media as public
                    rows.extend(compact(r,group) for r in public.process(target,source,online=False))
                else:
                    rows.extend(compact(r,group) for r in self.collect(group,target,source,online,False,lambda:None,lambda e:None,kegg_personal_access=kegg))
            except Exception as exc:
                rows.append(compact({"id":group,"label":GROUPS[group],"status":"failed","reason":str(exc)[:600]},group))
        if base_only and not any(r['status']=='verified' for r in rows):
            import public_current_base
            browser_media=public_current_base.preflight(source,target=target)
            if not browser_media["ready"]:
                blockers.append(browser_media["reason"])
        return {"adapter":"whole-library","action":"obtain","source":{"kind":"current-"+scope if current_component or documents else "public-upstream" if current_full else "verified-catalog","allow_network":online,"scope":scope,"kegg_personal_access":kegg},
                "versions":{"candidate":json.loads((APP/"public-base-network.json").read_bytes())["software_version"]},"directories":{"target":str(target),"source_dir":str(source) if source else None},
                "existing_library":request.get("existing_library",False),
                "revisions":self.context()["revisions"],"binding_effect":"component-specific","ready":not blockers,
                "blockers":blockers,"current_public":current_full,"public_source_plans":plans,"personal_media":direct,"space":{"free":free,"reserve":RESERVE,
                "media_logical_bytes":MEDIA_BYTES if direct else None,"note":space_note,
                "catalog_input_bytes":estimate if current_component or documents else 23483379650 if base_only else sum({r["sha256"]:r["bytes"] for r in rows if r.get("sha256") and r.get("bytes") and r.get("required",True)}.values())},
                "preview":{"groups":summary(rows),"object_count":len(rows),"scope":"按来源取得输入，保留各组件的实际校验和绑定状态"}}

    def run(self, spec, cancel_check, emit_progress):
        if spec["source"].get("scope")=="repair":
            import library_repair
            return library_repair.run(self,spec,cancel_check,emit_progress)
        target=_safe(spec["directories"]["target"])
        if spec["source"].get("scope")=="reconnect":
            import local_library_discovery as discovery
            if not discovery.is_library(target) and not discovery.installation(target):
                raise ValueError("所选目录已变化，请重新选择。")
            cancel_check()
            discovery.remember_choice(self.home,target)
            detail=self.history/(spec["job_id"]+".json")
            discovery.save(detail,{"job_id":spec["job_id"],"items":[],"groups":[],"target":str(target)})
            return {"status":"complete","business_status":"awaiting-restart","scope":"reconnect","restart_required":True,
                    "reason":"已记住资料位置。重新打开本版后自动校验并接入可用组件。","receipt":str(detail),"groups":[]}
        source=spec["directories"].get("source_dir")
        source=_safe(source,False) if source else None
        online=spec["source"]["allow_network"]
        kegg=online and spec["source"].get("kegg_personal_access") is True
        context={"software":spec.get("versions",{}).get("candidate"),"network_enabled":online,
                 "kegg_personal_access":kegg,
                 "originals_directory_selected":bool(source),"target_existed_before_run":target.exists(),
                 "independent_b_machine_accepted":False}
        job=spec["job_id"]
        results=[]
        provider_rows=[]
        verified_items=set()
        self.history.mkdir(parents=True,exist_ok=True)
        detail=self.history / (job+".json")
        partial=_safe(self.history / (job+".jsonl"))
        events=_safe(self.history / (job+".events.jsonl"))
        def log(label, status, reason=""):
            line={"time":int(time.time()),"label":str(label)[:240],"status":status,"reason":str(reason)[:360]}
            with events.open("a",encoding="utf-8") as stream:
                stream.write(json.dumps(line,ensure_ascii=False)+"\n")
        def persist():
            atomic_json(detail,{"job_id":job,"target":str(target),"installation_context":context,
                                "items":results,"groups":summary(results)})
        direct=spec["source"].get("scope") not in ("public","documents") and personal_media(source)
        base_only=spec["source"].get("scope")=="base"
        current_component=public_components(spec["source"].get("scope"))
        documents=spec["source"].get("scope") in ("documents","public")
        plans=spec.get("public_source_plans",{})
        if plans:
            context["public_source_plans"]=plans
        if spec.get("current_public") and spec.get("blockers"):
            raise ValueError("当前整库缺少必需来源："+spec["blockers"][0])
        if documents or current_component:
            ordered=(("sources",) if documents else ())+(("inputs",) if current_component else ())
        else:
            ordered=("base",) if base_only else (("binding",*GROUPS) if online else ("binding",)) if direct else GROUPS
        with own_target(target,spec.get("existing_library",False)):
            for position,g in enumerate(ordered):
                cancel_check()
                if direct and position==1 and all_groups_registered(results):
                    break
                if direct and position and g=="binding":
                    results[:]=[r for r in results if r["group"]!="binding"]
                    provider_rows[:]=[r for r in provider_rows if r["group"]!="binding"]
                reported=set()
                last_event=None
                last_update=0
                def log_item(row):
                    key=(row["id"],row["status"])
                    if key not in reported:
                        log(row["label"],row["status"],row["reason"] if row["status"] in ("failed","blocked") else "")
                        reported.add(key)
                def emit(e):
                    nonlocal last_event,last_update
                    cancel_check()
                    if not isinstance(e,dict):return
                    if isinstance(e.get("item"),dict):
                        row=compact(e["item"],g)
                        log_item(row)
                        if row["status"]=="verified":
                            verified_items.add((g,row["id"]))
                        with partial.open("a",encoding="utf-8") as stream:
                            stream.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
                        return
                    clean={k:v for k,v in e.items() if k in ("phase","object","object_bytes","object_total","completed","total") and isinstance(v,(str,int))}
                    if "object" not in clean and isinstance(e.get("file"),str):clean["object"]=e["file"][:250]
                    if "completed" not in clean and isinstance(e.get("current"),int):clean["completed"]=e["current"]
                    if "phase" in clean:clean["phase"]=str(clean["phase"])[:96]
                    key=(clean.get("phase"),clean.get("object"))
                    now=time.monotonic()
                    if key==last_event and now-last_update<0.75 and clean.get("object_bytes")!=clean.get("object_total"):
                        return
                    last_update,last_event=now,key
                    if clean.get("phase")=="retry":
                        log(clean.get("object",""),"retry",f'{e["delay"]:g} 秒后第 {e["attempt"]} 次重试')
                    # The engine merges progress patches. Replace the entire meter at
                    # each event so a new stage cannot inherit another file's size.
                    meter=None
                    if clean.get("object_total",0)>0 and isinstance(clean.get("object_bytes"),int):
                        unit="items" if clean.get("phase")=="verify" and g=="binding" else "bytes"
                        meter={"unit":unit,"done":clean["object_bytes"],"total":clean["object_total"]}
                    elif clean.get("total",0)>0 and isinstance(clean.get("completed"),int):
                        meter={"unit":"items","done":clean["completed"],"total":clean["total"]}
                    emit_progress({"group":GROUPS[g],"meter":meter,"verified_items":len(verified_items),"object":"",**clean})
                log(GROUPS[g],"stage")
                emit({"phase":"核对并取得"+GROUPS[g]})
                try:
                    if documents and g=="sources":
                        batch=self.sources(target,source,online,True,cancel_check,emit,public_documents())
                    elif current_component:
                        batch=install_public_components(current_component,self.home,target,cancel_check,emit,plans,context)
                    elif base_only:
                        import public_current_base
                        batch=public_current_base.restore_for_query(target,source,cancel_check,emit,allow_network=online)
                    else:
                        batch=self.collect(g,target,source,online,True,cancel_check,emit,provider_rows,
                                           kegg_personal_access=kegg)
                    selected=False
                    for raw in batch:
                        if not selected and raw.get("status")=="verified" and (
                                raw.get("binding_saved") or (current_component and g=="inputs")):
                            import local_library_discovery as discovery
                            discovery.remember_choice(self.home,target)
                            selected=True
                        provider_rows.append({**raw,"group":g})
                        results.append(compact(raw,g))
                        log_item(results[-1])
                        if results[-1]["status"]=="verified":
                            verified_items.add((g,results[-1]["id"]))
                        if g=="sources":
                            with partial.open("a",encoding="utf-8") as stream:
                                stream.write(json.dumps(results[-1],ensure_ascii=False,separators=(",",":"))+"\n")
                except Cancelled:
                    persist()
                    raise
                except Exception as exc:
                    results.append(compact({"id":g,"label":GROUPS[g],"status":"failed","reason":str(exc)[:600]},g))
                    log_item(results[-1])
                persist()
            cancel_check()
        groups=summary(results)
        if current_component or documents:
            ok=bool(results) and all(r["status"]=="verified" for r in results)
            subject="、".join((["公开文献"] if documents else [])+[PUBLIC_COMPONENTS[c][0] for c in current_component])
            pending=[r for r in results if r["status"]!="verified"]
            partial=any(r["status"]=="verified" for r in results)
            issues=[r["label"]+" · "+r["reason"][:450] for r in pending if r["group"]=="inputs"]
            missing_docs=[r for r in pending if r["group"]=="sources"]
            if missing_docs:
                causes=list(dict.fromkeys(r["reason"][:180] for r in missing_docs))
                issues.append(f"文献与报告 · {len(missing_docs)} 项未取得。"+" / ".join(causes[:3]))
            return {"status":"complete" if ok else "blocked","business_status":"complete" if ok else "partial" if partial else "failed",
                    "scope":"current-"+spec["source"]["scope"],"groups":groups,"receipt":str(detail),"b_machine_acceptance":False,
                    "issues":issues,"reason":subject+"已取得，可在任务明细中核对。" if ok else "各项结果见下方及完整回执。"}
        if base_only:
            ok=any(r['id']=='public-base' and r['status']=='verified' for r in results)
            return {"status":"complete" if ok else "blocked","business_status":"complete" if ok else "blocked",
                    "restart_required":any(r.get("restart_required") for r in results),
                    "scope":"public-base","reason":results[0]['reason'] if results else '尚未取得基础库。',
                    "receipt":str(detail),"groups":groups,"installation_context":context,"b_machine_acceptance":False}
        from portable_material_bindings import LABELS
        verified=all_groups_registered(results)
        restart=any(r.get("restart_required") and r["status"]=="verified" for r in results)
        partial=any(r["status"]=="verified" for r in results)
        stage=("awaiting-restart" if restart else "awaiting-use-acceptance") if verified else ("partial" if partial else "blocked")
        return {"status":"complete" if verified else "blocked","business_status":stage,"scope":"materials-and-reader-binding",
                "all_reader_materials_verified":verified,"all_reader_groups_registered":verified,"personal_media":direct,
                "expected_reader_groups":len(LABELS),"whole_library_use_accepted":False,"groups":groups,
                "items":len(results),"details_url":"/api/data-preparation/v1/jobs/"+job+"/items",
                "receipt":str(detail),"restart_required":restart,
                "b_machine_acceptance":False,"installation_context":context,
                "reason":"14 组查询组件所需文件已核验并登记。请在 B 机重开并完成实际查询和导出验收。" if verified else "整库条件尚未全部满足。逐项结果列出了已取得的资料、绑定情况和仍缺的项目。"}

    def detail(self, job):
        if not re.fullmatch("[0-9a-f]{32}",job):raise ValueError("任务编号无效")
        f=_safe(self.history/(job+".json"))
        report=json.loads(_safe(f,False).read_bytes()) if f.is_file() else {"job_id":job,"items":[],"groups":[]}
        log=_safe(self.history/(job+".jsonl"))
        if log.is_file():
            indexed={(r["group"],r["id"]):r for r in report["items"]}
            with log.open("rb") as stream:
                for line in stream:
                    if not line.endswith(b"\n"):break
                    row=json.loads(line)
                    indexed.setdefault((row["group"],row["id"]),row)
            report["items"]=list(indexed.values())
        return report

    def serve(self, handler, engine):
        """Read receipts and verified PDFs from this specific recorded job only."""
        parts=urlsplit(handler.path)
        m=re.fullmatch(r"/api/data-preparation/v1/jobs/([a-f0-9]{32})/(items|log|document/([a-f0-9]{64})|archive-documents(?:/([A-Za-z0-9_-]{1,128}))?)",parts.path)
        if handler.command!="GET" or not m:
            return False
        job=engine.job(m[1])
        if job.get("adapter")!="whole-library":
            raise ValueError("没有此整库任务")
        if parts.query and m[2] not in ("archive-documents","items"):
            raise ValueError("文献路由参数不适用")
        if m[2]=="log":
            path=_safe(self.history/(m[1]+".events.jsonl"))
            items=[]
            if path.is_file():
                with path.open("rb") as stream:
                    start=max(0,stream.seek(0,2)-128*1024)
                    stream.seek(start)
                    if start:stream.readline()
                    items=[json.loads(line) for line in collections.deque(stream,maxlen=100) if line.endswith(b"\n")]
            handler.send_json(200,{"items":items})
            return True
        report=self.detail(m[1])
        if m[2]=="items":
            args=parse_qs(parts.query,max_num_fields=2)
            if set(args)-{"offset","limit"}:raise ValueError("仅接受逐项回执分页参数")
            offset=max(0,int(args.get("offset",["0"])[0]))
            limit=min(300,max(1,int(args.get("limit",["100"])[0])))
            handler.send_json(200,{**report,"offset":offset,"total":len(report["items"]),"items":report["items"][offset:offset+limit]})
            return True
        if m[2].startswith("archive-documents"):
            import fish_archive_documents as archive
            row=next((r for r in report["items"] if r.get("status")=="verified" and r.get("sha256")==EPA_SHA and r.get("path")),None)
            if not row:
                raise ValueError("请先取得并校验 EPA Input Files.zip")
            path=_safe(row["path"],False)
            if not path.is_relative_to(pathlib.Path(job["intent"]["target"]["effective_path"])):
                raise ValueError("归档路径不在此任务接收目录")
            if m[4]:
                with archive.open_pdf(path,m[4]) as (stream,size,filename):
                    self.send_pdf(handler,stream,size,filename)
            else:
                args=parse_qs(parts.query,max_num_fields=2)
                if set(args)-{"q","offset"}:
                    raise ValueError("仅接受文献检索词或页码")
                query=args.get("q",[""])[0][:256]
                offset=max(0,int(args.get("offset",["0"])[0]))
                handler.send_json(200,archive.find(path,query=query,offset=offset,limit=40))
            return True
        from sources import material_sources
        digest=m[3]
        o=next((x for x in material_sources.catalog()["objects"] if x["sha256"]==digest and x["kind"]=="pdf" and not x.get("blocked_reason")),None)
        if not o:
            raise ValueError("没有此文献原件")
        target=pathlib.Path(job["intent"]["target"]["effective_path"])
        row=next((r for r in report["items"] if r.get("sha256")==digest and r.get("status")=="verified" and r.get("path") and
                  (r.get("group")=="sources" or (r.get("group")=="binding" and r.get("document_kind")=="pdf"))),None)
        if not row:
            raise ValueError("本任务尚未校验对应文献")
        p=_safe(row["path"],False)
        if not p.is_relative_to(target) or (row["group"]=="sources" and p!=target/"materials"/digest/o["filename"]):
            raise ValueError("文献路径不在任务登记位置")
        with material_sources.D.protected(p) as stream:
            if b"%PDF-" not in stream.read(1024) or os.fstat(stream.fileno()).st_size!=o["bytes"]:
                raise ValueError("文献类型或大小已变化")
            stream.seek(0)
            if hashlib.file_digest(stream,"sha256").hexdigest()!=digest:
                raise ValueError("文献内容已变化")
            stream.seek(0)
            self.send_pdf(handler,stream,o["bytes"],o["filename"])
        return True

    @staticmethod
    def send_pdf(handler,stream,size,filename):
        handler.send_response(200)
        handler.send_header("Content-Type","application/pdf")
        handler.send_header("Content-Disposition","inline; filename*=UTF-8''"+quote(filename,safe=""))
        handler.send_header("Content-Length",str(size))
        handler.send_header("Cache-Control","no-store")
        handler.send_header("X-Content-Type-Options","nosniff")
        handler.end_headers()
        shutil.copyfileobj(stream,handler.wfile,1024**2)
