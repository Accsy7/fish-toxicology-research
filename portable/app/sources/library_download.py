"""Pinned, resumable acquisition for the existing preparation engine.

Only release-owned public URLs are accepted. No credentials or scripts arrive
from the browser. Originals are never cache entries.
"""
from contextlib import contextmanager
from pathlib import Path
import ctypes
import hashlib
import http.client
import ipaddress
import json
import os
import re
import stat
import time
import email.utils
import ssl
import urllib.error
import urllib.parse
import urllib.request

BLOCK = 256 * 1024


def retry_delay(error, delay):
    if isinstance(error, urllib.error.HTTPError):
        if error.code not in (408, 429, 500, 502, 503, 504):
            return None
        hint = error.headers.get('Retry-After') if error.headers else None
        if hint:
            try:
                seconds = int(hint) if hint.isdigit() else email.utils.parsedate_to_datetime(hint).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError):
                return None
            if seconds > 30:
                return None
            delay = max(seconds, delay)
        return delay
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, ssl.SSLError):
        return None
    if isinstance(reason, (TimeoutError, ConnectionError, EOFError, http.client.IncompleteRead)) or isinstance(error, urllib.error.URLError):
        return delay
    return None


def retry_transfer(operation, cancel, on_retry):
    for attempt in range(3):
        cancel()
        try:
            return operation()
        except (OSError, EOFError, http.client.HTTPException) as error:
            delay = retry_delay(error, 2 ** (attempt + 1))
            if attempt == 2 or delay is None:
                raise
            if isinstance(error, urllib.error.HTTPError):
                error.close()
            on_retry(attempt + 1, delay)
            until = time.monotonic() + delay
            while (remaining := until - time.monotonic()) > 0:
                cancel()
                time.sleep(min(0.2, remaining))


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


@contextmanager
def exclusive_file(T, path, create=False, deletion=False):
    """Keep the exact single-link owned file and all ancestors in place."""
    path = T.safe(path)
    with T.directories(path.parents):
        if os.name == 'nt':
            import msvcrt
            from ctypes import wintypes as W
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            f = kernel.CreateFileW
            f.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
            f.restype = W.HANDLE
            access = 0x80000000 | 0x40000000 | (0x10000 if deletion else 0)
            handle = f(T.native(path), access, 0, None, 1 if create else 3, 0x80 | 0x00200000, None)
            if handle == W.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
            except BaseException:
                kernel.CloseHandle(handle)
                raise
            stream = os.fdopen(fd, 'r+b')
        else:
            flags = os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
            if create:
                flags |= os.O_EXCL | os.O_CREAT
            fd = os.open(path, flags, 0o600)
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            stream = os.fdopen(fd, 'r+b')
        try:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or getattr(info, 'st_file_attributes', 0) & 0x400):
                raise PermissionError('Single-link owned download required')
            T.safe(path)
            current = os.stat(T.native(path), follow_symlinks=False)
            if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
                raise PermissionError('Opened file is not the selected owned path')
            yield stream
        finally:
            stream.close()


def file_id(stream):
    s = os.fstat(stream.fileno())
    return [s.st_dev, s.st_ino]


def file_identity(stream):
    s = os.fstat(stream.fileno())
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink]


def read_meta(T, path):
    with T.protected(path) as source:
        raw = source.read(65537)
    if len(raw) > 65536:
        raise ValueError('Download metadata exceeds bound')
    return json.loads(raw)


def create_meta(T, path, value):
    raw = encoded(value)
    if len(raw) > 65536:
        raise ValueError('Download metadata exceeds bound')
    with exclusive_file(T, path, create=True) as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())


def strong_etag(value):
    return isinstance(value, str) and len(value) >= 2 and value.startswith('"') and value.endswith('"')


class PublicHTTP:
    def __init__(self, allowed_hosts, *, loopback_test=False):
        self.hosts = frozenset(allowed_hosts)
        self.loopback_test = loopback_test
        owner = self
        class Redirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                owner.validate(newurl)
                return super().redirect_request(req, fp, code, msg, headers, newurl)
        self.opener = urllib.request.build_opener(Redirect())

    def validate(self, url):
        p = urllib.parse.urlsplit(url)
        test = self.loopback_test and p.scheme == 'http' and p.hostname == '127.0.0.1'
        if not test and (p.scheme != 'https' or p.port not in (None, 443)):
            raise ValueError('Pinned HTTPS source required')
        if p.hostname not in self.hosts or p.username or p.password or p.fragment:
            raise ValueError('Source host or URL is outside the pinned release')
        try:
            ip = ipaddress.ip_address(p.hostname)
        except ValueError:
            ip = None
        if not test and ip is not None and not ip.is_global:
            raise ValueError('Private network source refused')

    def open(self, url, offset, etag):
        self.validate(url)
        headers = {'Accept-Encoding': 'identity', 'User-Agent': 'FishToxicology-Data/1'}
        if offset:
            if not etag or etag.startswith('W/'):
                raise ValueError('A strong server validator is required for resume')
            headers.update({'Range': 'bytes=%d-' % offset, 'If-Range': etag})
        try:
            return self.opener.open(urllib.request.Request(url, headers=headers), timeout=20)
        except urllib.error.HTTPError as exc:
            if offset and exc.code == 416:
                exc.close()
                return self.open(url, 0, None)
            raise


class DamagedTransfer(ValueError):
    """The owned transfer cache or the received bytes failed validation."""


