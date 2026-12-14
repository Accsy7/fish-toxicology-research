"""Prepared publisher/restore helpers. No large work occurs on import.
Archives remain standard ZIP_STORED / tar.gz. Root supplies the sole stage budget gate.
"""
from pathlib import Path, PurePosixPath
from contextlib import contextmanager, ExitStack
import ctypes, gzip, hashlib, io, json, math, os, shutil, stat, struct, tarfile, uuid, zipfile

BLOCK = 1024 * 1024
SEGMENT = 512 * BLOCK
RESERVE = 15 * 1024**3

def enc(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode('utf8')

def native(path):
    value = str(path)
    if os.name == 'nt':
        if value.startswith(('\\\\', '//')) or not Path(value).is_absolute() or len(Path(value).drive) != 2:
            raise PermissionError('Ordinary absolute drive path required')
        return '\\\\?\\' + value
    return value

def safe(path):
    value = os.fspath(path)
    if value.startswith(('\\\\', '//')):
        raise PermissionError('UNC/device namespace input refused')
    p = Path(os.path.abspath(value))
    for part in (p, *p.parents):
        try:
            s = os.lstat(native(part))
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400:
            raise PermissionError('Links/reparse points refused')
    return p

def member(name):
    if not isinstance(name, str) or '\\' in name or ':' in name:
        raise ValueError('Noncanonical target path')
    parts = name.split('/')
    if not parts or any(x in ('', '.', '..') or x.rstrip(' .') != x for x in parts):
        raise ValueError('Noncanonical target path')
    for x in parts:
        if any(ord(c) < 32 or c in '<>"|?*' for c in x):
            raise ValueError('Unsafe target path')
        if x.split('.')[0].upper() in {'CON','PRN','AUX','NUL'} | {f'{q}{i}' for q in ('COM','LPT') for i in range(1,10)}:
            raise ValueError('Reserved path')
    return name

@contextmanager
def directories(paths):
    """Deny ancestor rename/delete while the owned operation is in progress."""
    handles = []
    if os.name != 'nt':
        yield
        return
    from ctypes import wintypes as W
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
    create.restype = W.HANDLE
    kernel.CloseHandle.argtypes = [W.HANDLE]
    try:
        for p in sorted(set(paths), key=lambda x:len(str(x))):
            handle = create(native(safe(p)), 0x80, 3, None, 3, 0x02000000|0x00200000, None)
            if handle == W.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
        yield
    finally:
        for handle in reversed(handles):
            kernel.CloseHandle(handle)

def identity(path):
    s = os.stat(native(safe(path)))
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise PermissionError('Single-link regular file required')
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink)

@contextmanager
def protected(path):
    p = safe(path)
    before = identity(p)
    with directories(p.parents):
        if os.name == 'nt':
            import msvcrt
            from ctypes import wintypes as W
            create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
            create.argtypes = [W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
            create.restype = W.HANDLE
            handle = create(native(p), 0x80000000, 1, None, 3, 0x80, None)
            if handle == W.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_RDONLY|os.O_BINARY)
            except BaseException:
                ctypes.WinDLL('kernel32').CloseHandle(handle)
                raise
            stream = os.fdopen(fd, 'rb')
        else:
            stream = open(native(p), 'rb')
        try:
            if identity(p) != before:
                raise ValueError('Input changed before read')
            yield stream
            if identity(p) != before:
                raise ValueError('Input changed during read')
        finally:
            stream.close()

def digest(stream):
    h = hashlib.sha256()
    count = 0
    for block in iter(lambda:stream.read(BLOCK), b''):
        h.update(block)
        count += len(block)
    return count, h.hexdigest()

