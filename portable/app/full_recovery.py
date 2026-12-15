"""Versioned full-library recovery candidate. No network, activation or source deletion.

Exact, pinned inputs are provided by a separate media map. Each invocation restores
one object; already committed outputs are reused by identity. An interrupted owned
partial is compared against the original prefix before appending. This is distinct
from the frozen portable application's recover-base command.
"""
from pathlib import Path
from contextlib import contextmanager
import argparse
import ctypes
import datetime
import gzip
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import struct
import sys
import tarfile
import uuid
import zipfile

HERE = Path(__file__).absolute().parent
HELPER_SHA = 'aff5f73a40e7761691f498f812811585904a7fca82a3e962a6d1cdb9423003a0'
helper = HERE / 'base_release_tools.py'
if hashlib.sha256(helper.read_bytes()).hexdigest() != HELPER_SHA:
    raise RuntimeError('Recovery helper differs from its reviewed version')
spec = importlib.util.spec_from_file_location('pinned_base_recovery_helpers', helper)
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
BLOCK = 1024**2
MAX_META = 256 * BLOCK
SHA = re.compile(r'^[0-9a-f]{64}$')
ID = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._-]{0,150}$')


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def read_json(path, limit=MAX_META):
    path = T.safe(path)
    with T.protected(path) as incoming:
        raw = incoming.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Metadata exceeds bound')
    if str(path).endswith('.gz'):
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as incoming:
            value = incoming.read(limit + 1)
        if len(value) > limit:
            raise ValueError('Expanded metadata exceeds bound')
    else:
        value = raw
    def unique(pairs):
        out = {}
        for key, item in pairs:
            if key in out:
                raise ValueError('Duplicate JSON key')
            out[key] = item
        return out
    return json.loads(value.decode('utf-8-sig'), object_pairs_hook=unique), hashlib.sha256(raw).hexdigest()


def manifest(path):
    # A release reconstructed from a pinned publisher document can be checked
    # without materializing a file during a read-only preview.
    if isinstance(path, bytes):
        if len(path) > MAX_META:
            raise ValueError('Metadata exceeds bound')
        value, pin = json.loads(path), hashlib.sha256(path).hexdigest()
    else:
        value, pin = read_json(path)
    if value.get('schema') != 'fish-full-recovery-manifest-v1':
        raise ValueError('Unsupported full recovery manifest')
    objects = value['objects']
    rows = value['files']
    if not isinstance(objects, dict) or not isinstance(rows, list) or len(rows) > 250000:
        raise ValueError('Invalid manifest scope')
    for oid, obj in objects.items():
        if not ID.fullmatch(oid) or obj.get('kind') not in ('zip', 'tar-segments', 'file'):
            raise ValueError('Invalid recovery object')
        if type(obj['bytes']) is not int or obj['bytes'] < 0 or (obj.get('sha256') is not None and not SHA.fullmatch(obj['sha256'])):
            raise ValueError('Invalid exact object identity')
        if obj.get('sha256') is None and (obj['kind'] != 'zip' or obj.get('verification') != 'selected_members_by_pinned_sha256'):
            raise ValueError('Unpinned object must be a bounded ZIP with independently pinned members')
    paths = set()
    for row in rows:
        path = T.member(row['path'])
        folded = path.casefold()
        if folded in paths or folded == '.full-recovery' or folded.startswith('.full-recovery/'):
            raise ValueError('Duplicate/reserved restore path')
        paths.add(folded)
        if type(row['bytes']) is not int or row['bytes'] < 0 or not SHA.fullmatch(row['sha256']):
            raise ValueError('Invalid exact output identity')
        route = row.get('route')
        if route is None:
            if not row.get('missing_reason'):
                raise ValueError('Unbound material must state its missing basis')
            continue
        if route['object'] not in objects:
            raise ValueError('Unknown object binding')
        obj = objects[route['object']]
        if obj['kind'] == 'zip':
            T.member(route['member_name'])
            if route.get('inner_member'):
                T.member(route['inner_member'])
                if not SHA.fullmatch(route['archive_sha256']) or type(route['archive_bytes']) is not int:
                    raise ValueError('Invalid nested archive pin')
        elif obj['kind'] == 'file':
            if (obj['bytes'], obj['sha256']) != (row['bytes'], row['sha256']):
                raise ValueError('Direct input differs from expected output')
        else:
            count = 0
            for part in route['segments']:
                T.member(part['archive_path'])
                if part['offset'] != count or type(part['bytes']) is not int or part['bytes'] < 0 or not SHA.fullmatch(part['sha256']):
                    raise ValueError('Invalid segment binding')
                count += part['bytes']
            if count != row['bytes']:
                raise ValueError('Incomplete segment binding')
    # File-versus-directory collisions must be rejected before creating any output.
    for path in paths:
        if path + '.restoring' in paths:
            raise ValueError('Output collides with an owned partial path')
        if any('/'.join(path.split('/')[:i]) in paths for i in range(1, len(path.split('/')))):
            raise ValueError('Output path is both file and parent directory')
    return value, pin


