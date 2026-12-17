"""Attach material from previous installs using only the current executable's readers."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
if os.name == 'nt':
    import winreg

from data_preparation import TaskError

import portable_common as C

NAME = 'FishToxicology-Library'
REGISTRY = r'Software\FishToxicology\KnownLibraries'
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError, TaskError, RecursionError)
SCHEMA = 'fish-portable-installation-v1'


def load(path, limit=32*1024**2):
    path = C.safe(path)
    if path.stat().st_size > limit:
        raise ValueError('资料登记文件过大')
    with path.open('rb') as stream:
        raw = stream.read(limit+1)
        if len(raw)>limit:
            raise ValueError('资料登记文件过大')
        obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError('资料登记格式不符')
    return obj


def optional(path):
    try:
        return load(path)
    except ERRORS:
        return {}


def save(path, value):
    path = C.safe(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf8') as stream:
        tmp = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, separators=(',',':'))
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def registry_paths():
    if os.name != 'nt' or os.environ.get('FISH_ISOLATED_LIBRARY_QA') == '1':
        return []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY) as key:
            return [Path(value) for _,value,typ in (winreg.EnumValue(key,i) for i in range(min(128,winreg.QueryInfoKey(key)[1])))
                    if typ == winreg.REG_SZ and Path(value).is_absolute()]
    except OSError:
        return []


def remember(path):
    if os.name != 'nt' or os.environ.get('FISH_ISOLATED_LIBRARY_QA') == '1':
        return
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REGISTRY) as key:
            name = hashlib.sha256(str(path).casefold().encode()).hexdigest()
            winreg.SetValueEx(key,name,0,winreg.REG_SZ,str(path))
    except OSError:
        pass


def installation(path):
    doc = optional(path/'user/config/installation.json')
    return doc if doc.get('schema') == SCHEMA else {}


def is_library(path):
    return optional(path/'.fish-intake.json').get('schema') == 'fish-whole-library-intake-v1'


def nearby(home):
    candidates = [home, home.parent, home.parent/'FishToxicology', home.parent.parent/'FishToxicology']
    for parent in (home.parent, home.parent.parent):
        if parent == parent.parent:
            continue
        try:
            with os.scandir(C.safe(parent)) as entries:
                for i,entry in enumerate(entries):
                    if i >= 256:
                        break
                    if entry.is_dir(follow_symlinks=False):
                        child = Path(entry.path)
                        candidates.append(child/'FishToxicology')
                        if child.name.casefold().startswith('fishtoxicology'):
                            candidates.append(child)
        except ERRORS:
            continue
    return list(dict.fromkeys(candidates))


def library_roots(owner, cfg):
    if is_library(owner):
        return [owner]
    roots = [owner/NAME]
    # An installation may have used a different volume for its downloads.
    try:
        history = C.safe(owner/'runtime/whole-library-reports')
        if history.is_dir():
            reports = sorted(history.glob('*.json'), key=lambda p:p.stat().st_mtime_ns, reverse=True)[:12]
            for report in reports:
                doc = optional(report)
                directories = doc.get('directories')
                for value in (doc.get('target'),directories.get('target') if isinstance(directories,dict) else None):
                    if isinstance(value,str) and Path(value).is_absolute():
                        roots.append(Path(value))
    except ERRORS:
        pass
    return [p for p in dict.fromkeys(roots) if is_library(p)]


def safe_location(root, value):
    p = Path(value)
    return C.safe(p if p.is_absolute() else root/p)


def base_maps(owner, cfg, roots, rows):
    locations = cfg.get('material_locations',{})
    layouts = []
    if cfg and isinstance(locations,dict):
        default = safe_location(owner,cfg.get('data_directory','data'))
        layouts.append((default,locations,owner))
    for root in roots:
        for name in ('base-data','public-base-data','prepared-materials',''):
            d = root/name
            if C.safe(d/'data/fish.sqlite3').is_file():
                extra = {'data/molecular/identities/DSSTox-aliases.parquet':str(root/'prepared-materials/data/molecular/identities/DSSTox-aliases.parquet')} if name=='public-base-data' else {}
                layouts.append((d,extra,owner))
    for folder,mapping,parent in layouts:
        paths = {}
        for rel,row in rows.items():
            try:
                p = safe_location(parent,mapping[rel]) if rel in mapping else C.member(folder,rel)
                if p.is_file() and p.stat().st_size == row['bytes']:
                    paths[rel] = str(p)
            except ERRORS:
                continue
        yield paths


class Verification:
    def __init__(self,home,run,cancel=lambda:None):
        self.cancel = cancel
        self.cache = home/'runtime/verification/discovered-files.json'
        try:
            self.previous = load(self.cache, 128*1024**2)
        except ERRORS:
            self.previous = {}
        self.checked = {}
        self.hashed = 0
        self.reused = 0
        self.progress = home/'runtime'/('discovery-'+run+'.progress') if run else None
        self.last = 0

    def pulse(self):
        self.cancel()
        now=time.monotonic()
        if now-self.last>2:
            if self.progress:
                self.progress.touch()
            self.last=now

    def file(self,path,size,digest):
        path=C.safe(path)
        identity=C.ident(path)
        if identity['bytes']!=size or not re.fullmatch('[a-f0-9]{64}',digest):
            raise ValueError('文件版本不符：'+path.name)
        record={'identity':identity,'verified_sha256':digest}
        self.pulse()
        if self.checked.get(str(path)) == record:
            return
        if self.previous.get(str(path))!=record:
            sha=hashlib.sha256()
            with path.open('rb') as stream:
                while chunk:=stream.read(8*1024**2):
                    sha.update(chunk)
                    self.pulse()
            if sha.hexdigest()!=digest or C.ident(path)!=identity:
                raise ValueError('文件校验未通过：'+path.name)
            self.hashed += 1
        else:
            self.reused += 1
        self.checked[str(path)]=record


def synonym_options(owner,roots):
    pointer = optional(owner/'user/config/pubchem-synonyms-current.json')
    if pointer and Path(pointer.get('binding','')).is_absolute():
        bound=C.safe(pointer['binding'])
        if bound.is_file():
            yield bound,pointer
    for root in roots:
        folder=C.safe(root/'current-pubchem-synonyms')
        if folder.is_dir():
            for directory in folder.iterdir():
                if re.fullmatch('[0-9a-f]{32}',directory.name):
                    path=C.safe(directory/'query/synonym-binding.json')
                    if path.is_file():
                        yield path,{}


def check_synonyms(bp,pin,verify):
    md5=bp.parent.parent.name
    if bp.name!='synonym-binding.json' or bp.parent.name!='query' or bp.parents[2].name!='current-pubchem-synonyms' or not re.fullmatch('[a-f0-9]{32}',md5):
        raise ValueError('同义词登记路径不符')
    doc=load(bp)
    sha=C.sha(bp)
    src=doc['source_original_sha256']
    expected=dict(binding=str(bp),binding_sha256=sha,source_sha256=src,source_md5=md5)
    if (pin and any(pin.get(k)!=v for k,v in expected.items())) or doc.get('schema')!='rebuilt-source-synonym-index-binding-v1' or doc.get('index_root')!='index' or doc.get('file_ledger')!='synonym-index-ledger.jsonl.gz':
        raise ValueError('同义词索引版本不兼容')
    if not re.fullmatch('[a-f0-9]{64}',src) or not 0<doc['files']<=131072 or not doc['source_rows']>0:
        raise ValueError('同义词索引清单无效')
    ledger=C.safe(bp.parent/doc['file_ledger'])
    verify.file(ledger,ledger.stat().st_size,doc['file_ledger_sha256'])
    seen=set()
    total=0
    with gzip.open(ledger,'rt',encoding='utf8') as stream:
        while line := stream.readline(4097):
            if len(line)>4096:
                raise ValueError('同义词清单行过长')
            row=json.loads(line)
            rel=row['relative_path']
            if not re.fullmatch(r'bucket=[a-f0-9]{2}/data_[0-9]+\.parquet',rel) or rel in seen or len(seen)>=doc['files']:
                raise ValueError('同义词分桶清单无效')
            seen.add(rel)
            verify.file(C.member(bp.parent/'index',rel),row['bytes'],row['sha256'])
            total+=row['bytes']
    if len(seen)!=doc['files'] or total!=doc['bytes'] or C.sha(bp)!=sha:
        raise ValueError('同义词分桶不完整')
    return expected


def preference(home):
    value=optional(home/'user/config/library-source.json').get('directory')
    if isinstance(value,str) and Path(value).is_absolute():
        return Path(value)
    return None


def libraries(home):
    """Return each marked root once. Keep every owner that may have receipts."""
    preferred=preference(home)
    owners=[preferred] if preferred else nearby(home)+registry_paths()
    found={}
    for owner in dict.fromkeys(owners):
        try:
            for root in library_roots(owner, {}):
                found.setdefault(root, []).append(owner)
        except ERRORS:
            continue
    # Choosing a library directly should still allow its parent's receipts.
    for root, owners in found.items():
        if root.name.casefold()==NAME.casefold() and root.parent not in owners:
            owners.append(root.parent)
        if home not in owners:
            owners.append(home)
    return found


def remember_choice(home, root):
    save(home/'user/config/library-source.json', {'directory':str(root)})


def component_active(home, key):
    """Check which installation the reader pointer belongs to, without reading its data."""
    from library_repair import FOLDERS
    pointers={'pubchem':'pubchem-current-reader.json','pathways':'pathways-current-reader.json',
              'ecotox':'ecotox-current-reader.json','bioassay':'pubchem-bioassay-current.json'}
    doc = optional(home/'user/config'/pointers[key])
    try:
        root = Path(doc['folder' if key=='ecotox' else 'root'])
        if not root.is_absolute() or root.parent.name!=FOLDERS[key] or not re.fullmatch('[a-f0-9]{64}',root.name):
            return False
        selected = preference(home)
        if selected and root.parent.parent not in library_roots(selected,{}):
            return False
        required={'pubchem':'snapshot.json','ecotox':'receipt.json',
                  'bioassay':'query-v1/receipt.json','pathways':'generation.json'}
        return C.safe(root/required[key]).is_file()
    except ERRORS:
        return False


def selected_pin(home):
    """Only serve the verified pointer for the selected location."""
    config = home/'user/config'
    selected = preference(home)
    pin = optional(config/'discovered-synonyms.json')
    try:
        bp = Path(pin['binding'])
        if not bp.is_absolute() or bp.name!='synonym-binding.json' or len(bp.parents)<4:
            return {}
        if selected and bp.parents[3] not in library_roots(selected, {}):
            return {}
        if (bp.parent.name=='query' and bp.parents[2].name=='current-pubchem-synonyms'
                and bp.parents[1].name==pin['source_md5'] and C.sha(bp)==pin['binding_sha256']):
            return pin
    except ERRORS:
        pass
    return {}


def validated_base(owners, roots, rows, verify, home=None, settings=None, *, strict=True):
    """Verify a complete mapping in one layout. Never splice unrelated partial bases."""
    best = 0
    failure = None
    seen = set()
    for owner in owners:
        cfg = settings if owner==home and settings else installation(owner)
        try:
            for paths in base_maps(owner, cfg, roots, rows):
                if strict and any(not any(Path(p).is_relative_to(root) for root in roots)
                                  for p in paths.values()):
                    continue
                best = max(best, len(paths))
                signature = tuple(paths.values())
                if not paths or len(paths)!=len(rows) or signature in seen:
                    continue
                seen.add(signature)
                try:
                    for rel,path in paths.items():
                        verify.file(path, rows[rel]['bytes'], rows[rel]['sha256'])
                    return paths, '已接入基础库'
                except ERRORS as exc:
                    failure = '基础库校验失败：'+str(exc)
        except ERRORS:
            continue
    return {}, failure or f'基础库文件匹配 {best}/{len(rows)} 项'


def attach(home,settings,catalog,run):
    rows = {r.get('virtual_path',r['path']):r for r in catalog['files']
            if r['mode']=='explicit-readonly-material' and 'base' in r['components']}
    verify = Verification(home,run)
    selected = preference(home)
    found = libraries(home)
    status = {'base':'未发现完整基础库','synonyms':'未发现完整同义词索引'}
    adopted, pin = {}, {}
    roots = list(found)
    if len(roots)>1:
        status['base'] = status['synonyms'] = '发现多个资料库，请在检查并补齐时选择一个'
    elif selected and not roots and not installation(selected):
        status['base'] = status['synonyms'] = '已选资料库已移动，请重新选择位置'
    else:
        owners = found[roots[0]] if roots else [selected or home]
        adopted, status['base'] = validated_base(
            owners, roots, rows, verify, home, settings, strict=bool(roots))
        if roots:
            status['directory'] = str(roots[0])
        if adopted:
            status['base_id'] = mapping_id(adopted)
        options = {}
        for owner in owners:
            try:
                for bp, _ in synonym_options(owner, roots):
                    if len(bp.parents)>=4 and (not roots or bp.parents[3] in roots):
                        options[bp] = None
            except ERRORS:
                continue
        if len(options)>1:
            status['synonyms'] = '有多版同义词索引，请指定要使用的版本'
        elif options:
            try:
                pin = check_synonyms(next(iter(options)), {}, verify)
                status['synonyms'] = '已接入同义词索引'
            except ERRORS as exc:
                status['synonyms'] = '同义词索引校验失败：'+str(exc)
        if (adopted or pin) and roots:
            remember(roots[0])
    save(home/'user/config/discovered-synonyms.json', pin)
    save(verify.cache, verify.checked)
    status['verification']={'hashed':verify.hashed,'reused':verify.reused}
    save(home/'runtime/library-discovery.json',status)
    return adopted,verify.checked


def mapping_id(mapping):
    return hashlib.sha256(json.dumps(mapping, sort_keys=True).encode()).hexdigest()