class Budget:
    """Delegate every write to root's ONE shared gate; never write a budget ledger."""
    def __init__(self, before_write, local_limit, reserve=RESERVE):
        if not callable(before_write) or type(local_limit) is not int or local_limit <= 0:
            raise ValueError('Root shared budget callback and positive local ceiling required')
        self.before_write, self.limit, self.reserve = before_write, local_limit, reserve
        self.requested = 0

    def boundary(self):
        callback = getattr(self.before_write, 'boundary', None)
        if callback:
            callback()

    def admit(self, path, size):
        path = safe(path)
        if path.drive.upper() == 'D:':
            raise PermissionError('D payload writes forbidden')
        if self.requested + size > self.limit:
            raise OSError('Local write ceiling reached; partials retained')
        if shutil.disk_usage(path.anchor).free < self.reserve + size:
            raise OSError('Required free reserve reached; partials retained')
        # Root atomically admits/reserves against shared 14GiB including every other writer.
        self.before_write(size, str(path))
        self.requested += size

class Writer(io.RawIOBase):
    def __init__(self, raw, path, budget):
        self.raw, self.path, self.budget = raw, path, budget
    def writable(self): return True
    def seekable(self): return True
    def write(self, data):
        self.budget.admit(self.path, len(data))
        count = self.raw.write(data)
        if count != len(data):
            raise OSError('Short output write; partial retained')
        return count
    def tell(self): return self.raw.tell()
    def seek(self, *args): return self.raw.seek(*args)
    def flush(self):
        if not self.raw.closed: self.raw.flush()
    def fileno(self): return self.raw.fileno()

def new_json(path, value, budget):
    path = safe(path)
    if os.path.exists(native(path)):
        raise FileExistsError('Existing metadata retained')
    pending = path.with_name(path.name + '.' + uuid.uuid4().hex + '.partial')
    raw = enc(value)
    with open(native(pending), 'xb') as out:
        Writer(out, pending, budget).write(raw)
        out.flush()
        os.fsync(out.fileno())
    if os.path.exists(native(path)):
        raise FileExistsError('Metadata appeared during publication')
    os.rename(native(pending), native(path))

@contextmanager
def area(output):
    output = safe(output)
    parent = safe(output.parent)
    if not os.path.isdir(native(parent)):
        raise ValueError('Existing owned output parent required')
    with directories((parent, *parent.parents)):
        if not os.path.exists(native(output)):
            os.mkdir(native(output))
        safe(output)
        with directories([output]):
            yield output

class Segment(io.RawIOBase):
    def __init__(self, source, count, whole):
        self.source, self.left, self.whole = source, count, whole
        self.part = hashlib.sha256()
    def readable(self): return True
    def read(self, n=-1):
        if not self.left: return b''
        data = self.source.read(min(self.left, BLOCK if n < 0 else n))
        if not data: raise EOFError('Pinned source ended early')
        self.left -= len(data)
        self.part.update(data)
        self.whole.update(data)
        return data

def scan_tar(path, row):
    """Read back a standard per-file tar.gz and reconstruct exact segment pins."""
    component = {'name':Path(path).name, 'files':[]}
    whole = hashlib.sha256()
    offset = 0
    part = 0
    with protected(path) as source:
        size, component_sha = digest(source)
        component.update(bytes=size, sha256=component_sha)
        source.seek(0)
        with tarfile.open(fileobj=source, mode='r|gz') as tar:
            for item in tar:
                expected = row['path'] + f'.part-{part:04d}'
                n = min(SEGMENT, row['bytes'] - offset)
                if not item.isfile() or item.name != expected or item.size != n:
                    raise ValueError('Archive member differs from pinned segment layout')
                h = hashlib.sha256()
                count = 0
                with tar.extractfile(item) as incoming:
                    for b in iter(lambda:incoming.read(BLOCK), b''):
                        h.update(b); whole.update(b); count += len(b)
                if count != n:
                    raise ValueError('Archive segment incomplete')
                component['files'].append({'path':row['path'],'archive_path':expected,
                    'offset':offset,'bytes':n,'sha256':h.hexdigest(),
                    'file_bytes':row['bytes'],'file_sha256':row['sha256']})
                offset += n
                part += 1
    if offset != row['bytes'] or whole.hexdigest() != row['sha256'] or not part:
        raise ValueError('Archive reconstructed source identity differs')
    return component