def floor_for(path):
    return (15 if Path(path).drive.casefold() == 'c:' else 16) * 1024**3


def space(path, extra=0):
    free = shutil.disk_usage(Path(path).anchor).free
    if free < floor_for(path) + extra:
        raise OSError('Insufficient free space above the retained disk floor')
    return free


def new_file(path, raw):
    path = T.safe(path)
    if len(raw) > MAX_META:
        raise ValueError('Metadata exceeds bound')
    space(path, len(raw) + BLOCK)
    with T.directories(path.parents):
        with open(T.native(path), 'xb') as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())


def inside(root, relative):
    path = T.safe(root / T.member(relative))
    if not path.is_relative_to(root):
        raise PermissionError('Escaping recovery directory')
    return path


def media_map(path, objects, root):
    doc, _ = read_json(path, 16 * BLOCK)
    if doc.get('schema') != 'fish-full-recovery-media-v1' or not isinstance(doc.get('objects'), dict):
        raise ValueError('Explicit media map required')
    result = {}
    for oid, source in doc['objects'].items():
        if oid not in objects or not isinstance(source, str) or not Path(source).is_absolute():
            raise ValueError('Unknown object or nonabsolute local input')
        p = T.safe(source)
        if p.is_relative_to(root) or root.is_relative_to(p):
            raise PermissionError('Source and recovery output must be separate')
        result[oid] = p
    return result


def plan(manifest_path, target, media=None):
    doc, pin = manifest(manifest_path)
    root = T.safe(target)
    inputs = media_map(media, doc['objects'], root) if media else {}
    missing_inputs = []
    for oid in doc['objects']:
        source = inputs.get(oid)
        if source is None or not source.exists():
            missing_inputs.append(oid)
        elif T.identity(source)[2] != doc['objects'][oid]['bytes']:
            raise ValueError('Input size differs: ' + oid)
    final = sum(row['bytes'] for row in doc['files'])
    largest = max((obj['bytes'] for obj in doc['objects'].values()), default=0)
    unbound = [row['path'] for row in doc['files'] if row.get('route') is None]
    free = shutil.disk_usage(root.anchor).free
    return dict(schema='fish-full-recovery-plan-v1', manifest_sha256=pin,
                scope=doc['scope'], target=str(root), files=len(doc['files']),
                final_named_bytes=final, serial_one_archive_cache_bytes=largest,
                state_and_directory_reserve_bytes=512 * BLOCK,
                retained_disk_floor_bytes=floor_for(root),
                conservative_empty_disk_required_bytes=final + largest + 512 * BLOCK + floor_for(root),
                actual_free_bytes=free, inputs_missing=missing_inputs, unbound_files=unbound,
                sources_verified_now=False,
                space_ready_for_empty_target=free >= final + 512 * BLOCK + floor_for(root),
                ready_for_complete_restore=not missing_inputs and not unbound and free >= final + 512 * BLOCK + floor_for(root),
                network_download_supported=False, automatically_deletes_cached_input=False,
                current_software_changed=False, whole_library_restored=False)


