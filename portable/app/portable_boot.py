"""Portable, per-installation host. Software and source materials stay read-only."""
from pathlib import Path
import argparse,sys,os,json,gzip,hashlib,time,socket,secrets,subprocess,threading,shutil
APP=Path(__file__).absolute().parent
HOME=APP.parent.parent
sys.path[:0]=[str(APP),str(APP/'software/toolkit/tools'),str(APP/'addons/originals/vendor')]
sys.dont_write_bytecode=True
import portable_common as C
import unified_runtime as U
from web_runtime import WebRuntime
RAW_MKDIR=os.mkdir; RAW_REPLACE=os.replace; RAW_RENAME=os.rename; RAW_SCANDIR=os.scandir
def enc(x):return json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()
def read(p):return json.loads(p.read_bytes())
def write(p,value):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(enc(value))
def free_port():
 s=socket.socket();s.bind(('127.0.0.1',0));port=s.getsockname()[1];s.close();return port
class PortableRuntime(WebRuntime):
 def __init__(self,*a,**kw):
  self.home=HOME;self.user=HOME/'user';self.state=HOME/'runtime';self.management_files=set();self.management_dirs=set()
  super().__init__(*a,**kw)
  self.cachefile=APP/'runtime/verification/unified.json'
 def writable_mapping(self,p):
  p=C.normal(p)
  for virtual,physical in ((APP/'research',self.user/'personal'),(APP/'runtime',self.state)):
   if p.is_relative_to(virtual):return C.safe(physical/p.relative_to(virtual))
  for physical in (self.user,self.state):
   if p.is_relative_to(physical):return C.safe(p)
  return None
 def logical(self,p):
  p=C.normal(p)
  if p.is_relative_to(self.user/'personal'):return APP/'research'/p.relative_to(self.user/'personal')
  if p.is_relative_to(self.state):return APP/'runtime'/p.relative_to(self.state)
  if p.is_relative_to(self.user) or U.key(p) in self.management_files or U.key(p) in self.management_dirs:return p
  return super().logical(p)
 def actual(self,p,write=False,metadata=False):
  if isinstance(p,int):return p
  path=C.normal(p)
  if metadata and (U.key(path) in self.metadata_ancestors or path in (HOME,*HOME.parents) or U.key(path) in self.management_dirs):return path
  if not write and U.key(path) in self.management_files:return C.safe(path)
  if write:
   logical=self.logical(path)
   if U.key(logical) in self.rows or U.key(logical) in self.loaded_controls:
    raise PermissionError('Software, source materials and installed controls are read-only')
   target=self.writable_mapping(path)
   if target is None:raise PermissionError('Only this installation user/runtime directories are writable')
   return target
  logical=self.logical(path);k=U.key(logical)
  if k not in self.rows:
   mapped=self.writable_mapping(path)
   if mapped is not None:return mapped
  return super().actual(logical,write=False,metadata=metadata)
 def personal_reserve(self,incoming=0):
  reserve=((max(0,int(incoming))+4095)//4096)*4096*2
  volume=shutil.disk_usage(HOME.anchor)
  floor=15*2**30
  if volume.free-reserve<floor:
   raise OSError('当前磁盘空间不足，资料未修改。')
  return {'minimum_free_bytes':floor,'reserved_bytes':reserve,'peak_headroom_factor':2,
          'used_upper_bytes':volume.total-volume.free,'limit_bytes':volume.total-floor}
 def flush_cache(self):
  if not self.dirty:return
  p=self.actual(APP/'runtime/verification/web.json',write=True)
  p.parent.mkdir(parents=True,exist_ok=True)
  value={k:v for k,v in self.cache.items() if self.archive_proof.get(k)!=v}
  tmp=p.with_suffix('.pending')
  with U.RAW_OPEN(C.lp(tmp),'w',encoding='utf8')as f:
   json.dump(value,f,ensure_ascii=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
  os.replace(tmp,p);self.dirty=False
 def install(self):
  super().install()
  runtime=self
  os.mkdir=lambda p,*a,**kw:RAW_MKDIR(C.lp(runtime.actual(p,write=True)),*a,**kw)
  os.replace=lambda a,b,*x,**kw:RAW_REPLACE(C.lp(runtime.actual(a,write=True)),C.lp(runtime.actual(b,write=True)),*x,**kw)
  os.rename=lambda a,b,*x,**kw:RAW_RENAME(C.lp(runtime.actual(a,write=True)),C.lp(runtime.actual(b,write=True)),*x,**kw)
  # Directory enumeration maps only the explicitly separated user/runtime roots.
  base_scan=os.scandir
  def scan(p='.'):
   normal=C.normal(p);logical=self.logical(normal)
   if U.key(logical) not in self.rows and self.writable_mapping(normal) is not None:
    return RAW_SCANDIR(C.lp(self.actual(normal,metadata=True)))
   return base_scan(p)
  os.scandir=scan
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--port',type=int,required=True)
 ap.add_argument('--token',required=True);ap.add_argument('--config');ap.add_argument('--run-id');ap.add_argument('--stop-event')
 ap.add_argument('--check-only',action='store_true');a=ap.parse_args()
 if len(a.token)!=64 or not 1024<=a.port<=65535:raise ValueError('Invalid local session')
 if Path(sys.executable).absolute()!=APP/'software/runtime/python/python.exe':raise ValueError('Bundled runtime required')
 for p in (HOME,APP,HOME/'user',HOME/'runtime'):C.safe(p)
 manifest=read(APP/'portable-software.json')
 for row in manifest['files']:
  p=C.member(APP,row['path'])
  if p.stat().st_size!=row['bytes'] or C.sha(p)!=row['sha256']:raise OSError('软件文件损坏：'+row['path'])
 settings_path=C.safe(Path(a.config) if a.config else HOME/'user/config/installation.json')
 if not settings_path.is_relative_to(HOME/'user/config'):raise ValueError('Configuration must be inside this installation')
 if settings_path.exists():settings=read(settings_path)
 else:
  settings={'schema':'fish-portable-installation-v1','data_directory':'data','components':[],
   'model_endpoint':None,'write_minimum_free_bytes':15*2**30}
  write(settings_path,settings)
 if settings.get('schema')!='fish-portable-installation-v1':raise ValueError('Unknown installation configuration')
 data=Path(settings.get('data_directory','data'))
 if not data.is_absolute():data=HOME/data
 data=C.safe(data)
 cat=json.loads(gzip.decompress((APP/'web-catalog.json.gz').read_bytes()))
 controls=[r for r in cat['files']if r['mode']=='copy-software-control']
 requested=set(settings.get('components',[]))
 if requested-set(cat['available_components']):raise ValueError('Unknown component')
 # No former private IDs or source paths are inherited. Empty personal area is built in.
 selected=['base','non-database']+[k for k in cat['available_components']if k in requested and k not in ('base','non-database')]
 materials=[r for r in cat['files']if r['mode']!='copy-software-control' and 'non-database'not in r['components']]
 locations=settings.get('material_locations',{})
 import local_library_discovery as discovery
 auto_locations,auto_proof=discovery.attach(HOME,settings,cat,a.run_id or 'local') if not a.config else ({},{})
 locations={**locations,**auto_locations}
 mapped={}
 availability={}
 for r in materials:
  rel=r.get('virtual_path',r['path'])
  value=locations.get(rel)
  target=C.safe(Path(value)if value and Path(value).is_absolute()else HOME/value if value else data/rel)
  mapped[rel]={'path':str(target),**{k:r[k]for k in ('bytes','sha256','reference_sha256')if k in r}}
 for group in cat['available_components']:
  rows=[r for r in materials if group in r['components']]
  misses=[]
  for r in rows:
   target=Path(mapped[r.get('virtual_path',r['path'])]['path'])
   try:ok=target.is_file()and target.stat().st_size==r['bytes']
   except OSError:ok=False
   if not ok:misses.append(r['path'])
  availability[group]={'available':bool(rows)and not misses,'material_files':len(rows),'missing_files':len(misses),'first_missing':misses[:3]}
 availability['non-database']={'available':True,'material_files':0,'missing_files':0,'scope':'personal-empty'}
 unavailable_selected=[g for g in selected if g not in ('base','non-database')and not availability[g]['available']]
 prepared_groups=set(settings.get('preparation',{}).get('bindings',{}))
 legacy_unavailable=[g for g in unavailable_selected if g not in prepared_groups]
 if legacy_unavailable:raise ValueError('已选择的资料未就绪：'+', '.join(legacy_unavailable))
 # Preserve only legacy path identifiers for read-only mapping; physical targets are local choices.
 cat={**cat,'files':controls+materials}
 proof={}
 cache=HOME/'runtime/verification/web.json'
 if cache.is_file():proof=read(cache)
 # Explicit local validation bindings may reuse verified unchanged NTFS identity evidence.
 evidence=settings.get('verified_material_proof')
 if evidence:
  ep=C.safe(HOME/evidence)
  if not ep.is_relative_to(HOME/'user/config'):raise ValueError('Local verification record required')
  proof.update(json.loads(gzip.decompress(ep.read_bytes())if ep.suffix=='.gz'else ep.read_bytes()))
 proof.update(auto_proof)
 if not a.config and not auto_locations:
  availability['base']['available']=False
 requested_selected=list(selected)
 # A damaged prepared component must not prevent opening its management page.
 # Reuse the exact verification identity; a changed file requires explicit revalidation.
 for group in prepared_groups.intersection(selected):
  errors=[]
  for row in materials:
   if group not in row['components']:continue
   target=Path(mapped[row.get('virtual_path',row['path'])]['path'])
   try:
    evidence=proof.get(str(target),{})
    if evidence.get('verified_sha256')!=row.get('sha256')or evidence.get('identity')!=C.ident(target):
     errors.append({'path':row['path'],'error':'Changed or unverified local identity; explicit revalidation required'})
   except(OSError,ValueError,PermissionError)as e:errors.append({'path':row['path'],'error':str(e)})
  if errors:
   selected.remove(group);availability[group]['available']=False;availability[group]['verification_errors']=errors
 runtime=PortableRuntime(cat,mapped,selected,proof,None,archive_proof={})
 runtime.portable_requested_selected=requested_selected
 recovered=settings.get('managed_recovery_directory')
 if recovered:
  rg=C.safe(HOME/recovered if not Path(recovered).is_absolute()else recovered)
  import archive_recovery
  recipe=archive_recovery.recipe('reactome-goa-20261027')
  runtime.management_files={U.key(rg/r['relative_path'])for r in recipe['files']}|{U.key(rg/'recovery-receipt.json')}
  runtime.management_dirs={U.key(parent)for name in runtime.management_files for parent in Path(name).parents}
 runtime.portable_run_id=a.run_id
 runtime.portable_backend_pid=os.getpid()
 def request_launcher_stop():
  if not a.stop_event:return
  import ctypes
  k=ctypes.WinDLL('kernel32',use_last_error=True)
  k.OpenEventW.argtypes=[ctypes.c_uint32,ctypes.c_bool,ctypes.c_wchar_p];k.OpenEventW.restype=ctypes.c_void_p
  k.SetEvent.argtypes=[ctypes.c_void_p];k.CloseHandle.argtypes=[ctypes.c_void_p]
  h=k.OpenEventW(2,False,a.stop_event)
  if not h:raise OSError('启动器停止事件不可用。')
  try:
   if not k.SetEvent(h):raise OSError('未能请求启动器退出。')
  finally:k.CloseHandle(h)
 runtime.portable_request_stop=request_launcher_stop
 runtime.personal_scope_override={'canonical_mode':'empty','store_relative':None,'document_ids':[]}
 from personal_upgrade_support import Limits
 personal=read(APP/'web-personal-config.json')
 runtime.personal_limits=Limits.configure(personal['limits']);runtime.personal_model_config=None
 runtime.ordinary_export_host=True
 runtime.web_export_cache_root=APP/'runtime/exports'
 runtime.web_export_reserve=runtime.personal_reserve
 runtime.portable_availability=availability
 for p in [HOME/'user/personal',HOME/'user/manager',HOME/'runtime/verification',HOME/'runtime/exports',HOME/'runtime/tmp']:
  p.mkdir(parents=True,exist_ok=True)
 if a.check_only:
  print(enc({'passed':True,'selected':selected,'availability':availability,'software_files':len(manifest['files'])}).decode());return
 # Native chooser runs in its own bundled-runtime process, never in the read-only query process.
 port=free_port();credential=secrets.token_hex(32)
 foldercfg=HOME/'runtime/folder-service.json'
 write(foldercfg,{'port':port,'credential':credential})
 helper_log=open(HOME/'runtime/logs/folder.log','ab',buffering=0)
 helper=subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(APP/'portable-services/folder_dialog_host.py'),'--config',str(foldercfg)],
  cwd=str(APP),stdin=subprocess.DEVNULL,stdout=helper_log,stderr=helper_log,creationflags=0x08000000)
 import http.client,hmac
 for _ in range(80):
  if helper.poll() is not None:raise OSError('目录选择服务未能启动，请查看 runtime/logs/folder.log。')
  c=http.client.HTTPConnection('127.0.0.1',port,timeout=.3)
  try:
   nonce=secrets.token_hex(16);c.request('GET','/health?nonce='+nonce,headers={'X-Management-Service':credential})
   r=c.getresponse();v=json.loads(r.read())
   if r.status==200 and hmac.compare_digest(v.get('proof',''),hmac.new(credential.encode(),nonce.encode(),hashlib.sha256).hexdigest()):break
  except(ConnectionError,TimeoutError,OSError):time.sleep(.1)
  finally:c.close()
 else:raise OSError('目录选择服务启动超时。')
 runtime.explicit_r10_endpoints=frozenset({('127.0.0.1',port)})
 runtime.portable_folder={'port':port,'credential':credential}
 from preparation_integration import start_worker
 runtime.portable_preparation=start_worker(HOME,APP,a.port,a.run_id)
 runtime.explicit_r10_endpoints=runtime.explicit_r10_endpoints|frozenset({('127.0.0.1',runtime.portable_preparation['port'])})
 import r26,source_package
 from web_selection_adapter import install
 runtime.attach_base(r26,a.port);policy=install(r26,source_package,selected)
 from web_handlers import install as web_install
 web_install(r26,runtime,policy)
 from portable_ui import install as portable_install
 portable_install(r26,runtime,policy,HOME,cat,mapped,selected,settings,settings_path,a.token)
 sys.argv=[str(APP/'source_package.py'),'serve','--port',str(a.port)]
 return source_package.main()
if __name__=='__main__':
 try:raise SystemExit(main())
 except Exception as exc:
  print(json.dumps({'error':str(exc),'type':type(exc).__name__,'not_a_negative_result':True},ensure_ascii=False),file=sys.stderr,flush=True)
  raise SystemExit(2)