def build_supplement(plan, output, budget, resume=False):
    """36 tar.gz objects; internal 512MiB segments, no intermediate data copy."""
    rows = plan['files']
    output = safe(output)
    if os.path.exists(native(output)) and not resume:
        raise FileExistsError('Explicit resume or a fresh output directory required')
    seen = set()
    for row in rows:
        name = member(row['path'])
        if name.casefold() in seen: raise ValueError('Duplicate target')
        seen.add(name.casefold())
        if row['bytes'] < 0 or len(row['sha256']) != 64: raise ValueError('Bad source pin')
        source = safe(row['source'])
        if source.is_relative_to(output) or output.is_relative_to(source):
            raise PermissionError('Source and output must be separate')
        if identity(source)[2] != row['bytes']: raise ValueError('Source size changed')
    with area(output) as outdir:
        plan_id = hashlib.sha256(enc(plan)).hexdigest()
        identity_file = outdir/'publisher-plan.json'
        if os.path.exists(native(identity_file)):
            if not resume: raise FileExistsError('Explicit resume required')
            with protected(identity_file) as src:
                if json.load(src).get('plan_sha256') != plan_id: raise ValueError('Different output plan')
        else:
            new_json(identity_file, {'plan_sha256':plan_id}, budget)
        components = []
        for index, row in enumerate(rows):
            budget.boundary()
            final = outdir/f'base-supplement-{index+1:04d}.tar.gz'
            checkpoint = final.with_name(final.name+'.verified.json')
            if os.path.exists(native(final)):
                if not resume: raise FileExistsError('Existing archive retained')
                if os.path.exists(native(checkpoint)):
                    with protected(checkpoint)as src: prior=json.load(src)
                    with protected(final)as archived:
                        if prior.get('plan_sha256')!=plan_id or tuple(prior.get('archive_identity',[]))!=identity(final):
                            raise ValueError('Completed archive identity changed; explicit recovery required')
                        component=prior['component']
                        if digest(archived)!=(component['bytes'],component['sha256']):
                            raise ValueError('Completed compressed archive SHA differs')
                    if component['name']!=final.name or component['bytes']!=identity(final)[2]:
                        raise ValueError('Completed archive receipt differs')
                else:
                    component=scan_tar(final,row)
                    new_json(checkpoint,{'plan_sha256':plan_id,'archive_identity':list(identity(final)),
                        'component':component,'verified_complete_archive_readback':True},budget)
                components.append(component)
                continue
            pending = final.with_name(final.name+'.'+uuid.uuid4().hex+'.partial')
            whole = hashlib.sha256()
            offset = part = 0
            with protected(row['source']) as source, open(native(pending),'xb') as raw:
                writer = Writer(raw, pending, budget)
                with gzip.GzipFile(filename='', mode='wb', fileobj=writer, mtime=0, compresslevel=6) as gz:
                    with tarfile.open(fileobj=gz, mode='w|', format=tarfile.PAX_FORMAT) as tar:
                        while offset < row['bytes'] or not part:
                            n = min(SEGMENT, row['bytes']-offset)
                            segment = Segment(source, n, whole)
                            info = tarfile.TarInfo(row['path']+f'.part-{part:04d}')
                            info.size, info.mode, info.mtime = n, 0o644, 0
                            tar.addfile(info, segment)
                            if segment.left: raise ValueError('Incomplete source segment')
                            offset += n
                            part += 1
                raw.flush(); os.fsync(raw.fileno())
            if whole.hexdigest() != row['sha256']:
                raise ValueError('Source SHA differs; partial retained')
            component = scan_tar(pending, row)
            if os.path.exists(native(final)): raise FileExistsError('Output appeared')
            os.rename(native(pending), native(final))
            component['name'] = final.name
            new_json(checkpoint,{'plan_sha256':plan_id,'archive_identity':list(identity(final)),
                'component':component,'verified_complete_archive_readback':True},budget)
            components.append(component)
        manifest = {'schema':'fish-release-manifest-v1','id':plan['id'],'version':plan['version'],
            'components':components,'data_components_for_client':components,
            'files':[{k:r[k]for k in ('path','bytes','sha256')}for r in rows],
            'archive_bytes':sum(c['bytes']for c in components),'archives_complete':True,
            'publication_ready':False,'input_was_built_data':True,'requires_user_rebuild':False}
        complete = outdir/'build-complete.json'
        if not os.path.exists(native(complete)):
            new_json(complete, manifest, budget)
        else:
            with protected(complete) as source:
                if json.load(source) != manifest: raise ValueError('Existing completion differs')
        budget.boundary()
        return manifest

