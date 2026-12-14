"""Standard-library persistent preparation jobs. No component or service logic.

TaskEngine(home, state_root, adapters, *, origin, context_provider=None).
Adapter.inspect(request) is READ ONLY and returns a JSON spec containing adapter,
action, source, versions, directories, binding_effect, revisions and ready.
Adapter.run(spec, cancel_check, emit_progress) receives injected job_id/_job_id.
call cancel_check() at safe checkpoints; it raises Cancelled before commit.
emit_progress({'commit_complete': True, 'applied_effects': {...}}) immediately
after an actual commit. It is persisted before emit_progress returns.
run returns a JSON object with status='complete' or 'awaiting-restart'. The latter
requires desired_binding_generation and denotes a committed configuration.
Optional adapter.reconcile(spec, result, context) returns None or a complete
result; the engine additionally checks the active receipt's job/generation and
required_profiles. Context may be {'active_receipt': ..., 'revisions': ...}.

route(method, path, headers=..., body=bytes_or_dict, client='127.0.0.1') returns
HTTPResponse(status, body). Raw bytes preserve duplicate-key validation. handle(h)
is a BaseHTTPRequestHandler dispatcher returning True iff the path is consumed.
A trusted proxy must preserve the original public Host/Origin and authenticate
its own transport; this engine does not weaken its exact public-origin checks.
Only state_root below this HOME/user or HOME/runtime is written. Adapters own
all real material actions. This module is not an OS sandbox for adapter code.
"""
from pathlib import Path
from dataclasses import dataclass
from contextlib import contextmanager
from urllib.parse import urlsplit
import copy, ctypes, hashlib, hmac, json, os, re, secrets, stat, threading, time, uuid

PREFIX = '/api/data-preparation/v1'
STATUSES = frozenset(('queued','running','cancel-requested','cancelled','complete',
                      'failed','interrupted','awaiting-restart','blocked'))
TERMINAL = frozenset(('cancelled','complete','failed','interrupted','blocked'))
ACTIVE = frozenset(('queued','running','cancel-requested'))
OWNER_SCHEMA = 'portable-data-preparation-owner-v1'
STATE_SCHEMA = 'portable-data-preparation-state-v1'

class TaskError(Exception):
 def __init__(self,status,code,message):
  super().__init__(message);self.status=status;self.code=code
class Cancelled(Exception): pass
@dataclass(frozen=True)
class HTTPResponse:
 status: int
 body: dict
 @property
 def status_code(self): return self.status

def _fail(code,message,status=409): raise TaskError(status,code,message)
def _json(value):
 try: return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')
 except (ValueError,TypeError,RecursionError): _fail('invalid_json','Finite bounded JSON values required',400)
def _pairs(items):
 out={}
 for k,v in items:
  if k in out: _fail('duplicate_json_key','Duplicate JSON key',400)
  out[k]=v
 return out
def _decode(raw):
 try: return json.loads(raw,object_pairs_hook=_pairs,parse_constant=lambda v:_fail('invalid_json','Nonfinite JSON value',400))
 except TaskError: raise
 except (ValueError,UnicodeError,RecursionError): _fail('invalid_json','Invalid JSON object',400)
def _digest(value): return hashlib.sha256(_json(value)).hexdigest()
def _native(path):
 # Internal I/O only: input paths were lexically checked without device aliases.
 return ('\\\\?\\'+str(path)) if os.name=='nt' else os.fspath(path)
def _exists(path):
 try:os.stat(_native(path));return True
 except FileNotFoundError:return False
def _entries(path):
 with os.scandir(_native(path)) as entries:return [Path(path)/entry.name for entry in entries]
def _safe(value,missing=True):
 try: raw=os.fspath(value)
 except TypeError: _fail('unsafe_path','Ordinary absolute path required',400)
 if not isinstance(raw,str) or not raw or '\x00' in raw or '~' in raw or 'codex-data-staging' in raw.casefold():
  _fail('unsafe_path','Ordinary absolute path required',400)
 if raw.startswith(('\\\\','//','\\??\\')): _fail('unsafe_path','UNC/device aliases are refused',400)
 if any(x in ('.','..') for x in re.split(r'[\\/]',raw)): _fail('unsafe_path','Traversal path is refused',400)
 p=Path(raw)
 if not p.is_absolute(): _fail('unsafe_path','Absolute path required',400)
 if os.name=='nt':
  for part in p.parts[1:]:
   if part.endswith((' ','.')) or any(c in part for c in ':*?"<>|') or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',part):
    _fail('unsafe_path','Unsafe Windows path segment',400)
 for q in reversed((p,*p.parents)):
  try: s=os.lstat(_native(q))
  except FileNotFoundError:
   if not missing: _fail('missing_path','Required path is absent')
   continue
  if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:
   _fail('linked_path','Reparse/symlink paths are refused',403)
  if not stat.S_ISDIR(s.st_mode) and not (q==p and stat.S_ISREG(s.st_mode) and s.st_nlink==1):
   _fail('linked_path','Only ordinary single-link files are accepted',403)
 return p

def _read(path,limit):
 p=_safe(path,False);before=os.stat(_native(p))
 if before.st_size>limit: _fail('state_bound','Metadata file exceeds bound',413)
 flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)
 fd=os.open(_native(p),flags)
 with os.fdopen(fd,'rb') as f:
  s=os.fstat(f.fileno())
  if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or (s.st_dev,s.st_ino)!=(before.st_dev,before.st_ino):
   _fail('linked_path','Metadata identity changed',403)
  raw=f.read(limit+1)
  if len(raw)>limit: _fail('state_bound','Metadata exceeds bound',413)
  after=os.stat(_native(p))
  if (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)!=(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns):
   _fail('changed_metadata','Metadata changed during read')
 return raw