def initialize(manifest_path, target):
    doc, pin = manifest(manifest_path)
    root = T.safe(target)
    if root.exists():
        raise FileExistsError('Use a new recovery directory; existing files are preserved')
    if root == Path(root.anchor) or root.is_relative_to(HERE) or HERE.is_relative_to(root):
        raise PermissionError('Separate short recovery root required')
    space(root, 2 * BLOCK)
    root.parent.mkdir(parents=True, exist_ok=True)
    with T.directories((root.parent, *root.parent.parents)):
        root.mkdir()
        state = root / '.full-recovery'
        state.mkdir()
        job = dict(schema='fish-full-recovery-job-v1', job=uuid.uuid4().hex,
                   target=str(root), manifest_sha256=pin, scope=doc['scope'], utc=now(),
                   sources_read_only=True, activated=False)
        new_file(state / 'job.json', encoded(job))
        new_file(state / 'events.jsonl', b'')
        new_file(state / 'lock', b'0')
    return job


@contextmanager
def locked(root, pin):
    root = T.safe(root)
    state = inside(root, '.full-recovery')
    job, _ = read_json(state / 'job.json', BLOCK)
    if job.get('schema') != 'fish-full-recovery-job-v1' or job.get('target') != str(root) or job.get('manifest_sha256') != pin:
        raise ValueError('Recovery job does not match target and frozen manifest')
    lock = state / 'lock'
    if T.identity(lock)[2] != 1:
        raise ValueError('Invalid operation lock')
    with T.directories((root, *root.parents, state)):
        with open(T.native(lock), 'r+b') as handle:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield job, state
            finally:
                if os.name == 'nt':
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def events(state):
    path = state / 'events.jsonl'
    with T.protected(path) as source:
        raw = source.read(MAX_META + 1)
    if len(raw) > MAX_META or (raw and not raw.endswith(b'\n')):
        raise ValueError('Incomplete or oversized journal retained for inspection')
    done, intents = {}, {}
    for line in raw.splitlines():
        item = json.loads(line)
        if item.get('kind') == 'intent':
            if item['path'] in intents:
                raise ValueError('Duplicate output intent')
            intents[item['path']] = item
        elif item.get('kind') == 'partial':
            if item['path'] not in intents or 'partial_identity' in intents[item['path']]:
                raise ValueError('Invalid owned-partial journal')
            intents[item['path']]['partial_identity'] = item['identity']
        elif item.get('kind') == 'complete':
            if item['path'] not in intents or item['path'] in done:
                raise ValueError('Invalid completed-output journal')
            done[item['path']] = item
        else:
            raise ValueError('Unknown journal event')
    return done, intents


def append_event(state, item):
    path = state / 'events.jsonl'
    if T.identity(path)[2] + len(encoded(item)) > MAX_META:
        raise ValueError('Journal bound reached; existing output preserved')
    space(path, BLOCK)
    with T.directories((state, *state.parents)):
        with open(T.native(path), 'ab') as output:
            output.write(encoded(item))
            output.flush()
            os.fsync(output.fileno())


@contextmanager
def exclusive_output(path, create):
    """Deny external writes/deletion while comparing/appending an owned partial."""
    path = T.safe(path)
    if os.name != 'nt':
        with open(path, 'x+b' if create else 'r+b') as stream:
            yield stream
        return
    import msvcrt
    from ctypes import wintypes as W
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    f = kernel.CreateFileW
    f.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
    f.restype = W.HANDLE
    handle = f(T.native(path), 0xC0000000, 1, None, 1 if create else 3, 0x80, None)
    if handle == W.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, 'r+b') as stream:
        yield stream