def build_bundle(plan, output, budget):
    """Store original ZIP bytes unchanged; do not extract or recompress inner archives."""
    budget.boundary()
    final = safe(output)
    if os.path.exists(native(final)): raise FileExistsError('Existing bundle retained')
    with directories((final.parent,*final.parent.parents)):
        pending = final.with_name(final.name+'.'+uuid.uuid4().hex+'.partial')
        with open(native(pending),'xb') as raw:
            with zipfile.ZipFile(Writer(raw,pending,budget), 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as outer:
                for item in plan['archives']:
                    before = identity(item['path'])
                    if before[2] != item['bytes']: raise ValueError('ZIP input size differs')
                    h = hashlib.sha256()
                    with protected(item['path']) as source, outer.open(member(item['member_name']),'w',force_zip64=False) as target:
                        for block in iter(lambda:source.read(BLOCK),b''):
                            h.update(block); target.write(block)
                    if h.hexdigest() != item['sha256']:
                        raise ValueError('Original ZIP SHA differs; partial retained')
                outer.writestr('metadata/inner-archive-index.json',enc([
                    {k:x[k]for k in ('id','member_name','bytes','sha256')}for x in plan['archives']]))
            raw.flush(); os.fsync(raw.fileno())
        with protected(pending) as source:
            size, pin = digest(source)
            source.seek(0)
            with zipfile.ZipFile(source) as outer:
                for item in plan['archives']:
                    info = outer.getinfo(item['member_name'])
                    if info.compress_type != zipfile.ZIP_STORED or info.file_size != item['bytes']:
                        raise ValueError('Bundle member differs')
                    with outer.open(info) as incoming:
                        if digest(incoming) != (item['bytes'], item['sha256']):
                            raise ValueError('Inner archive readback differs')
        if os.path.exists(native(final)): raise FileExistsError('Bundle appeared')
        os.rename(native(pending),native(final))
        budget.boundary()
        return {'name':final.name,'bytes':size,'sha256':pin,'kind':'stored-zip-container'}

class Slice(io.RawIOBase):
    """Seekable bounded view of a STORED member, without extracting nested ZIP bytes."""
    def __init__(self, source, offset, size):
        self.source, self.offset, self.size, self.pos = source, offset, size, 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, n, whence=0):
        p = n if whence == 0 else self.pos+n if whence == 1 else self.size+n
        if not 0 <= p <= self.size: raise ValueError('Seek outside stored member')
        self.pos = p
        return p
    def read(self, n=-1):
        n = self.size-self.pos if n < 0 else min(n,self.size-self.pos)
        self.source.seek(self.offset+self.pos)
        data = self.source.read(n)
        self.pos += len(data)
        return data

def stored_slice(source, outer, name, expected):
    info = outer.getinfo(name)
    if info.compress_type != zipfile.ZIP_STORED or info.flag_bits & 1 or info.file_size != expected:
        raise ValueError('Nested ZIP must be exact unencrypted STORED member')
    source.seek(info.header_offset)
    header = source.read(30)
    if len(header) != 30 or header[:4] != b'PK\x03\x04':
        raise ValueError('Invalid ZIP local header')
    name_len, extra_len = struct.unpack_from('<HH', header, 26)
    offset = info.header_offset+30+name_len+extra_len
    if offset+expected > outer.start_dir: raise ValueError('Stored member overlaps ZIP directory')
    return Slice(source,offset,expected)

