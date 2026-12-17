"""Local-only desktop entry point, launched by FishToxicology.exe."""
import argparse
import ctypes
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import threading
from urllib.parse import urlsplit

APP=Path(__file__).resolve().parent
sys.path.insert(0,str(APP))

from diagnostics import classify, Fault
from library_v2 import LibraryService, scoped
from queries_v2 import Queries
from store_v2 import VERSION, pack, safe, uid

STATIC={"/":("index.html","text/html; charset=utf-8"),
        "/desktop.css":("desktop.css","text/css; charset=utf-8"),
        "/workspace.css":("workspace.css","text/css; charset=utf-8"),
        "/workspace.js":("workspace.js","text/javascript; charset=utf-8"),
        "/handoff.js":("handoff.js","text/javascript; charset=utf-8"),
        "/atlas-render.js":("atlas-render.js","text/javascript; charset=utf-8"),
        "/readers.css":("readers.css","text/css; charset=utf-8"),
        "/catalog.css":("catalog.css","text/css; charset=utf-8"),
        "/catalog.js":("catalog.js","text/javascript; charset=utf-8"),
        "/observation-worker.js":("observation-worker.js","text/javascript; charset=utf-8"),
        "/catalog-worker.js":("catalog-worker.js","text/javascript; charset=utf-8"),
        "/atlas.js":("atlas.js","text/javascript; charset=utf-8"),
        "/papers.js":("papers.js","text/javascript; charset=utf-8"),
        "/depict.js":("depict.js","text/javascript; charset=utf-8"),
        "/RDKit_minimal.js":("RDKit_minimal.js","text/javascript; charset=utf-8"),
        "/RDKit_minimal.wasm":("RDKit_minimal.wasm","application/wasm"),
        "/search.js":("search.js","text/javascript; charset=utf-8"),
        "/research.js":("research.js","text/javascript; charset=utf-8"),
        "/profiles.js":("profiles.js","text/javascript; charset=utf-8"),
        "/network.js":("network.js","text/javascript; charset=utf-8"),
        "/desktop.js":("desktop.js","text/javascript; charset=utf-8"),
        "/medaka-filled.png":("medaka-filled.png","image/png")}
for icon in ("chevron-right","download","maximize","medaka-loading","minimize","minus","pause","play","plus","target","type"):
    svg="catalog-assets/"+icon+".svg"
    STATIC["/"+svg]=(svg,"image/svg+xml")