def restore_row(root, row, incoming, state, job, done, intents, checkpoint=None):
    name = row['path']
    target = inside(root, name)
    partial = inside(root, name + '.restoring')
    expected = (row['bytes'], row['sha256'])
    if name in done:
        receipt = done[name]
        if (receipt['bytes'], receipt['sha256']) != expected:
            raise ValueError('Completed journal identity differs from manifest')
        if tuple(receipt['identity']) != T.identity(target):
            raise ValueError('A completed output changed; original receipt and file retained')
        return 'reused_completed'
    intent = intents.get(name)
    if intent is None:
        if target.exists() or partial.exists():
            raise FileExistsError('Unowned destination/partial exists; no overwrite')
        intent = dict(kind='intent', job=job['job'], path=name, bytes=row['bytes'], sha256=row['sha256'])
        append_event(state, intent)
        intents[name] = intent
    if (intent.get('job'), intent['bytes'], intent['sha256']) != (job['job'], *expected):
        raise ValueError('Intent belongs to a different job or version')
    target.parent.mkdir(parents=True, exist_ok=True)
    with T.directories((target.parent, *target.parent.parents)):
        # A crash after rename but before journal completion can be recovered exactly.
        if target.exists():
            if partial.exists():
                raise ValueError('Both final and partial exist; preserve and inspect')
            current_identity = T.identity(target)
            owned = intent.get('partial_identity')
            if owned is None or [current_identity[i] for i in (0, 1, 4, 5)] != [owned[i] for i in (0, 1, 4, 5)]:
                raise ValueError('Final file does not have this job\'s recorded identity')
        else:
            partial_exists = partial.exists()
            partial_identity = T.identity(partial) if partial_exists else None
            owned = intent.get('partial_identity')
            if partial_exists:
                if owned is None or [partial_identity[i] for i in (0, 1, 4, 5)] != [owned[i] for i in (0, 1, 4, 5)]:
                    raise ValueError('Untracked or replaced partial retained without writing')
            elif owned is not None:
                raise FileNotFoundError('Previously recorded partial is missing; no implicit restart')
            existing = partial_identity[2] if partial_exists else 0
            if existing > row['bytes']:
                raise ValueError('Partial exceeds expected length')
            space(root, row['bytes'] - existing + BLOCK)
            total = 0
            h = hashlib.sha256()
            with exclusive_output(partial, not partial_exists) as output:
                start_identity = T.identity(partial)
                if not partial_exists:
                    append_event(state, dict(kind='partial', path=name, job=job['job'], identity=list(start_identity)))
                    intent['partial_identity'] = list(start_identity)
                elif [start_identity[i] for i in (0, 1, 4, 5)] != [owned[i] for i in (0, 1, 4, 5)]:
                    raise ValueError('Partial replaced before exclusive open')
                for block in incoming:
                    if not isinstance(block, bytes) or len(block) > BLOCK or total + len(block) > row['bytes']:
                        raise ValueError('Incoming data exceeds fixed output bounds')
                    keep = min(len(block), max(0, existing - total))
                    if keep and output.read(keep) != block[:keep]:
                        raise ValueError('Interrupted prefix differs; original partial retained')
                    if len(block) > keep:
                        space(root, len(block) - keep + BLOCK)
                        output.write(block[keep:])
                    h.update(block)
                    total += len(block)
                    if checkpoint:
                        checkpoint(name, total)
                if (total, h.hexdigest()) != expected:
                    raise ValueError('Restored bytes differ; partial retained')
                output.flush()
                os.fsync(output.fileno())
                if T.identity(partial)[:2] != start_identity[:2]:
                    raise ValueError('Partial file identity changed')
            if target.exists():
                raise FileExistsError('Final path appeared; existing file retained')
            os.rename(T.native(partial), T.native(target))
        # Bind the completion journal to the very file whose bytes were read back.
        # The protected target handle denies replacement and writes until commit.
        with T.protected(target) as check:
            verified_identity = T.identity(target)
            owned = intent.get('partial_identity')
            if owned is None or [verified_identity[i] for i in (0, 1, 4, 5)] != [owned[i] for i in (0, 1, 4, 5)]:
                raise ValueError('Published output does not match the owned partial identity')
            if T.digest(check) != expected:
                raise ValueError('Published output readback differs; isolated file retained')
            receipt = dict(kind='complete', job=job['job'], path=name, bytes=row['bytes'],
                           sha256=row['sha256'], identity=list(verified_identity), utc=now())
            append_event(state, receipt)
            done[name] = receipt
    return 'restored_and_read_back'