@contextmanager
def legacy_input(objects, route):
    """Verify downloaded outer/inner identities before returning a ZIP reader."""
    with ExitStack() as stack:
        source = stack.enter_context(protected(objects[route['object_name']]))
        if digest(source) != (route['object_bytes'],route['object_sha256']):
            raise ValueError('Downloaded object differs')
        source.seek(0)
        if route.get('inner_member'):
            outer = stack.enter_context(zipfile.ZipFile(source))
            inner = stored_slice(source, outer, route['inner_member'], route['archive_bytes'])
            if digest(inner) != (route['archive_bytes'],route['archive_sha256']):
                raise ValueError('Nested original archive differs')
            inner.seek(0)
            yield stack.enter_context(zipfile.ZipFile(inner))
        else:
            yield stack.enter_context(zipfile.ZipFile(source))

def _restore_row(root, row, budget, archive=None, tar_source=None):
    target = safe(root/member(row['path']))
    if not target.is_relative_to(root): raise PermissionError('Escaping restore target')
    os.makedirs(native(target.parent),exist_ok=True)
    safe(target.parent)
    with directories((target.parent,*target.parent.parents)):
        pending = target.with_name(target.name+'.'+uuid.uuid4().hex+'.restoring')
        h = hashlib.sha256()
        count = 0
        route = row['route']
        with open(native(pending),'xb')as raw:
            output = Writer(raw,pending,budget)
            if archive is not None:
                infos = [x for x in archive.infolist()if x.filename==route['member_name']]
                if len(infos)!=1 or infos[0].is_dir() or infos[0].flag_bits&1 or stat.S_ISLNK(infos[0].external_attr>>16) or infos[0].file_size!=row['bytes']:
                    raise ValueError('Exact ZIP member differs')
                with archive.open(infos[0])as source:
                    for block in iter(lambda:source.read(BLOCK),b''):
                        output.write(block);h.update(block);count+=len(block)
            else:
                tar_source.seek(0)
                with tarfile.open(fileobj=tar_source,mode='r|gz')as tar:
                    for part in route['segments']:
                        item=tar.next()
                        if item is None or not item.isfile() or item.name!=part['archive_path'] or item.size!=part['bytes'] or part['offset']!=count:
                            raise ValueError('Tar segment layout differs')
                        ph=hashlib.sha256()
                        with tar.extractfile(item)as incoming:
                            for block in iter(lambda:incoming.read(BLOCK),b''):
                                output.write(block);h.update(block);ph.update(block);count+=len(block)
                        if ph.hexdigest()!=part['sha256']:raise ValueError('Segment SHA differs')
                    if tar.next()is not None:raise ValueError('Unexpected tar member')
            raw.flush();os.fsync(raw.fileno())
        if count!=row['bytes']or h.hexdigest()!=row['sha256']:
            raise ValueError('Final source SHA differs; partial retained')
        with protected(pending)as source:
            if digest(source)!=(row['bytes'],row['sha256']):raise ValueError('Restored output readback differs')
        if os.path.exists(native(target)):raise FileExistsError('Target appeared; no overwrite')
        os.rename(native(pending),native(target))
        return {'path':row['path'],'bytes':count,'sha256':row['sha256']}