TYPES={"csv":"text/csv; charset=utf-8","sql":"application/sql",
       "xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
PICKER=threading.Lock()


def pick(kind):
    if kind not in ("folder","names","ecotox","papers","restore") or os.name!="nt":
        raise Fault("unsupported")
    if not PICKER.acquire(blocking=False):
        raise Fault("busy","已有文件选择窗口。")
    try:
        result=subprocess.run([str(safe(APP/"Picker.exe",file=True)),kind],stdin=subprocess.DEVNULL,
                              capture_output=True,timeout=600,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise Fault("internal","文件选择窗口未能打开，也可直接粘贴路径。")
        return result.stdout.decode("utf8")
    finally:
        PICKER.release()


def request_exit(args):
    if os.name!="nt":
        raise Fault("unsupported")
    from ctypes import wintypes as w
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.OpenEventW.argtypes=[w.DWORD,w.BOOL,w.LPCWSTR]
    kernel.OpenEventW.restype=w.HANDLE
    kernel.SetEvent.argtypes=[w.HANDLE]
    kernel.CloseHandle.argtypes=[w.HANDLE]
    event=kernel.OpenEventW(2,False,args.stop_event)
    if not event:
        raise Fault("internal","请从 Windows 通知区域退出。")
    try:
        if not kernel.SetEvent(event):
            raise Fault("internal","请从 Windows 通知区域退出。")
    finally:
        kernel.CloseHandle(event)


READS={}
STOPPED_READ=object()
READ_LOCK=threading.Lock()


def read_request(s,action,data):
    request=data.get("read_id")
    if request is None:
        return api(s,action,data)
    library=data.get("library")
    if (not isinstance(library,str) or not isinstance(request,str) or
            not re.fullmatch("[0-9a-f-]{32,36}",request) or
            action not in ("stop-read","migration-plan","browse","research-meta","reader-links","profile","network","catalog-graph","observation-graph","atlas","catalogue","inventory")):
        raise Fault("invalid_request")
    key=(library,request)
    with READ_LOCK:
        if action=="stop-read":
            found=READS.get(key)
            if found:
                found.set()
            return dict(stopped=found is not None)
        if key in READS or len(READS)>=8:
            raise Fault("busy","同时读取的资料过多，请等待或停止其他查询。")
        event=READS[key]=threading.Event()
    def cancel():
        if event.is_set() or s.closing.is_set():
            raise Fault("cancelled")
    try:
        return api(s,action,data,cancel)
    except Fault as exc:
        # Intentional navigation/stop has no remaining response body. Never
        # turn a validation error or a failed read into a successful result.
        if exc.code=="cancelled" and event.is_set():
            return STOPPED_READ
        raise
    finally:
        with READ_LOCK:
            READS.pop(key,None)


def api(s,action,data,cancel=lambda:None):
    app=s.app
    store=app.store
    key=data.get("library")
    if action=="state":
        return app.state(data.get("offset",0),data.get("history"))
    if action=="release-notes":
        from media_v2 import read_notes
        return read_notes(data.get("path"))
    if action=="release-reference":
        from media_v2 import reference
        return reference(data.get("path"),data.get("name"))
    if action=="pick":
        return dict(path=pick(data.get("kind")))
    if action=="connect":
        return app.connect(data.get("kind"),data.get("path",""),data.get("owner",""),data.get("request_id"))
    if action=="select":
        scoped(app,store.get("library",key))
        store.select(key)
        return dict(library=key)
    if action=="configure":
        app.configure(data["connections"])
        return {}
    if action=="summary":
        return app.summary()
    if action=="cache":
        if data.get("confirmed") is not True:
            raise Fault("invalid_request")
        s.queries.reset()
        return dict(removed=store.clear_cache())
    if action=="backup":
        return dict(path=str(store.backup()))
    if action=="exit":
        request_exit(s.args)
        return {}
    if action=="open":
        kind=data["kind"]
        if kind=="completed-backup":
            job=store.get("job",data["job"])
            if (not key or job["library"]!=key or store.selected()!=key or job["kind"]!="export_library"
                    or job["status"]!="complete"):
                raise Fault("version_conflict")
            location=json.loads(job["receipt"]).get("backup_folder")
            expected=json.loads(job["source"]).get("query",{}).get("backup_id")
            if not location or not expected:
                raise Fault("version_conflict","没有可确认的备份目录，请从任务记录核对保存位置。")
            from exports_v2 import check_backup
            location=safe(location)
            check_backup(location,expected)
        elif kind in ("library","exports"):
            if not key or store.selected()!=key:
                raise Fault("version_conflict")
            location=scoped(app,store.get("library",key))
            if kind=="exports":
                location=safe(location/".fish-v2"/"exports")
        else:
            location={"app":APP.parent.parent,"home":app.home,"backup":store.home/"backups",
                      "logs":app.home/"runtime/logs"}.get(kind)
        if not location or os.name!="nt":
            raise Fault("missing")
        folder=safe(location)
        if not folder.is_dir():
            raise Fault("missing")
        os.startfile(str(folder),"explore")
        return {}
    if not key or store.selected()!=key:
        raise Fault("version_conflict","请重新选择当前资料库。")
    if action=="migration-plan":
        from migration_v2 import plan
        return plan(app,key,data.get("path"),cancel)
    if action=="version-delta":
        return store.version_delta(key,data.get("generation"))
    if action=="base-plan":
        from media_v2 import inspect_media
        return inspect_media(app,key,data["args"])
    if action=="restore-plan":
        from restore_v2 import plan
        return plan(app,key,data["args"])
    if action=="legacy-plan":
        from legacy_v2 import plan
        return plan(app,key,data["args"])
    if action=="copy-registration":
        store.set_registration(key,data["generation"],data["registration"])
        return {}
    if action=="queue-sources":
        return dict(jobs=app.queue_sources(key,data.get("kinds"),data.get("request_id"),data.get("quotes")))
    if action=="cancel-batch":
        return dict(stopped=app.cancel_batch(key,data.get("batch")))
    if action=="cancel":
        return dict(status=app.cancel(data["job"],key))
    if action=="estimate":
        return app.estimate(key,data["kind"])
    if action=="task":
        return dict(job=app.enqueue(key,data["kind"],data.get("args",{}),data["request_id"]))
    if action=="retry":
        return dict(job=app.retry(key,data["job"],data["request_id"]))
    if action=="events":
        job=store.get("job",data["job"])
        if job["library"]!=key:
            raise Fault("invalid_request")
        return dict(events=store.events(job["id"]))
    if action in ("catalogue","browse","research-meta","reader-links","network","catalog-graph","observation-graph","atlas","atlas-labels","layout","profile","attachment","inventory","export-plan"):
        from catalogue_v2 import Snapshot
        from network_v2 import network
        from exports_v2 import metadata
        args=data.get("args",{})
        if not isinstance(args,dict) or (action not in ("catalogue","inventory") and not args.get("token")):
            raise Fault("invalid_request")
        snap=Snapshot(app,key,args.get("token"),cancel)
        if action=="catalogue":
            return snap.info()
        if action=="reader-links":
            from reader_links_v2 import links
            return links(snap,args)
        if action=="research-meta":
            from research_v2 import menus
            return menus(snap,args)
        if action=="browse":
            return snap.query(args)
        if action=="layout":
            from network_v2 import layout
            return layout(snap,args)
        if action in ("profile","attachment"):
            from profiles_v2 import profile,attachment
            return (profile if action=="profile" else attachment)(snap,args)
        if action=="atlas-labels":
            from network_v2 import atlas_labels
            return atlas_labels(snap,args)
        if action=="atlas":
            from network_v2 import atlas
            return atlas(snap,args),"application/octet-stream","network.bin"
        if action=="observation-graph":
            from catalog_graph_v2 import observation_graph
            return observation_graph(snap,args)
        if action=="catalog-graph":
            from catalog_graph_v2 import catalog_graph
            return catalog_graph(snap,args)
        if action=="network":
            return network(snap,args)
        if action=="inventory":
            return snap.inventory(args)
        result=metadata(snap,args)
        snap.ensure()
        return result
    if action in ("papers","reader","original"):
        from documents_v2 import search,read
        args=data.get("args")
        if not isinstance(args,dict) or not args.get("generation"):
            raise Fault("invalid_request")
        if action=="papers":
            return search(app,key,args)
        return read(app,key,args,original=action=="original")
    if action=="query":
        return s.queries.query(key,data["args"])
    if action=="acceptance":
        return s.queries.acceptance(key)
    if action=="export":
        fmt=data["format"]
        if fmt not in TYPES:
            raise Fault("invalid_request")
        raw=s.queries.export(key,data["args"],fmt)
        return raw,TYPES[fmt],"FishToxicology-"+data["args"]["kind"]+"."+fmt
    if action=="sdf":
        return s.queries.sdf(key,data["args"]),"chemical/x-mdl-sdfile","PubChem.sdf"
    if action=="document":
        return s.queries.document(key,data["id"]),"application/pdf","document.pdf"
    raise Fault("invalid_request")


class Handler(BaseHTTPRequestHandler):
    server_version="FishToxicology"
    sys_version=""

    def log_message(self,*args):
        return

    def send_bytes(self,code,content,mime="application/json; charset=utf-8",filename=None):
        self.send_response(code)
        self.send_header("Content-Type",mime)
        if code!=204:
            self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        # The offline drawing worker alone needs WebAssembly compilation.
        script="'self' 'wasm-unsafe-eval'" if self.path=="/depict.js" else "'self'"
        self.send_header("Content-Security-Policy",
            f"default-src 'none'; script-src {script}; worker-src 'self'; style-src 'self'; img-src 'self' blob:; "
            "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        if filename:
            self.send_header("Content-Disposition",'attachment; filename="'+filename+'"')
        self.end_headers()
        self.wfile.write(content)

    def reply(self,code,obj):
        self.send_bytes(code,pack(obj).encode())

    def reject(self):
        self.reply(403,dict(error=dict(code="session",title="会话无效",action="请从程序重新打开页面。")))

    def handle_api(self):
        s=self.server
        if (self.client_address[0]!="127.0.0.1" or self.headers.get_all("Host")!=[s.host]
                or not self.path.startswith("/") or self.path.startswith("//")
                or self.headers.get("Origin","http://"+s.host)!="http://"+s.host):
            return self.reject()
        path=urlsplit(self.path).path
        if path.startswith("/api/portable-launch/"):
            if not hmac.compare_digest(self.headers.get("X-Portable-Session",""),s.args.token):
                return self.reject()
            if path.endswith("/health") and self.command=="GET":
                return self.reply(200,dict(home=str(APP.parent.parent),run_id=s.args.run_id,
                                           backend_pid=os.getpid(),running=not s.closing.is_set()))
            if path.endswith("/shutdown") and self.command=="POST":
                s.closing.set()
                self.reply(200,{"ok":True})
                threading.Thread(target=s.shutdown,daemon=True).start()
                return
            return self.reject()
        if self.command=="GET" and path in STATIC:
            name,mime=STATIC[path]
            body=(APP/"ui"/name).read_bytes()
            if path=="/":
                body=body.replace(b"__SESSION__",s.session.encode())
            return self.send_bytes(200,body,mime)
        if (not path.startswith("/api/") or self.command!="POST" or s.closing.is_set()
                or not hmac.compare_digest(self.headers.get("X-Fish-Session",""),s.session)
                or self.headers.get_content_type()!="application/json"
                or self.headers.get("Sec-Fetch-Site","same-origin") not in ("none","same-origin")
                or self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1):
            return self.reject()
        size=int(self.headers["Content-Length"])
        if not 2<=size<=(512*1024 if path=="/api/layout" else 65536):
            raise Fault("invalid_request")
        data=json.loads(self.rfile.read(size))
        if not isinstance(data,dict):
            raise Fault("invalid_request")
        result=read_request(s,path[5:],data)
        if result is STOPPED_READ:
            return self.send_bytes(204,b"")
        if isinstance(result,tuple):
            return self.send_bytes(200,*result)
        return self.reply(200,result)

    def dispatch(self):
        try:
            self.handle_api()
        except (ConnectionError,TimeoutError):
            return
        except Exception as exc:
            err=classify(exc)
            if isinstance(exc,(KeyError,TypeError,UnicodeError)):
                err=Fault("invalid_request")
            status={"version_conflict":409,"no_library":409,"busy":409,"locked":409,
                    "internal":500,"missing":404,"space":507,"network_timeout":504}.get(err.code,422)
            self.reply(status,dict(error=err.public(local=True)))

    do_GET=dispatch
    do_POST=dispatch


class Desktop(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False

    def server_bind(self):
        if os.name=="nt":
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

    def get_request(self):
        client,address=super().get_request()
        client.settimeout(15)
        return client,address


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,required=True)
    parser.add_argument("--token",required=True)
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--stop-event",required=True)
    args=parser.parse_args()
    if not re.fullmatch("[0-9a-f]{64}",args.token) or not re.fullmatch("[0-9a-f]{32}",args.run_id):
        parser.error("Invalid session")
    home=safe(os.environ["FISH_V2_STATE"])
    service=LibraryService(home)
    try:
        with Desktop(("127.0.0.1",args.port),Handler) as server:
            server.args=args
            server.app=service
            server.queries=Queries(service)
            server.closing=threading.Event()
            server.session=secrets.token_hex(32)
            server.host="127.0.0.1:"+str(server.server_port)
            server.serve_forever(poll_interval=.1)
    finally:
        service.close()


def start():
    try:
        main()
    except Exception as exc:
        err=classify(exc)
        codes={"damaged_state":21,"unsafe_path":22,"locked":23,"busy":23,"permission":24,
               "space":25,"version_conflict":27,"missing":28}
        number=codes.get(err.code)
        if getattr(exc,"errno",None)==errno.EADDRINUSE or getattr(exc,"winerror",None)==10048:
            number=26
        if number is None:
            raise
        print(pack(err.public(local=True)),file=sys.stderr,flush=True)
        raise SystemExit(number)


if __name__=="__main__":
    start()
