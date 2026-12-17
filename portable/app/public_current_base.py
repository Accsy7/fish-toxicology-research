"""Inspect a recipient's browser downloads without sharing browser credentials."""
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile

import full_recovery as recovery

DATASET_URL = 'https://dataverse.harvard.edu/'
RELEASE = 'fish-base-current-release.json'
RELEASE_BYTES = 479652
RELEASE_SHA = 'acb930b5d6ea3fc7d3592fc13ac10b15a1839ff2202059f51cc460170571845b'
GUIDE = 'fish-base-guide-and-licences.zip'
GUIDE_BYTES = 28742
BUNDLE_LIMIT = 2_000_000_000


def is_browser_bundle(name):
    name = name.lower()
    return name.endswith('.zip') and name.startswith(('dataverse_files', 'doi-10.7910-dvn-'))


@contextmanager
def open_input(ref):
    path, member = ref
    with recovery.T.protected(path) as src:
        if member is None:
            yield src
        else:
            with recovery.bounded_zip(src) as bundle, bundle.open(member) as data:
                yield data


class BrowserMedia:
    def __init__(self, source, objects, parts):
        self.files = {}
        self.parts = parts
        self.has_manifest = False
        self.manifest_bytes = None
        self.verified_target = False
        if source is None:
            return
        directory = recovery.T.safe(Path(source))
        if not directory.is_dir():
            return
        sizes = {name: obj['bytes'] for name, obj in objects.items()}
        sizes.update({p['name']: p['bytes'] for split in parts.values() for p in split})
        sizes[RELEASE] = RELEASE_BYTES
        for name, size in sizes.items():
            path = directory / name
            if path.is_file() and path.stat().st_size == size:
                self.files[name] = (recovery.T.safe(path), None)
        bundles = sorted(p for p in directory.iterdir() if is_browser_bundle(p.name) and p.is_file())
        manifests = [self.files[RELEASE]] if RELEASE in self.files else []
        for path in bundles:
            # A broken or unrelated browser archive must not shadow the good files.
            entries = {}
            try:
                with recovery.T.protected(path) as src, recovery.bounded_zip(src) as wrapper:
                    for info in wrapper.infolist():
                        name = PurePosixPath(info.filename).name
                        if info.is_dir() or name not in sizes or sizes[name] != info.file_size:
                            continue
                        if name in entries or info.flag_bits & 1:
                            raise ValueError('附件重名或已加密。')
                        entries[name] = (path, info.filename)
            except (ValueError, OSError, EOFError, BadZipFile):
                continue
            if RELEASE in entries:
                manifests.append(entries[RELEASE])
            for name, ref in entries.items():
                self.files.setdefault(name,ref)
        for ref in manifests:
            try:
                with open_input(ref) as src:
                    raw = src.read(RELEASE_BYTES + 1)
            except (ValueError, OSError, EOFError, BadZipFile, RuntimeError):
                continue
            if len(raw) == RELEASE_BYTES and hashlib.sha256(raw).hexdigest() == RELEASE_SHA:
                self.files[RELEASE] = ref
                self.has_manifest = True
                self.manifest_bytes = raw
                break

    def layout(self, name, obj):
        if not (self.has_manifest or self.verified_target):
            return []
        if name in self.files:
            return [(self.files[name], obj)]
        parts = self.parts.get(name, ())
        if parts and all(p['name'] in self.files for p in parts):
            return [(self.files[p['name']], p) for p in parts]
        return []


def scan(source_dir):
    import public_base_media as public
    doc, _ = recovery.manifest(public.MANIFEST)
    return BrowserMedia(source_dir, doc['objects'], public.parts_by_name()), doc


def download_batches(media, objects, missing, *, include_manifest):
    ids = json.loads(Path(__file__).with_name('dataverse-files.json').read_bytes())
    missing = set(missing)
    files = []
    if include_manifest:
        files.extend(((RELEASE, RELEASE_BYTES), (GUIDE, GUIDE_BYTES)))
    for name, obj in objects.items():
        if name not in missing or name in media.files:
            continue
        split = media.parts.get(name)
        if split:
            files.extend((p['name'], p['bytes']) for p in split if p['name'] not in media.files)
        else:
            files.append((name, obj['bytes']))
    groups = []
    items = []
    size = 0
    for name, count in files:
        ident = ids[name]
        if type(ident) is not int or ident <= 0:
            raise ValueError('本版的 Harvard 附件登记缺少文件编号。')
        if items and size + count > BUNDLE_LIMIT:
            groups.append(items)
            items, size = [], 0
        items.append(dict(name=name, id=ident, bytes=count))
        size += count
    if items:
        groups.append(items)
    return [dict(bytes=sum(f['bytes'] for f in group), files=group,
                 url='https://dataverse.harvard.edu/api/access/datafiles/'
                     + ','.join(str(f['id']) for f in group) + '?format=original') for group in groups]