def chunks(source):
    return iter(lambda: source.read(BLOCK), b'')


@contextmanager
def bounded_zip(source):
    # Inspect the central-directory bound before ZipFile allocates member objects.
    end = zipfile._EndRecData(source)
    if end is None or end[zipfile._ECD_SIZE] > 64 * BLOCK or end[zipfile._ECD_ENTRIES_TOTAL] > 250000:
        raise ValueError('ZIP directory exceeds reviewed metadata bounds')
    size = end[zipfile._ECD_SIZE]
    start = end[zipfile._ECD_LOCATION] - size
    if end[zipfile._ECD_SIGNATURE] == zipfile.stringEndArchive64:
        start -= zipfile.sizeEndCentDir64 + zipfile.sizeEndCentDir64Locator
    if start < 0:
        raise ValueError('Invalid ZIP central-directory location')
    source.seek(start)
    consumed, actual_count = 0, 0
    while consumed < size:
        header = source.read(46)
        if len(header) != 46 or header[:4] != b'PK\x01\x02':
            raise ValueError('Invalid ZIP central-directory entry')
        names, extra, comment = struct.unpack_from('<HHH', header, 28)
        consumed += 46 + names + extra + comment
        actual_count += 1
        if consumed > size or actual_count > 250000:
            raise ValueError('Actual ZIP central-directory bound exceeded')
        source.seek(start + consumed)
    if consumed != size or actual_count != end[zipfile._ECD_ENTRIES_TOTAL]:
        raise ValueError('ZIP directory count/size declarations differ')
    source.seek(0)
    with zipfile.ZipFile(source) as archive:
        names = [item.filename for item in archive.infolist()]
        if len(names) != len(set(names)):
            raise ValueError('Repeated ZIP member names refused')
        yield archive


def zip_chunks(archive, row):
    try:
        item = archive.getinfo(row['route']['member_name'])
    except KeyError:
        raise ValueError('Exact ZIP member missing') from None
    if item.is_dir() or item.flag_bits & 1 or stat.S_ISLNK(item.external_attr >> 16) or item.file_size != row['bytes']:
        raise ValueError('ZIP member type/size differs')
    with archive.open(item) as source:
        yield from chunks(source)


def tar_chunks(source, row):
    source.seek(0)
    with tarfile.open(fileobj=source, mode='r|gz') as archive:
        count = 0
        for part in row['route']['segments']:
            item = archive.next()
            if item is None or not item.isfile() or item.name != part['archive_path'] or item.size != part['bytes'] or part['offset'] != count:
                raise ValueError('Tar segment layout differs')
            h = hashlib.sha256()
            size = 0
            with archive.extractfile(item) as incoming:
                for block in chunks(incoming):
                    h.update(block)
                    count += len(block)
                    size += len(block)
                    yield block
            if size != part['bytes'] or h.hexdigest() != part['sha256']:
                raise ValueError('Tar segment checksum differs')
        if archive.next() is not None:
            raise ValueError('Unexpected tar member')


