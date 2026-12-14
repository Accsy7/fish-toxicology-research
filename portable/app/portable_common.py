"""Exact explicit material bindings; no implicit old-package code/runtime access."""
from pathlib import Path
import ctypes,hashlib,json,os,stat,sys
ROOT=Path(__file__).absolute().parent
RAW_STAT=os.stat
def lp(p):
 raw=os.fspath(p)
 return '\\\\?\\'+os.path.abspath(raw)if os.name=='nt'and not raw.startswith('\\\\?\\')and len(raw)>240 else raw
def normal(value):
 raw=os.fsdecode(value)
 if raw.startswith('\\\\?\\'):
  raw=raw[4:]
  if len(raw)<3 or raw[1:3]!=':\\'or '..'in raw.replace('\\','/').split('/'):raise PermissionError('Unsupported native path')
 text=raw.replace('\\','/').casefold()
 if text.startswith('//')or '~'in text or 'codex-data-staging'in text:raise PermissionError('Forbidden lexical path before access')
 return Path(os.path.abspath(raw))
def safe(value):
 p=normal(value)
 for q in reversed((p,*p.parents)):
  try:s=RAW_STAT(lp(q),follow_symlinks=False)
  except FileNotFoundError:continue
  if stat.S_ISLNK(s.st_mode)or getattr(s,'st_file_attributes',0)&0x400:raise PermissionError('Reparse alias refused')
  if stat.S_ISREG(s.st_mode)and s.st_nlink!=1:raise PermissionError('Hard-linked member refused')
 return p
def member(root,value):
 text=str(value).replace('\\','/')
 if ':'in text or text.startswith('/')or '..'in text.split('/'):raise PermissionError('Relative member required')
 return safe(root/text)
def rd(p):return json.loads(safe(p).read_text('utf-8-sig'))
def sha(p):
 with open(lp(safe(p)),'rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def ident(p):
 p=safe(p);s=RAW_STAT(lp(p),follow_symlinks=False)
 out={'bytes':s.st_size,'mtime_ns':s.st_mtime_ns,'ctime_ns':s.st_ctime_ns,'file_id':s.st_ino,'device':s.st_dev,'links':s.st_nlink}
 from ctypes import wintypes as W
 class Basic(ctypes.Structure):_fields_=[('creation',ctypes.c_longlong),('access',ctypes.c_longlong),('write',ctypes.c_longlong),('change',ctypes.c_longlong),('attrs',W.DWORD)]
 k=ctypes.WinDLL('kernel32',use_last_error=True);k.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE];k.CreateFileW.restype=W.HANDLE;k.GetFileInformationByHandleEx.argtypes=[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD];k.CloseHandle.argtypes=[W.HANDLE]
 h=k.CreateFileW(lp(p),0x80,7,None,3,0x200000,None)
 if h==ctypes.c_void_p(-1).value:raise OSError('NTFS identity handle unavailable')
 try:
  b=Basic()
  if not k.GetFileInformationByHandleEx(h,0,ctypes.byref(b),ctypes.sizeof(b)):raise OSError('NTFS ChangeTime unavailable')
  out['change_time_100ns']=b.change
 finally:k.CloseHandle(h)
 return out
def verify_bindings(bindings,expected,cache):
 if set(bindings)!=set(expected):raise ValueError('Exactly the four declared material bindings are required')
 result={};fresh=0;reused=0
 for relative,pin in expected.items():
  row=bindings[relative];p=safe(row['path'])
  if row['bytes']!=pin['bytes']or row['sha256']!=pin['sha256']:raise ValueError('Binding version/SHA differs from selected ECOTOX version')
  if not p.is_file():raise FileNotFoundError('Selected material missing: '+str(p))
  before=ident(p)
  if before['bytes']!=pin['bytes']:raise ValueError('Selected material size differs: '+relative)
  old=cache.get(str(p),{})
  if old.get('verified_sha256')==pin['sha256']and old.get('identity')==before:reused+=1
  else:
   if sha(p)!=pin['sha256']:raise ValueError('Selected material damaged: '+relative)
   fresh+=1
  if ident(p)!=before:raise OSError('Material changed during verification')
  result[str(p)]={'verified_sha256':pin['sha256'],'identity':before}
 return result,{'fresh_material_full_SHA_files':fresh,'matching_prior_full_SHA_and_strong_NTFS_identity_reused':reused,'material_bytes':sum(x['bytes']for x in expected.values()),'cache_is_local_accelerator_not_OS_sandbox':True}