def preflight(source_dir=None, *, target=None):
    media, doc = scan(source_dir)
    needed = set(doc['objects'])
    restored = 0
    if target is not None:
        import public_base_media as public
        root = recovery.T.safe(Path(target) / 'public-base-data')
        if root.exists():
            state = recovery.status(public.MANIFEST, root)
            if state['changed_files']:
                first = state['changed_files'][0]
                return dict(ready=False, blocked=True, can_import=False, known_files=len(media.files),
                            missing_archives=[], restored_files=state['committed_files'], dataset_url=DATASET_URL,
                            browser_batches=[],
                            reason='已恢复的基础文件发生变化，请选择新的资料目录：' + first)
            missing_paths = set(state['missing_files'])
            needed = {r['route']['object'] for r in doc['files'] if r['path'] in missing_paths}
            restored = len(doc['files']) - len(missing_paths)
            media.verified_target = True
    missing = [name for name, obj in doc['objects'].items() if name in needed and not media.layout(name, obj)]
    ready = not needed or (media.has_manifest or media.verified_target) and not missing
    if not needed:
        reason = f'已核对先前恢复的 {restored} 个基础文件，可继续接入查询。'
    elif ready:
        reason = '本版清单及全部基础归档已定位，安装时将逐件校验内容。'
    elif media.has_manifest or media.verified_target:
        reason = f'浏览器下载目录仍缺 {len(missing)} 个完整归档或对应分片，例如 {missing[0]}。'
    else:
        reason = '未找到匹配的基础库清单。请在获准使用的资料中选择同时包含清单和归档的目录。'
    return dict(ready=ready, blocked=not ready, can_import=media.has_manifest or media.verified_target,
                known_files=len(media.files), missing_archives=missing, restored_files=restored, reason=reason,
                browser_batches=download_batches(media, doc['objects'], missing,
                                                 include_manifest=not (media.has_manifest or media.verified_target)),
                dataset_url=DATASET_URL)


def restore_for_query(target, source_dir, cancel, emit, *, allow_network=False):
    """Install the 399 approved files and bind the private, locally rebuilt identifier index."""
    import base_media_install
    import portable_material_bindings as bindings
    import public_base_media as public
    import rebuild_dsstox_aliases as aliases

    _, _, config_before = base_media_install.configuration()
    result = public.process(target, source_dir, cancel, emit, online=False)[0]
    if result['status'] != 'verified':
        return [result]
    target = recovery.T.safe(Path(target))
    public_rows, _ = recovery.manifest(public.MANIFEST)
    public_keys = {(r['path'], r['bytes'], r['sha256']) for r in public_rows['files']}
    required = [r for r in bindings.manifest('reader-files') if 'base' in r[3]]
    expected = {(r[0], r[4], r[5]) for r in required if r[0] != aliases.LOGICAL}
    if len(required) != 400 or len(expected) != 399 or expected != public_keys:
        raise ValueError('基础发行清单与本版查询程序所需文件不一致。')
    mapping = {row[1]: recovery.T.safe(target / 'public-base-data' / row[0]) for row in required
               if row[0] != aliases.LOGICAL}
    row = next(r for r in required if r[0] == aliases.LOGICAL)
    size, sha = row[4:]
    dest = recovery.T.safe(target / 'prepared-materials' / aliases.LOGICAL)
    cache = {}
    try:
        if not bindings.verified(dest, size, sha, cache, cancel):
            dest = aliases.produce(target, source_dir, (), size, sha, cache, bindings.take_copy,
                                   cancel, emit, allow_network)
    except (ValueError, OSError, RuntimeError) as exc:
        return [dict(result, status='blocked', reason='399 个基础文件已恢复。查询尚待接入：' + str(exc),
                     binding_saved=False)]
    mapping[row[1]] = dest
    cancel()
    changed = bindings.commit(target, {'base'}, {'base': mapping}, config_before)
    return [dict(result, reason='399 个基础文件及本机生成的 EPA 别名表已登记。'
                 + ('请退出并重新打开软件后查询。' if changed else '可以打开查询页面。'),
                 binding_saved=True, restart_required=bool(changed), query_acceptance=False)]