def restore_manifest(manifest, objects, destination, budget):
    """One protected open/full SHA per object, one per nested ZIP, no extracted ZIP cache."""
    destination=safe(destination)
    if os.path.exists(native(destination)):raise FileExistsError('Choose a fresh destination')
    rows=manifest['files']
    if len({member(x['path']).casefold()for x in rows})!=len(rows):raise ValueError('Duplicate target')
    groups={}
    for row in rows:groups.setdefault(row['route']['object_name'],[]).append(row)
    done=[]
    with area(destination)as root:
        for object_name,group in groups.items():
            budget.boundary()
            pins={(r['route']['object_bytes'],r['route']['object_sha256'])for r in group}
            if len(pins)!=1:raise ValueError('Conflicting object pins')
            with protected(objects[object_name])as source:
                if digest(source)!=next(iter(pins)):raise ValueError('Downloaded object differs')
                source.seek(0)
                if group[0]['route']['kind']=='tar-segments':
                    if len(group)!=1:raise ValueError('Supplement object must represent one final file')
                    done.append(_restore_row(root,group[0],budget,tar_source=source))
                elif group[0]['route']['kind']=='zip-member':
                    with zipfile.ZipFile(source)as outer:
                        nested={}
                        for row in group:nested.setdefault(row['route'].get('inner_member'),[]).append(row)
                        for inner_name,targets in nested.items():
                            if inner_name is None:
                                for row in targets:done.append(_restore_row(root,row,budget,archive=outer))
                            else:
                                inner_pins={(r['route']['archive_bytes'],r['route']['archive_sha256'])for r in targets}
                                if len(inner_pins)!=1:raise ValueError('Conflicting nested archive pins')
                                inner_size,inner_sha=next(iter(inner_pins))
                                view=stored_slice(source,outer,inner_name,inner_size)
                                if digest(view)!=(inner_size,inner_sha):raise ValueError('Nested archive differs')
                                view.seek(0)
                                with zipfile.ZipFile(view)as archive:
                                    for row in targets:done.append(_restore_row(root,row,budget,archive=archive))
                else:raise ValueError('Unknown exact route')
        new_json(root/'base-restore-complete.json',{'files':done,'status':'restored-byte-exact',
            'registered':False,'activated':False,'scientific_acceptance':False},budget)
    return done

def finalize(plan, supplement, bundle_pin, software_release):
    """Seal all 400 target paths after all output pins are known; no download/upload."""
    controls={x['path']:x for x in software_release.get('software_files',[])}
    for row in plan.get('required_software_controls',[]):
        found=controls.get('software/app/'+row['path'])
        if not found or any(found.get(k)!=row[k]for k in ('bytes','sha256')):
            raise ValueError('Required control/dictionary/notice is absent from pinned software: '+row['path'])
    comp={}
    for c in supplement['components']:
        names={x['path']for x in c['files']}
        if len(names)!=1:raise ValueError('One final source per supplement object required')
        name=next(iter(names))
        if name in comp:raise ValueError('Duplicate supplement final source')
        comp[name]=c
    objects={}
    if bundle_pin['name']!=plan['bundle']['name']:raise ValueError('Bundle key differs')
    objects[bundle_pin['name']]=dict(bundle_pin)
    files=[]
    for row in plan['files']:
        public={k:row[k]for k in ('path','bytes','sha256')}
        route=dict(row['route'])
        if route['kind']=='zip-member':
            if route.get('inner_member'):
                route.update(object_bytes=bundle_pin['bytes'],object_sha256=bundle_pin['sha256'])
            objects.setdefault(route['object_name'],{'name':route['object_name'],'bytes':route['object_bytes'],
                'sha256':route['object_sha256'],'kind':'zip'})
        else:
            c=comp.get(row['path'])
            if not c:raise ValueError('Missing supplement')
            if any(x['file_bytes']!=row['bytes']or x['file_sha256']!=row['sha256']for x in c['files']):
                raise ValueError('Supplement full identity differs')
            route.update(object_name=c['name'],object_bytes=c['bytes'],object_sha256=c['sha256'],segments=c['files'])
            objects[c['name']]={k:c[k]for k in ('name','bytes','sha256')}
        public['route']=route
        if 'binding' in row: public['binding']=row['binding']
        files.append(public)
    count=len(objects)+1
    if count>100:raise ValueError('Zenodo object limit exceeded including final manifest')
    total=sum(x['bytes']for x in objects.values())
    if total+8*1024**2>50_000_000_000:raise ValueError('Default Zenodo byte limit exceeded')
    return {'schema':'fish-base-exact-restore-v1','data_version':plan['data_version'],
        'revision':plan['revision'],'files':files,'objects':list(objects.values()),
        'download_object_count_including_manifest':count,'known_payload_archive_bytes':total,
        'software_distribution_separate':True,'software_id':software_release.get('id'),
        'required_software_controls':plan.get('required_software_controls',[]),
        'binding_plan':plan.get('binding_plan',{}),
        'publication_ready':False,'download_locations_configured':False,
        'no_user_raw_rebuild_or_historical_patch_steps':True}