@contextmanager
def _hold_directories(path):
 """Windows ancestors remain open without delete/write sharing during writes."""
 held=[]
 if os.name!='nt':
  _safe(path);yield;_safe(path);return
 from ctypes import wintypes as W
 k=ctypes.WinDLL('kernel32',use_last_error=True)
 create=k.CreateFileW;create.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,ctypes.c_void_p,W.DWORD,W.DWORD,W.HANDLE];create.restype=W.HANDLE
 close=k.CloseHandle;close.argtypes=[W.HANDLE];close.restype=W.BOOL
 final=k.GetFinalPathNameByHandleW;final.argtypes=[W.HANDLE,W.LPWSTR,W.DWORD,W.DWORD];final.restype=W.DWORD
 class Basic(ctypes.Structure):
  _fields_=[(n,ctypes.c_longlong) for n in ('created','accessed','written','changed')]+[('attrs',W.DWORD)]
 info=k.GetFileInformationByHandleEx;info.argtypes=[W.HANDLE,ctypes.c_int,ctypes.c_void_p,W.DWORD];info.restype=W.BOOL
 try:
  p=_safe(path)
  for q in reversed((p,*p.parents)):
   if not _exists(q): break
   h=create('\\\\?\\'+str(q),0x80,1,None,3,0x02200000,None)
   if h==ctypes.c_void_p(-1).value: raise ctypes.WinError(ctypes.get_last_error())
   held.append(h);b=Basic();buf=ctypes.create_unicode_buffer(32768)
   n=final(h,buf,len(buf),0)
   if not info(h,0,ctypes.byref(b),ctypes.sizeof(b)) or b.attrs&0x400 or not b.attrs&0x10 or not n or n>=len(buf):
    _fail('linked_path','Unsafe metadata ancestor',403)
   if os.path.normcase(buf.value[4:])!=os.path.normcase(str(q)):
    _fail('linked_path','Metadata ancestor alias refused',403)
  yield
 finally:
  for h in reversed(held): close(h)