def apply_object(manifest_path, target, media, oid, checkpoint=None):
    doc, pin = manifest(manifest_path)
    root = T.safe(target)
    inputs = media_map(media, doc['objects'], root)
    if oid not in doc['objects'] or oid not in inputs:
        raise ValueError('Selected object is not bound to an explicit local input')
    rows = [r for r in doc['files'] if (r.get('route') or {}).get('object') == oid]
    if not rows:
        raise ValueError('Object has no selected output')
    obj = doc['objects'][oid]
    result = []
    with locked(root, pin) as (job, state):
        done, intents = events(state)
        # Refuse source/output overlap before opening any payload or creating files.
        source_path = inputs[oid]
        with T.protected(source_path) as source:
            if obj.get('sha256') is not None:
                if T.digest(source) != (obj['bytes'], obj['sha256']):
                    raise ValueError('Downloaded/copied object checksum differs')
            elif T.identity(source_path)[2] != obj['bytes']:
                raise ValueError('Input ZIP size differs; selected member hashes are mandatory')
            source.seek(0)
            def restore(row, iterator):
                state_name = restore_row(root, row, iterator, state, job, done, intents, checkpoint)
                result.append({'path': row['path'], 'state': state_name})
            if obj['kind'] == 'file':
                for row in rows:
                    source.seek(0)
                    restore(row, chunks(source))
            elif obj['kind'] == 'tar-segments':
                if len(rows) != 1:
                    raise ValueError('One segmented tar must produce one file')
                restore(rows[0], tar_chunks(source, rows[0]))
            else:
                with bounded_zip(source) as outer:
                    groups = {}
                    for row in rows:
                        groups.setdefault(row['route'].get('inner_member'), []).append(row)
                    for nested, group in groups.items():
                        if nested is None:
                            for row in group:
                                restore(row, zip_chunks(outer, row))
                        else:
                            pins = {(r['route']['archive_bytes'], r['route']['archive_sha256']) for r in group}
                            if len(pins) != 1:
                                raise ValueError('Nested archive identities conflict')
                            nbytes, nsha = next(iter(pins))
                            view = T.stored_slice(source, outer, nested, nbytes)
                            if T.digest(view) != (nbytes, nsha):
                                raise ValueError('Nested archive checksum differs')
                            view.seek(0)
                            with bounded_zip(view) as archive:
                                for row in group:
                                    restore(row, zip_chunks(archive, row))
    return dict(object=oid, outputs=result, source_preserved=True, activated=False,
                input_archive_whole_sha256_verified=obj.get('sha256') is not None,
                all_selected_output_sha256_verified=True, whole_library_restored=False)


def status(manifest_path, target, finish=False):
    doc, pin = manifest(manifest_path)
    root = T.safe(target)
    with locked(root, pin) as (job, state):
        done, intents = events(state)
        expected = {r['path']: r for r in doc['files']}
        if set(done) - set(expected) or set(intents) - set(expected):
            raise ValueError('Journal contains outputs outside frozen scope')
        missing, changed = [], []
        for name, row in expected.items():
            saved = done.get(name)
            if saved is None:
                missing.append(name)
            else:
                try:
                    if (saved['bytes'], saved['sha256']) != (row['bytes'], row['sha256']) or tuple(saved['identity']) != T.identity(inside(root, name)):
                        changed.append(name)
                except (OSError, ValueError, PermissionError):
                    changed.append(name)
        value = dict(schema='fish-full-recovery-state-v1', manifest_sha256=pin, job=job['job'],
                     files_total=len(expected), committed_files=len(done), missing_files=missing,
                     changed_files=changed, byte_restoration_complete=not missing and not changed,
                     query_detail_full_export_accepted=False, software_activated=False,
                     B_machine_acceptance_complete=False, original_sources_preserved=True)
        if finish:
            if missing or changed:
                raise ValueError('Scope incomplete or changed; no completion receipt created')
            new_file(state / 'byte-restoration-complete.json', encoded(value))
        return value


def main(argv=None):
    parser = argparse.ArgumentParser(description='按固定清单逐包恢复到新目录；保留原件，不切换现用数据库。')
    parser.add_argument('action', choices=['plan', 'init', 'apply', 'status', 'finish'])
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--target', required=True)
    parser.add_argument('--media', help='对象编号到本机输入路径的JSON；不含凭据，不自动下载')
    parser.add_argument('--object', help='本次只恢复一个归档或已核准原文件')
    args = parser.parse_args(argv)
    if args.action == 'plan':
        result = plan(args.manifest, args.target, args.media)
    elif args.action == 'init':
        result = initialize(args.manifest, args.target)
    elif args.action == 'apply':
        if not args.media or not args.object:
            raise ValueError('apply requires --media and --object')
        result = apply_object(args.manifest, args.target, args.media, args.object)
    else:
        result = status(args.manifest, args.target, args.action == 'finish')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__,
                          'existing_sources_preserved': True, 'whole_library_accepted': False}, ensure_ascii=False))
        raise SystemExit(2)