def acquire(T, cache, oid, entry, transport, cancel, emit, reserve, *, fresh=False):
    """Return verified file identity; a corrupt/incomplete object is not restored."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,150}', oid):
        raise ValueError('Unsafe object id')
    path, meta = cache / (oid + '.part'), cache / (oid + '.owner.json')
    header = cache / (oid + '.http.json')
    identity = {'object': oid, 'bytes': entry['bytes'], 'sha256': entry['sha256']}
    if entry.get('access') != 'public' or not entry.get('urls'):
        raise ValueError('Object is not available through an approved public source')
    for url in entry['urls']:
        transport.validate(url)
    saved = read_meta(T, meta) if meta.exists() else None
    if saved and saved['object_identity'] != identity:
        raise ValueError('Partial belongs to a different release object')
    if path.exists() and saved is None:
        raise ValueError('Unowned partial retained')
    if saved is not None and not path.exists():
        raise ValueError('Owned partial is missing; do not silently recreate it')
    with exclusive_file(T, path, create=not path.exists()) as output:
        if saved is None:
            create_meta(T, meta, {'object_identity': identity, 'file_id': file_id(output)})
        elif saved['file_id'] != file_id(output):
            raise ValueError('Partial file was replaced; replacement retained')
        if fresh:
            cancel()
            output.seek(0)
            output.truncate()
        offset = os.fstat(output.fileno()).st_size
        if offset > entry['bytes']:
            raise DamagedTransfer('Partial is larger than the pinned object')
        digest = hashlib.sha256()
        output.seek(0)
        for block in iter(lambda: output.read(BLOCK), b''):
            cancel()
            digest.update(block)
        remote = read_meta(T, header) if header.exists() else None
        if remote and remote['object_identity'] != identity:
            raise ValueError('HTTP identity changed')
        if offset == entry['bytes'] and digest.hexdigest() != entry['sha256']:
            output.seek(0)
            output.truncate()
            offset = 0
            digest = hashlib.sha256()
        start_offset = offset
        if offset < entry['bytes']:
            cancel()
            previous_etag = (remote or {}).get('etag')
            request_offset = offset if strong_etag(previous_etag) else 0
            with transport.open(entry['urls'][0], request_offset, previous_etag) as response:
                status = response.status
                if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
                    raise ValueError('Transformed response refused')
                etag = response.headers.get('ETag')
                if request_offset and status == 206:
                    expected_range = 'bytes %d-%d/%d' % (offset, entry['bytes'] - 1, entry['bytes'])
                    if response.headers.get('Content-Range') != expected_range or etag != previous_etag:
                        raise ValueError('Source did not honor the pinned range')
                elif status != 200:
                    raise ValueError('Expected a complete response for a new object')
                declared = response.headers.get('Content-Length')
                response_start = offset if status == 206 else 0
                if declared is not None and int(declared) != entry['bytes'] - response_start:
                    raise ValueError('Server length differs from the pinned object')
                # A full response may follow an ignored Range or missing ETag.
                # Verify its prefix against prior progress before appending.
                if offset and status == 200:
                    output.seek(0)
                    remaining = offset
                    while remaining:
                        cancel()
                        chunk = response.read1(min(BLOCK, remaining))
                        if not chunk or output.read(len(chunk)) != chunk:
                            raise DamagedTransfer('Server representation differs; partial retained')
                        remaining -= len(chunk)
                http_meta = {'object_identity': identity, 'etag': etag}
                if remote is None:
                    create_meta(T, header, http_meta)
                elif status == 200 and remote != http_meta:
                    with exclusive_file(T, header) as data:
                        data.seek(0)
                        data.write(encoded(http_meta))
                        data.truncate()
                        data.flush()
                        os.fsync(data.fileno())
                output.seek(offset)
                while offset < entry['bytes']:
                    cancel()
                    block = response.read1(min(BLOCK, entry['bytes'] - offset))
                    if not block:
                        raise EOFError('Download ended early; partial retained')
                    reserve(len(block))
                    if output.write(block) != len(block):
                        raise OSError('Short cache write')
                    digest.update(block)
                    offset += len(block)
                    emit({'phase': 'download', 'object': oid, 'object_bytes': offset, 'object_total': entry['bytes']})
                if declared is None and response.read(1):
                    output.truncate(start_offset)
                    raise ValueError('Response exceeds the pinned object')
                output.flush()
                os.fsync(output.fileno())
        cancel()
        if digest.hexdigest() != entry['sha256']:
            output.truncate(start_offset)
            raise DamagedTransfer('Downloaded SHA256 differs; not installed')
        return path, {'sha256': digest.hexdigest(), 'bytes': offset, 'identity': file_identity(output)}


def release_owned_cache(T, cache, oid, receipt):
    """Only after restored output checks; delete the exact newly downloaded handle."""
    path = T.safe(cache / (oid + '.part'))
    saved = read_meta(T, cache / (oid + '.owner.json'))
    if saved['object_identity']['sha256'] != receipt['sha256']:
        raise ValueError('Cache verification receipt differs')
    with exclusive_file(T, path, deletion=True) as source:
        if file_identity(source) != receipt['identity'] or file_id(source) != saved['file_id']:
            raise ValueError('Verified cache changed; no deletion')
        if os.name == 'nt':
            import msvcrt
            from ctypes import wintypes as W
            delete = ctypes.WinDLL('kernel32', use_last_error=True).SetFileInformationByHandle
            delete.argtypes = [W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD]
            delete.restype = W.BOOL
            flag = W.BOOL(True)
            if not delete(msvcrt.get_osfhandle(source.fileno()), 4, ctypes.byref(flag), ctypes.sizeof(flag)):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.unlink(path)
    return receipt['bytes']


# Path and input-handle guards from the same release base_release_tools.py.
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