class TaskEngine:
 def __init__(self,home,state_root,adapters,*,origin,context_provider=None,plan_ttl_seconds=900,
              max_jobs=32,max_plans=64,max_request_bytes=65536,max_state_bytes=1048576,
              max_disk_bytes=4194304,progress_interval=0.25):
  self.home=_safe(home);self.root=_safe(state_root)
  allowed=[self.home/'user',self.home/'runtime']
  if not any(self.root!=r and self.root.is_relative_to(r) for r in allowed):
   _fail('state_scope','State root must be a dedicated directory below this HOME/user or HOME/runtime',403)
  o=urlsplit(origin)
  if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}',origin) or not o.port or not 1024<=o.port<=65535:
   _fail('origin','Explicit ordinary loopback origin required',400)
  self.origin=origin;self.host=o.netloc;self.adapters=dict(adapters);self.context_provider=context_provider
  for name,a in self.adapters.items():
   if not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}',name) or not callable(getattr(a,'inspect',None)) or not callable(getattr(a,'run',None)):
    _fail('adapter_contract','Each named adapter requires inspect and run',400)
  self.plan_ttl=float(plan_ttl_seconds);self.max_jobs=int(max_jobs);self.max_plans=int(max_plans)
  self.max_request=int(max_request_bytes);self.max_state=int(max_state_bytes);self.max_disk=int(max_disk_bytes)
  self.progress_interval=float(progress_interval);self._lock=threading.RLock();self._lease=None;self._owner=None
  self._closed=False;self._threads={};self._events={};self._last_progress={};self._csrf=secrets.token_hex(32);self._session=uuid.uuid4().hex;self._slots=threading.Semaphore(1)
  self._doc={'schema':STATE_SCHEMA,'owner_id':None,'sequence':0,'plans':{},'jobs':{},'idempotency':{}}
  if _exists(self.root):
   names={p.name for p in _entries(self.root)}
   if names:
    if 'owner.json' not in names: _fail('foreign_state','Nonempty state directory has no engine owner marker',403)
    self._owner=self._owner_read();self._acquire_lease();self._inventory_owned()
    if _exists(self.root/'state.json'): self._doc=self._state_read()
    changed=copy.deepcopy(self._doc);recover=False
    for job in changed['jobs'].values():
     if job['status'] in ACTIVE:
      job['status']='interrupted';job['phase']='interrupted';job['job_revision']+=1
      job['updated_at']=time.time();job['error']={'code':'process_interrupted','message':'Previous process stopped before a terminal checkpoint'}
      job['operation_performed']=True if job.get('committed') else None;job['cancel_effective']=False;recover=True
    if recover: self._commit(changed)
 def _owner_read(self):
  v=_decode(_read(self.root/'owner.json',4096))
  if not isinstance(v,dict) or v.get('schema')!=OWNER_SCHEMA or not re.fullmatch('[0-9a-f]{32}',str(v.get('owner_id',''))) or v.get('relative_root')!=self.root.relative_to(self.home).as_posix():
   _fail('foreign_state','Metadata owner marker differs',403)
  return v
 def _inventory_owned(self):
  total=0;count=0;owner=self._owner['owner_id']
  for p in _entries(self.root):
   _safe(p,False);s=os.stat(_native(p));count+=1
   if not stat.S_ISREG(s.st_mode): _fail('foreign_state','Subdirectories are not engine metadata',403)
   if p.name not in ('owner.json','state.json','engine.lock') and not re.fullmatch(r'state\.'+owner+r'\.[0-9a-f]{32}\.pending',p.name):
    _fail('foreign_partial','Unknown metadata/partial file is retained and refused',403)
   total+=s.st_size
  if count>32 or total>self.max_disk: _fail('state_quota','Owned metadata quota reached',413)
  return total
 def _acquire_lease(self):
  if self._lease is not None:return
  p=_safe(self.root/'engine.lock');created=False
  try: fd=os.open(_native(p),os.O_RDWR|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),0o600);created=True
  except FileExistsError: fd=os.open(_native(_safe(p,False)),os.O_RDWR|getattr(os,'O_BINARY',0))
  f=os.fdopen(fd,'r+b',buffering=0)
  try:
   s=os.fstat(f.fileno())
   if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1: _fail('linked_path','Linked lease file refused',403)
   marker=self._owner['owner_id'].encode('ascii')
   if created:f.write(marker);f.flush();os.fsync(f.fileno())
   else:
    if f.read(64)!=marker:_fail('foreign_state','Engine lease owner differs',403)
   f.seek(0)
   try:
    if os.name=='nt':
     import msvcrt
     msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
    else:
     import fcntl
     fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
   except OSError:_fail('engine_busy','Another live engine owns this state root')
   self._lease=f
  except BaseException:f.close();raise
 def _ensure_owned(self):
  if self._closed:_fail('engine_closed','Engine has been closed')
  if self._owner is not None:return
  with _hold_directories(self.root.parent):
   os.makedirs(_native(_safe(self.root)),exist_ok=True)
   with _hold_directories(self.root):
    if any(_entries(self.root)):_fail('foreign_state','Fresh engine state must be empty',403)
    owner={'schema':OWNER_SCHEMA,'owner_id':uuid.uuid4().hex,'relative_root':self.root.relative_to(self.home).as_posix()}
    fd=os.open(_native(self.root/'owner.json'),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(_json(owner));f.flush();os.fsync(f.fileno())
    self._owner=owner;self._acquire_lease()
 def _state_read(self):
  d=_decode(_read(self.root/'state.json',self.max_state))
  if not isinstance(d,dict) or d.get('schema')!=STATE_SCHEMA or d.get('owner_id')!=self._owner['owner_id'] or not all(isinstance(d.get(k),dict) for k in ('plans','jobs','idempotency')):
   _fail('foreign_state','Committed engine journal is invalid',403)
  if len(d['jobs'])>self.max_jobs or len(d['plans'])>self.max_plans:_fail('state_quota','Journal count bound exceeded',413)
  for key,j in d['jobs'].items():
   if not re.fullmatch('[0-9a-f]{32}',key) or j.get('job_id')!=key or j.get('status') not in STATUSES or type(j.get('job_revision')) is not int:
    _fail('invalid_state','Invalid persisted job identity/status',403)
  return d
 def _commit(self,d):
  self._ensure_owned();d=copy.deepcopy(d);d['owner_id']=self._owner['owner_id'];d['sequence']=self._doc.get('sequence',0)+1
  raw=_json(d)
  if len(raw)>self.max_state:_fail('state_quota','Journal JSON exceeds bound',413)
  with _hold_directories(self.root):
   if self._owner_read()!=self._owner:_fail('foreign_state','Owner marker changed',403)
   used=self._inventory_owned()
   if used+len(raw)>self.max_disk:_fail('state_quota','Atomic write would exceed metadata disk quota',413)
   target=_safe(self.root/'state.json')
   if _exists(target):self._state_read()
   tmp=self.root/('state.'+self._owner['owner_id']+'.'+uuid.uuid4().hex+'.pending')
   fd=os.open(_native(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),0o600)
   with os.fdopen(fd,'wb') as f:
    s=os.fstat(f.fileno())
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:_fail('linked_path','Unsafe new metadata handle',403)
    f.write(raw);f.flush();os.fsync(f.fileno())
   deadline=time.monotonic()+1
   while True:
    try:_safe(tmp,False);_safe(target);os.replace(_native(tmp),_native(target));break
    except OSError as e:
     if getattr(e,'winerror',None) not in (32,33) or time.monotonic()>=deadline:raise
     time.sleep(.02)
  self._doc=d
 def _context(self):
  c=self.context_provider() if self.context_provider else {}
  if not isinstance(c,dict) or len(_json(c))>65536:_fail('context_contract','Bounded context object required',503)
  return copy.deepcopy(c)
 def _caps(self,name):
  a=self.adapters[name];f=getattr(a,'capabilities',None)
  c=f() if callable(f) else {'id':name}
  if not isinstance(c,dict) or len(_json(c))>32768:_fail('adapter_contract','Adapter capabilities must be bounded JSON',503)
  return dict(copy.deepcopy(c),id=name)
 def _inspect(self,name,request):
  if name not in self.adapters:_fail('unknown_adapter','Unknown preparation adapter',404)
  caps=self._caps(name)
  if caps.get('enabled') is False or caps.get('implemented') is False:_fail('unsupported_adapter','Adapter is not implemented/enabled')
  spec=self.adapters[name].inspect(copy.deepcopy(request))
  if not isinstance(spec,dict) or len(_json(spec))>32768:_fail('adapter_contract','Inspect must return a bounded spec',503)
  spec=copy.deepcopy(spec)
  required=('adapter','action','source','versions','directories','binding_effect','revisions','ready')
  if any(k not in spec for k in required) or spec['adapter']!=name or type(spec['ready']) is not bool:
   _fail('adapter_contract','Inspect omitted adapter/action/source/version/directory/binding/revision fields',503)
  if not isinstance(spec['action'],str) or not spec['action'] or not isinstance(spec['binding_effect'],str) or not spec['binding_effect']:
   _fail('adapter_contract','Action/binding effect required',503)
  if not isinstance(spec['source'],dict) or not isinstance(spec['directories'],dict) or not isinstance(spec['revisions'],dict) or not isinstance(spec['versions'],(dict,list)):
   _fail('adapter_contract','Invalid fixed spec identity',503)
  if 'job_id' in spec or '_job_id' in spec:_fail('adapter_contract','Job identity is reserved for the engine',503)
  for value in spec['directories'].values():
   if value is not None:_safe(value)
  actions=caps.get('supported_actions')
  if isinstance(actions,list) and spec['action'] not in actions:_fail('unsupported_action','Adapter does not advertise this action')
  if spec['ready'] and spec.get('blockers'):_fail('adapter_contract','Ready spec cannot contain blockers',503)
  context=self._context()
  if 'revisions' in context and context['revisions']!=spec['revisions']:
   _fail('revision_changed','Inspect revisions differ from the current context')
  return spec,context.get('revisions',spec['revisions'])
 @staticmethod
 def _fixed(spec):
  return {k:v for k,v in spec.items() if k not in ('ready','preview','space','blockers','warnings','observed_at','job_id','_job_id')}
 def _compact_history(self,d):
  """Bound the active journal, leaving completed library receipts in place."""
  reserve=min(self.max_state//3,160*1024)
  def full():
   return (len(d['jobs'])>=self.max_jobs or len(d['plans'])>=self.max_plans
           or len(_json(d))+reserve>self.max_state)
  if not full():return
  # Older previews that were never executable hold no job or receipt.
  for pid,plan in sorted(d['plans'].items(),key=lambda item:item[1]['created_at']):
   if not full():return
   if not plan.get('job_id') and not plan['spec'].get('ready'):
    del d['plans'][pid]
  for jid,job in sorted(d['jobs'].items(),key=lambda item:item[1]['created_at']):
   if not full():return
   if job['adapter']!='whole-library' or job['status'] in ACTIVE or job['status']=='awaiting-restart':
    continue
   thread=self._threads.get(jid)
   if thread and thread.is_alive():continue
   # Only retire tasks with a durable final receipt. Partly written or
   # cancelled tasks must retain their state until recovery.
   report=self.home/'runtime/whole-library-reports'/(jid+'.json')
   try:
    if job['status'] not in ('blocked','complete') or not _safe(report,False).is_file():continue
    receipt=_decode(_read(report,32*1024**2))
    if (not isinstance(receipt,dict) or receipt.get('job_id')!=jid
        or not isinstance(receipt.get('items'),list) or not isinstance(receipt.get('groups'),list)):
     continue
   except (TaskError,OSError,ValueError):
    continue
   d['plans'].pop(job['plan_id'],None)
   del d['jobs'][jid]
   d['idempotency']={k:v for k,v in d['idempotency'].items() if v.get('job_id')!=jid}
   self._threads.pop(jid,None);self._events.pop(jid,None);self._last_progress.pop(jid,None)
 def create_plan(self,adapter,request):
  if not isinstance(request,dict) or len(_json(request))>self.max_request:_fail('request_bound','Bounded request object required',400)
  with self._lock:
   spec,revisions=self._inspect(adapter,request)
   now=time.time();d=copy.deepcopy(self._doc)
   d['plans']={k:v for k,v in d['plans'].items() if v.get('job_id') or (v['expires_at']>now and v['session_id']==self._session)}
   self._compact_history(d)
   if len(d['plans'])>=self.max_plans:_fail('plan_capacity','Plan capacity reached')
   pid=uuid.uuid4().hex
   plan={'plan_id':pid,'adapter':adapter,'request':copy.deepcopy(request),'spec':spec,'context_revisions':revisions,
         'created_at':now,'expires_at':now+self.plan_ttl,'session_id':self._session,
         'confirmation_token':secrets.token_urlsafe(32),'job_id':None}
   plan['plan_digest']=_digest({k:v for k,v in plan.items() if k not in ('confirmation_token','job_id')})
   d['plans'][pid]=plan;self._commit(d)
   return self._plan_view(plan)
 @staticmethod
 def _plan_view(p):
  return {'plan_id':p['plan_id'],'plan_digest':p['plan_digest'],'confirmation_token':p['confirmation_token'],
          'expires_at':p['expires_at'],'ready':p['spec']['ready'],'adapter':p['adapter'],'spec':copy.deepcopy(p['spec'])}
 def _job_view(self,j):
  out={k:copy.deepcopy(v) for k,v in j.items() if k not in ('request','spec','confirmation_token')}
  # Derive display intent from the immutable persisted job, including old jobs.
  # Never expose work rows, config, credentials or the original request wholesale.
  spec=j['spec'];request=j.get('request',{});preview=spec.get('preview',{})
  def text_value(obj,key):
   value=obj.get(key)if isinstance(obj,dict)else None
   return value if isinstance(value,str)else None
  out['intent']={'schema':'preparation-job-intent-v1','adapter':j['adapter'],
                 'action':text_value(spec,'action'),'binding_effect':text_value(spec,'binding_effect'),
                 'group_id':text_value(preview,'group_id')or text_value(request,'group_id'),
                 'version_id':text_value(preview,'version_id')or text_value(request,'version_id'),
                 'instance_id':text_value(preview,'instance_id')or text_value(request,'instance_id'),
                 'source':{k:text_value(spec.get('source'),k)for k in('kind','path')},
                 'target':{'requested_path':text_value(request,'target'),
                           'effective_path':text_value(spec.get('directories'),'target')}}
  if j['adapter']=='whole-library':
   source=out['intent']['source']
   source['scope']=spec.get('source',{}).get('scope','whole')
   source['source_dir']=text_value(spec.get('directories'),'source_dir')
   online=spec.get('source',{}).get('allow_network')
   if isinstance(online,bool):source['allow_network']=online
  out['status_url']=PREFIX+'/jobs/'+j['job_id'];out['can_cancel']=j['status'] in ACTIVE and not j.get('committed')
  out['recoverable']=j['status'] in ('interrupted','failed','blocked')
  return out
 def execute(self,pid,body,idempotency_key):
  if not re.fullmatch('[0-9a-f]{32}',pid):_fail('unknown_plan','Unknown plan',404)
  if not isinstance(body,dict) or not {'plan_digest','confirmation_token'}<=set(body) or set(body)-{'plan_digest','confirmation_token','expected'}:
   _fail('execute_request','Exact reviewed plan digest/confirmation required',400)
  if not isinstance(idempotency_key,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',idempotency_key):
   _fail('idempotency_key','Bounded Idempotency-Key required',400)
  key=hashlib.sha256(idempotency_key.encode()).hexdigest();fingerprint=_digest({'plan_id':pid,'body':body})
  with self._lock:
   old=self._doc['idempotency'].get(key)
   if old:
    if old['fingerprint']!=fingerprint:_fail('idempotency_conflict','Idempotency-Key already belongs to a different request')
    return {'accepted':True,'reused':True,'job':self._job_view(self._doc['jobs'][old['job_id']])}
   plan=self._doc['plans'].get(pid)
   if not plan:_fail('unknown_plan','Unknown plan',404)
   if plan.get('job_id'):_fail('plan_consumed','Plan already executed; reuse its original Idempotency-Key')
   if plan['expires_at']<=time.time():_fail('plan_expired','Plan expired; create a fresh inspection')
   if plan['session_id']!=self._session:_fail('plan_session','Plan belongs to a previous engine session; replan')
   if body['plan_digest']!=plan['plan_digest'] or not isinstance(body['confirmation_token'],str) or not hmac.compare_digest(body['confirmation_token'],plan['confirmation_token']):
    _fail('plan_confirmation','Reviewed plan confirmation differs',403)
   if 'expected' in body and body['expected']!=plan['spec']['revisions']:_fail('revision_changed','Expected revisions differ')
   fresh,revisions=self._inspect(plan['adapter'],plan['request'])
   if not fresh['ready'] or not plan['spec']['ready'] or self._fixed(fresh)!=self._fixed(plan['spec']) or revisions!=plan['context_revisions']:
    _fail('plan_changed','Version/directory/binding/revisions or readiness changed; replan')
   if len(self._doc['jobs'])>=self.max_jobs:_fail('job_capacity','Durable job capacity reached')
   jid=uuid.uuid4().hex;now=time.time();spec=copy.deepcopy(plan['spec']);spec['job_id']=jid;spec['_job_id']=jid
   job={'job_id':jid,'plan_id':pid,'adapter':plan['adapter'],'request':copy.deepcopy(plan['request']),'spec':spec,
        'context_revisions':revisions,'status':'queued','phase':'queued','job_revision':0,'created_at':now,'updated_at':now,
        'progress':{},'result':None,'error':None,'committed':False,'cancel_requested':False,'cancel_effective':False,
        'cancel_disposition':None,'operation_performed':False,'requested_effects_complete':False}
   d=copy.deepcopy(self._doc);d['jobs'][jid]=job;d['plans'][pid]['job_id']=jid
   d['idempotency'][key]={'fingerprint':fingerprint,'job_id':jid,'plan_id':pid};self._commit(d)
   self._events[jid]=threading.Event();self._start_worker(jid)
   return {'accepted':True,'reused':False,'job':self._job_view(self._doc['jobs'][jid])}
 def _set(self,j,status,phase=None):
  if status not in STATUSES:_fail('status_contract','Unknown fixed job status',503)
  if j['status']!=status:j['job_revision']+=1
  j['status']=status;j['phase']=phase or status;j['updated_at']=time.time()
 def _start_worker(self,jid):
  t=threading.Thread(target=self._worker,args=(jid,),name='data-preparation-'+jid[:8],daemon=True)
  self._threads[jid]=t;t.start()
 def _cancel_check(self,jid):
  with self._lock:
   j=self._doc['jobs'][jid]
   if j.get('committed'):return False
   if self._events[jid].is_set():raise Cancelled('Cancellation requested at a safe checkpoint')
  return False
 def _emit(self,jid,progress):
  if not isinstance(progress,dict) or len(_json(progress))>16384 or set(progress)&{'status','job_revision','job_id'}:
   _fail('progress_contract','Bounded progress cannot override job status/revision',503)
  with self._lock:
   d=copy.deepcopy(self._doc);j=d['jobs'][jid]
   if j['status'] not in ACTIVE:return
   phase=progress.get('phase',j['phase'])
   if not isinstance(phase,str) or not 0<len(phase)<=100:_fail('progress_contract','Bounded progress phase required',503)
   j['phase']=phase;j['updated_at']=time.time();j['progress'].update(copy.deepcopy(progress))
   if len(_json(j['progress']))>32768:_fail('progress_contract','Accumulated progress exceeds bound',503)
   committed=progress.get('commit_complete') is True
   if committed:
    j['committed']=True;j['operation_performed']=True
    if j['status']=='cancel-requested':self._set(j,'running',phase);j['cancel_disposition']='too-late'
   now=time.monotonic();force=committed or 'checkpoint' in progress
   if force or now-self._last_progress.get(jid,0)>=self.progress_interval:
    self._commit(d);self._last_progress[jid]=now
   else:self._doc=d
 def _worker(self,jid):
  acquired=False
  try:
   while not self._slots.acquire(timeout=.1):self._cancel_check(jid)
   acquired=True
   with self._lock:
    self._cancel_check(jid);j=self._doc['jobs'][jid]
    fresh,revisions=self._inspect(j['adapter'],j['request'])
    if not fresh['ready'] or self._fixed(fresh)!=self._fixed(j['spec']) or revisions!=j['context_revisions']:
     _fail('plan_changed_before_run','Fixed plan identity changed before adapter execution')
    d=copy.deepcopy(self._doc);self._set(d['jobs'][jid],'running');d['jobs'][jid]['operation_performed']=None;self._commit(d)
    spec=copy.deepcopy(d['jobs'][jid]['spec']);adapter=self.adapters[j['adapter']]
   result=adapter.run(spec,lambda:self._cancel_check(jid),lambda p:self._emit(jid,p))
   if not isinstance(result,dict) or len(_json(result))>32768:_fail('result_contract','Adapter result must be bounded JSON',503)
   status=result.get('status')
   if status not in ('complete','awaiting-restart','blocked'):_fail('result_contract','Adapter must return explicit complete/awaiting-restart/blocked status',503)
   if status=='awaiting-restart' and (not isinstance(result.get('desired_binding_generation'),str) or not result['desired_binding_generation']):
    _fail('result_contract','Committed restart-pending result requires desired_binding_generation',503)
   with self._lock:
    d=copy.deepcopy(self._doc);j=d['jobs'][jid]
    committed=j.get('committed') or result.get('committed') is True or status=='awaiting-restart'
    if j['cancel_requested'] and not committed:
     self._set(j,'cancelled');j['cancel_effective']=True;j['cancel_disposition']='effective'
    else:
     self._set(j,status);j['committed']=bool(committed)
     if j['cancel_requested']:j['cancel_disposition']='too-late' if committed else 'not-applicable'
    j['result']=copy.deepcopy(result);j['requested_effects_complete']=j['status']=='complete'
    j['operation_performed']=True if committed or j['status']=='complete' else None
    self._commit(d)
  except Cancelled as e:
   with self._lock:
    d=copy.deepcopy(self._doc);j=d['jobs'][jid]
    if j.get('committed'):
     self._set(j,'failed');j['error']={'code':'cancel_after_commit','message':str(e)};j['operation_performed']=True;j['cancel_disposition']='too-late'
    else:
     self._set(j,'cancelled');j['cancel_requested']=True;j['cancel_effective']=True;j['cancel_disposition']='effective'
    self._commit(d)
  except Exception as e:
   with self._lock:
    d=copy.deepcopy(self._doc);j=d['jobs'][jid];self._set(j,'failed')
    j['error']={'code':getattr(e,'code','adapter_failed_after_commit' if j.get('committed') else 'adapter_failed'),'message':str(e)[:2048]}
    j['operation_performed']=True if j.get('committed') else None;j['requested_effects_complete']=False
    try:self._commit(d)
    except Exception:
     # Leave the last committed running/checkpoint state for restart recovery.
     # An in-memory persistence failure is never promoted to complete.
     self._doc['jobs'][jid]['status']='interrupted';self._doc['jobs'][jid]['phase']='persistence-failure'
     self._doc['jobs'][jid]['error']={'code':'persistence_failed','message':'Last committed checkpoint retained'}
  finally:
   if acquired:self._slots.release()
 def cancel(self,jid,expected_revision):
  with self._lock:
   j=self._doc['jobs'].get(jid)
   if not j:_fail('unknown_job','Unknown job',404)
   if j.get('committed') or j['status'] in ('complete','awaiting-restart'):
    return {'accepted':False,'cancel_effective':False,'cancel_disposition':'too-late','job':self._job_view(j)}
   if j['status'] in ('cancel-requested','cancelled'):
    return {'accepted':True,'cancel_effective':j['cancel_effective'],'cancel_disposition':j.get('cancel_disposition'),'job':self._job_view(j)}
   if j['status'] not in ACTIVE:
    return {'accepted':False,'cancel_effective':False,'cancel_disposition':'not-running','job':self._job_view(j)}
   if type(expected_revision) is not int or expected_revision!=j['job_revision']:_fail('job_revision','Job control state changed; refresh once')
   d=copy.deepcopy(self._doc);j=d['jobs'][jid];self._set(j,'cancel-requested');j['cancel_requested']=True;j['cancel_disposition']='requested';self._commit(d)
   self._events[jid].set()
   return {'accepted':True,'cancel_effective':False,'cancel_disposition':'requested','job':self._job_view(j)}
 def reconcile_pending(self):
  """Recover commit-before-emit only from same-job external commit evidence."""
  changed=[]
  with self._lock:
   context=self._context();active=context.get('active_receipt',context)
   committed=context.get('committed_receipt',{})
   if not isinstance(active,dict):active={}
   if not isinstance(committed,dict):committed={}
   for jid,old in list(self._doc['jobs'].items()):
    if old['status'] not in ('awaiting-restart','interrupted','failed','cancelled'):continue
    result=old.get('result') or {};known=result.get('desired_binding_generation')
    commit_match=committed.get('job_id')==jid
    active_match=active.get('job_id')==jid
    if old['status']!='awaiting-restart' and not commit_match and not active_match:continue
    callback=getattr(self.adapters.get(old['adapter']),'reconcile',None)
    if not callable(callback):continue
    verdict=callback(copy.deepcopy(old['spec']),copy.deepcopy(result),copy.deepcopy(context))
    if verdict is None:continue
    if not isinstance(verdict,dict) or len(_json(verdict))>32768 or verdict.get('status') not in ('complete','awaiting-restart','failed'):
     _fail('reconcile_contract','Reconcile must return None, complete, committed awaiting-restart or evidenced activation failure',503)
    desired=verdict.get('desired_binding_generation') or known
    evidence_generation=committed.get('desired_binding_generation')
    commit_verified=commit_match and bool(desired) and evidence_generation==desired
    work=old['spec'].get('work',{})
    no_binding_change=(isinstance(work,dict) and work.get('requires_restart') is False and
                       committed.get('restart_required') is False and commit_match and
                       verdict.get('workspace_binding_changed') is False)
    nonactivating=old['spec']['binding_effect'] in ('register-only','none') or no_binding_change
    if verdict['status']=='failed':
     failures=active.get('failures')
     failed_active=(active_match and bool(desired) and active.get('active_binding_generation')==desired and
                    active.get('verified') is False and isinstance(failures,list) and bool(failures))
     if not (commit_verified and failed_active and verdict.get('committed') is True and
             isinstance(verdict.get('error'),dict)):continue
    elif verdict['status']=='awaiting-restart':
     if verdict.get('committed') is not True or not commit_verified:continue
    else:
     required=verdict.get('required_profiles',result.get('required_profiles',old['spec'].get('required_profiles',[])))
     if not isinstance(required,list) or any(not isinstance(x,str) for x in required):
      _fail('reconcile_contract','required_profiles must be a string list',503)
     verified=active.get('verified_profiles',[])
     if isinstance(verified,dict):verified=[k for k,v in verified.items() if v is True]
     query_verified=(active_match and bool(desired) and active.get('active_binding_generation')==desired and
                     isinstance(verified,list) and all(isinstance(x,str) for x in verified) and set(required)<=set(verified))
     # Register-only/none needs an explicit own commit receipt, never query proof.
     if not query_verified and not (nonactivating and commit_match and
                                  (not desired or evidence_generation==desired)):continue
    d=copy.deepcopy(self._doc);j=d['jobs'][jid];previous_error=j.get('error')
    self._set(j,verdict['status']);merged=copy.deepcopy(result);merged.update(verdict)
    if desired:merged['desired_binding_generation']=desired
    j['result']=merged;j['error']=copy.deepcopy(verdict['error']) if verdict['status']=='failed' else None;j['committed']=True;j['operation_performed']=True
    j['requested_effects_complete']=j['status']=='complete'
    if previous_error and previous_error!=j['error']:j['recovered_from_error']=previous_error
    if j['cancel_requested']:j['cancel_effective']=False;j['cancel_disposition']='too-late'
    j['reconcile_evidence']={'job_id':jid,'desired_binding_generation':desired,
                            'commit_receipt_matched':commit_match,'active_receipt_matched':active_match}
    if (j['status']==old['status'] and j['result']==old.get('result') and j['error']==old.get('error') and
        j['committed']==old.get('committed') and j['requested_effects_complete']==old.get('requested_effects_complete')):continue
    self._commit(d);changed.append(jid)
  return changed
 def job(self,jid,reconcile=True):
  if not re.fullmatch('[0-9a-f]{32}',str(jid)):_fail('unknown_job','Unknown job',404)
  with self._lock:
   if jid not in self._doc['jobs']:_fail('unknown_job','Unknown job',404)
  if reconcile:self.reconcile_pending()
  with self._lock:
   if jid not in self._doc['jobs']:_fail('unknown_job','Job left the active history',404)
   return self._job_view(self._doc['jobs'][jid])
 def capabilities(self):
  self.reconcile_pending()
  with self._lock:
   jobs=sorted(self._doc['jobs'].values(),key=lambda j:j['created_at'],reverse=True)
   active=[self._job_view(j) for j in jobs if j['status'] in ACTIVE or j['status']=='awaiting-restart']
   recoverable=[self._job_view(j) for j in jobs if j['status'] in ('interrupted','failed','blocked')]
   return {'schema':'data-preparation-capabilities-v1','csrf_token':self._csrf,'session_id':self._session,
           'statuses':sorted(STATUSES),'adapters':{k:self._caps(k) for k in self.adapters},
           'active_jobs':active[:16],'active_job_count':len(active),
           'recoverable_jobs':recoverable[:16],'recoverable_job_count':len(recoverable),
           'jobs':[self._job_view(j) for j in jobs[:16]],'total_jobs':len(jobs),
           'revisions':self._context().get('revisions',{}),
           'limits':{'max_jobs':self.max_jobs,'max_plans':self.max_plans,'max_request_bytes':self.max_request,
                     'max_state_bytes':self.max_state,'max_disk_bytes':self.max_disk},
           'software_writes':False,'real_component_acceptance_claimed':False}
 def _security(self,method,headers,client):
  h={}
  for k,v in (headers or {}).items():
   key=str(k).casefold()
   if key in h:_fail('duplicate_header','Duplicate normalized header',400)
   h[key]=v
  if client!='127.0.0.1' or h.get('host')!=self.host or h.get('origin') not in (None,self.origin):
   _fail('origin','Exact local Host/Origin required',403)
  if method=='POST':
   if h.get('origin')!=self.origin:_fail('origin','Explicit same-origin POST required',403)
   if h.get('transfer-encoding') or h.get('content-type','').split(';')[0].strip()!='application/json':
    _fail('json_transport','Bounded ordinary JSON POST required',400)
   csrf=h.get('x-package-csrf','')
   if not isinstance(csrf,str) or not hmac.compare_digest(csrf,self._csrf):_fail('csrf','Current local session CSRF required',403)
  return h
 def route(self,method,path,headers=None,body=None,client='127.0.0.1'):
  """Return HTTPResponse; malformed/unauthorized requests never create metadata."""
  try:
   if self._closed:_fail('engine_closed','Engine closed',503)
   if method not in ('GET','POST'):_fail('method','Only GET/POST supported',405)
   h=self._security(method,headers,client);p=urlsplit(path)
   if p.scheme or p.netloc or p.query or p.fragment or len(path)>2048 or not p.path.startswith(PREFIX+'/'):
    _fail('route','Ordinary query-free data-preparation route required',400)
   payload=None
   if method=='POST':
    if isinstance(body,(bytes,bytearray,str)):
     raw=body.encode('utf8') if isinstance(body,str) else bytes(body)
     if not 0<len(raw)<=self.max_request:_fail('request_bound','JSON body size outside bound',413)
     if 'content-length' in h:
      try:declared=int(h['content-length'])
      except (TypeError,ValueError):_fail('content_length','Invalid Content-Length',400)
      if declared!=len(raw):_fail('content_length','Content-Length differs from body',400)
     payload=_decode(raw)
    elif isinstance(body,dict):
     if len(_json(body))>self.max_request:_fail('request_bound','JSON body exceeds bound',413)
     payload=copy.deepcopy(body)
    else:_fail('json_object','JSON body object required',400)
    if not isinstance(payload,dict):_fail('json_object','JSON body object required',400)
   elif body not in (None,b'',''):_fail('get_body','GET body refused',400)
   suffix=p.path[len(PREFIX):]
   if method=='GET' and suffix=='/capabilities':return HTTPResponse(200,self.capabilities())
   if method=='POST' and suffix=='/plans':
    if set(payload)!={'adapter','request'} or not isinstance(payload['adapter'],str) or not isinstance(payload['request'],dict):
     _fail('plan_request','Expected adapter plus request object',400)
    return HTTPResponse(201,self.create_plan(payload['adapter'],payload['request']))
   match=re.fullmatch(r'/plans/([0-9a-f]{32})/execute',suffix)
   if method=='POST' and match:return HTTPResponse(202,self.execute(match[1],payload,h.get('idempotency-key')))
   match=re.fullmatch(r'/jobs/([0-9a-f]{32})',suffix)
   if method=='GET' and match:return HTTPResponse(200,self.job(match[1]))
   match=re.fullmatch(r'/jobs/([0-9a-f]{32})/cancel',suffix)
   if method=='POST' and match:
    if set(payload)!={'job_revision'}:_fail('cancel_request','Exact job_revision required',400)
    result=self.cancel(match[1],payload['job_revision']);return HTTPResponse(202 if result['accepted'] and not result['cancel_effective'] else 200,result)
   _fail('unknown_route','Unknown data-preparation route',404)
  except TaskError as e:
   return HTTPResponse(e.status,{'error':str(e),'code':e.code,'operation_performed':False,
             'not_a_negative_result':True,'source_files_modified':False,'software_files_modified':False})
  except Exception as e:
   return HTTPResponse(503,{'error':str(e)[:2048],'code':'engine_error','operation_performed':None,
             'not_a_negative_result':True,'source_files_modified':False,'software_files_modified':False})
 def handle(self,h):
  p=urlsplit(h.path)
  if not p.path.startswith(PREFIX+'/'):return False
  body=None
  try:
   for key in ('Host','Origin','Content-Length','Content-Type','X-Package-CSRF','Idempotency-Key'):
    if len(h.headers.get_all(key,[]))>1:_fail('duplicate_header','Duplicate HTTP control header',400)
   # Origin/CSRF preflight precedes even body processing and any state access.
   self._security(h.command,dict(h.headers),h.client_address[0])
   if h.command=='POST':
    try:n=int(h.headers.get('Content-Length','0'))
    except ValueError:_fail('content_length','Invalid Content-Length',400)
    if not 0<n<=self.max_request:_fail('request_bound','Bounded Content-Length required',413)
    body=h.rfile.read(n)
    if len(body)!=n:_fail('content_length','Incomplete JSON body',400)
   response=self.route(h.command,h.path,dict(h.headers),body,h.client_address[0])
  except TaskError as e:response=HTTPResponse(e.status,{'error':str(e),'code':e.code,'operation_performed':False,'not_a_negative_result':True})
  raw=_json(response.body)
  try:
   h.send_response(response.status);h.send_header('Content-Type','application/json; charset=utf-8')
   h.send_header('Content-Length',str(len(raw)));h.send_header('Cache-Control','no-store');h.send_header('X-Content-Type-Options','nosniff')
   h.end_headers();h.wfile.write(raw)
  except (BrokenPipeError,ConnectionResetError):pass
  return True
 def close(self,timeout=2):
  with self._lock:
   if self._closed:return
   for jid,t in list(self._threads.items()):
    if t.is_alive():
     j=self._doc['jobs'][jid]
     if not j.get('committed') and j['status'] in ACTIVE:self.cancel(jid,j['job_revision'])
  deadline=time.monotonic()+timeout
  for t in list(self._threads.values()):t.join(max(0,deadline-time.monotonic()))
  if any(t.is_alive() for t in self._threads.values()):_fail('worker_active','Worker still active; do not reopen this state root yet')
  with self._lock:
   if self._lease:
    f=self._lease;f.seek(0)
    try:
     if os.name=='nt':
      import msvcrt
      msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
     else:
      import fcntl
      fcntl.flock(f.fileno(),fcntl.LOCK_UN)
    finally:f.close();self._lease=None
   self._closed=True
 def __enter__(self):return self
 def __exit__(self,*args):self.close()
