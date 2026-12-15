"""Recover the fixed public base from authorized local downloads, including Harvard parts."""
import hashlib
import http.client
import json
import tempfile
from urllib.error import HTTPError
from contextlib import contextmanager
from pathlib import Path

import full_recovery as recovery
import public_current_base as browser

T = recovery.T
VERSION = 'public-repack-20261109.1'
UPSTREAM_PIN = 'acb930b5d6ea3fc7d3592fc13ac10b15a1839ff2202059f51cc460170571845b'
MANIFEST = Path(__file__).with_name('public-base-recovery.json')
PARTS = Path(__file__).with_name('public-base-parts.json')


def selected(source):
    return source is not None and browser.scan(source)[0].has_manifest


def parts_by_name():
    return {a['name']: a['parts'] for a in json.loads(PARTS.read_bytes())['archives']}


@contextmanager
def archive_path(layout, obj, scratch, cancel):
    if len(layout) == 1 and layout[0][0][1] is None:
        yield layout[0][0][0]
        return
    recovery.space(scratch, obj['bytes'])
    joined = scratch / 'joined-archive'
    whole = hashlib.sha256()
    with joined.open('xb') as dest:
        for ref, part in layout:
            sha = hashlib.sha256()
            written = 0
            with browser.open_input(ref) as src:
                while block := src.read(2*1024**2):
                    cancel()
                    written += len(block)
                    if written > part['bytes']:
                        raise ValueError('浏览器附件超出登记大小。')
                    sha.update(block)
                    whole.update(block)
                    dest.write(block)
            if written != part['bytes'] or ('sha256' in part and sha.hexdigest() != part['sha256']):
                raise ValueError('附件校验失败：'+str(ref[1] or ref[0].name))
    # The standalone release pins complete archives. Older split manifests
    # additionally pin every fragment. In both cases check the joined bytes.
    if joined.stat().st_size != obj['bytes'] or whole.hexdigest() != obj['sha256']:
        raise ValueError('合并后的归档与同版清单不符。')
    yield joined


def process(target, source, cancel=None, emit=None, *, online=False, providers=None):
    media, doc = browser.scan(source)
    root = T.safe(target / 'public-base-data')
    rows = doc['files']
    missing = {r['path'] for r in rows}
    if root.exists():
        state = recovery.status(MANIFEST, root)
        if state['changed_files']:
            raise ValueError('基础分发库已恢复的文件发生变化：'+state['changed_files'][0])
        missing = set(state['missing_files'])
        media.verified_target = True
    groups = {}
    for r in rows:
        if r['path'] in missing:
            groups.setdefault(r['route']['object'], []).append(r)
    unavailable = []
    failures = []
    routes, route_errors = [], []
    needs_publisher = any(not media.layout(name, doc['objects'][name]) for name in groups)
    if online and needs_publisher and cancel is not None:
        import public_base_network as network
        emit(dict(phase='核对公网基础版清单',object='fish-base-current-release.json'))
        routes, route_errors = network.select(UPSTREAM_PIN, cancel, providers)
    manifest_seen = bool(routes)
    restored = len(rows)-len(missing)
    for name, members in groups.items():
        obj = doc['objects'][name]
        layout = media.layout(name, obj)
        cleanup = None
        if not layout and not routes:
            unavailable.append(name)
            continue
        if cancel is None:
            continue
        cancel()
        if not root.exists():
            recovery.initialize(MANIFEST, root)
        emit(dict(phase='恢复基础分发库',object=name,completed=restored,total=len(rows)))
        try:
            if not layout:
                messages = []
                for route in tuple(routes):
                    try:
                        layout, cleanup = route.fetch(target/'.public-base-cache', name, obj, cancel, emit)
                        layout = [((path, None), part) for path, part in layout]
                        break
                    except HTTPError as exc:
                        messages.append(f'{route.host}: HTTP {exc.code}')
                        if exc.code in (401, 403) and not getattr(route,'per_file_access',False):
                            routes.remove(route)
                            route_errors.append(messages[-1])
                        exc.close()
                    except (ValueError, OSError, EOFError, http.client.HTTPException) as exc:
                        messages.append(str(exc)[:100])
                if not layout:
                    raise ValueError('公网归档未取得：'+'；'.join(messages))
            with tempfile.TemporaryDirectory(dir=target, prefix='.public-media-') as td:
                scratch = Path(td)
                with archive_path(layout,obj,scratch,cancel) as input_file:
                    mapping = scratch/'media.json'
                    recovery.new_file(mapping,recovery.encoded(dict(schema='fish-full-recovery-media-v1',
                                                                    objects={name:str(input_file)})))
                    recovery.apply_object(MANIFEST,root,mapping,name,checkpoint=lambda *_:cancel())
            restored += len(members)
            if cleanup:
                cleanup()
        except (OSError,ValueError) as exc:
            failures.append(name+'：'+str(exc)[:160])
    finished = restored==len(rows)
    reason = f'基础分发库已恢复 {restored}/{len(rows)} 个文件。'
    online_preflight = False
    if online and cancel is None and needs_publisher:
        import dataverse_access
        online_preflight = bool(dataverse_access.current())
    if unavailable and not online_preflight:
        reason += f'还需 {len(unavailable)} 个归档或其完整分片，如 {unavailable[0]}。'
    if route_errors and not routes and not manifest_seen:
        reason += '公网未取得本版清单（'+'；'.join(route_errors)+'）；尚未下载这些归档。'
    elif route_errors and not routes:
        reason += '已核对发行清单，但附件未开放读取（'+'；'.join(route_errors)+'）。'
    elif online and cancel is None and needs_publisher:
        reason += ('已连接获准账户；开始后逐件检查附件权限并校验内容。' if online_preflight else '请在 Harvard 网页用获准账户下载基础库，再选择浏览器下载目录。')
    if failures:
        reason += '校验或写入失败：'+'；'.join(failures[:2])
    if finished:
        reason += '可供后续组件登记；标准身份查询见本版指南。'
    ready = online_preflight or len(groups)>len(unavailable)
    status = 'verified' if finished else 'available' if cancel is None and ready else 'blocked'
    return [dict(id='public-base',label='基础分发库',status=status,scope='public-base',reason=reason,files=restored)]
