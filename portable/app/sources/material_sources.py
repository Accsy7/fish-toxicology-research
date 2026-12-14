"""Acquire pinned research materials into one selected installation directory."""
import argparse
import hashlib
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("material_library_download", HERE / "library_download.py")
D = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(D)
BLOCK = 1024 * 1024
RESERVE = 15 * 1024**3


def require_room(directory, additional):
    if shutil.disk_usage(directory).free < RESERVE + additional:
        raise OSError("目标盘空间不足，需保留 15 GiB 可用空间。")


def catalog():
    return json.loads((HERE / "material_catalog.json").read_text(encoding="utf-8"))


class LocalIndex(dict):
    """Candidates indexed by size. A matching size alone never admits a file."""


def index_local(roots, cancel=None, *, sizes=None):
    if isinstance(roots, LocalIndex):
        return roots
    cancel = cancel or (lambda: None)
    if isinstance(roots, (str, Path)):
        roots = [roots]
    wanted = set(sizes) if sizes is not None else {x["bytes"] for x in catalog()["objects"]}
    out = LocalIndex()
    def include(p):
        try:
            s = p.lstat()
        except OSError:
            return
        if s.st_size in wanted and stat.S_ISREG(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x400:
            out.setdefault(s.st_size, []).append(p)
    for root in roots:
        source = D.safe(root)
        if source.is_file():
            include(source)
            continue
        if not source.is_dir():
            continue
        for parent, dirs, files in os.walk(source, followlinks=False):
            cancel()
            parent = Path(parent)
            children = []
            for name in dirs:
                try:
                    info = (parent/name).lstat()
                except OSError:
                    continue
                if stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
                    children.append(name)
            dirs[:] = children
            for name in files:
                include(parent / name)
    return out


def verify(stream, row, cancel, destination=None, emit=None):
    digest = hashlib.sha256()
    count = 0
    prefix = b""
    while True:
        cancel()
        chunk = stream.read(BLOCK)
        if not chunk:
            break
        if count == 0:
            prefix = chunk[:1024]
        count += len(chunk)
        if count > row["bytes"]:
            return False
        if destination is not None:
            destination.write(chunk)
        digest.update(chunk)
        if emit:
            emit(dict(phase="local-copy", object=row["id"], object_bytes=count, object_total=row["bytes"]))
    return (count == row["bytes"] and digest.hexdigest() == row["sha256"]
            and (row["kind"] != "pdf" or b"%PDF-" in prefix))


def installed_path(target, row):
    return D.safe(Path(target) / "materials" / row["sha256"] / row["filename"])


def install_file(source, target):
    """Publish without overwriting a file another process may have created."""
    if os.name == "nt":
        os.rename(source, target)
    else:
        os.link(source, target)
        os.unlink(source)


class ArchiveRanges(io.RawIOBase):
    """Seek over an approved ZIP without downloading the entire archive."""
    def __init__(self, record, transport, cancel):
        self.url = record["url"]
        transport.validate(self.url)
        self.opener = transport.opener
        self.size = record["archive_bytes"]
        self.pos = 0
        self.cancel = cancel

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        new = (0, self.pos, self.size)[whence] + offset
        if new < 0:
            raise OSError("Negative ZIP offset")
        self.pos = new
        return new

    def read(self, size=-1):
        self.cancel()
        size = min(self.size - self.pos, self.size if size < 0 else size)
        if size <= 0:
            return b""
        if size > 8 * BLOCK:
            raise ValueError("ZIP read exceeds bounded range size")
        end = self.pos + size - 1
        request = urllib.request.Request(self.url, headers={
            "Range": f"bytes={self.pos}-{end}", "Accept-Encoding": "identity",
            "User-Agent": "FishToxicology-Data/1"})
        with self.opener.open(request, timeout=20) as response:
            expected = f"bytes {self.pos}-{end}/{self.size}"
            if response.status != 206 or response.headers.get("Content-Range") != expected:
                raise ValueError("Archive server returned a different byte range")
            data = response.read(size + 1)
        if len(data) != size:
            raise EOFError("Incomplete archive byte range")
        self.pos += size
        return data


def archive_member(row, transport, dest, cancel, emit):
    record = row["historical_archive"]
    require_room(dest.parent, row["bytes"])
    temp = None
    try:
        with zipfile.ZipFile(ArchiveRanges(record, transport, cancel)) as archive:
            member = archive.getinfo(record["archive_member"])
            if (member.file_size, member.compress_size, member.CRC) != (
                    row["bytes"], record["compressed_bytes"], record["crc32"]):
                raise ValueError("Archive member differs from release record")
            with archive.open(member) as src, tempfile.NamedTemporaryFile(
                    dir=dest.parent, prefix=".member-", delete=False) as dst:
                temp = Path(dst.name)
                ok = verify(src, row, cancel, dst, lambda e: emit(dict(e, phase="archive-download")))
                dst.flush()
                os.fsync(dst.fileno())
            if not ok:
                raise ValueError("Archive member differs from pinned SHA-256")
            install_file(temp, dest)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def bioc_export(row, url, transport, dest, cancel):
    require_room(dest.parent, row["bytes"])
    cancel()
    with transport.open(url, 0, None) as response:
        raw = response.read(row["bytes"] + 1)
    if len(raw) != row["bytes"]:
        raise ValueError("NCBI BioC XML 长度已变化。")
    stamp = row["bioc_export_date"].encode("ascii")
    dates = list(re.finditer(rb"(?<=<collection><source>BioC-API</source><date>)[0-9]{8}(?=</date>)", raw))
    if len(dates) != 1 or not re.fullmatch(rb"[0-9]{8}", stamp):
        raise ValueError("NCBI BioC XML 导出日期字段已变化。")
    start, end = dates[0].span()
    restored = raw[:start] + stamp + raw[end:]
    if not verify(io.BytesIO(restored), row, cancel):
        raise ValueError("NCBI BioC XML 正文与冻结版本不一致。")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".bioc-", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(restored)
            stream.flush()
            os.fsync(stream.fileno())
        cancel()
        install_file(temp, dest)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


class Canceled(BaseException):
    def __init__(self, original):
        self.original = original


def obtain(object_id, target_dir, *, local_roots=(), allow_network=True, cancel=None, emit=None):
    data = catalog()
    row = next((entry for entry in data["objects"] if entry["id"] == object_id), None)
    if row is None:
        raise ValueError("Unknown release object")
    cancel_callback = cancel or (lambda: None)
    def check():
        try:
            cancel_callback()
        except Exception as error:
            raise Canceled(error) from error
    try:
        return _obtain(row, data["allowed_hosts"], target_dir, local_roots, allow_network,
                       check, emit or (lambda event: None))
    except Canceled as error:
        raise error.original


def _obtain(row, hosts, target_dir, local_roots, allow_network, cancel, emit, *, transport=None):
    cancel()
    attempts = []
    result = dict(id=row["id"], label=row["label"], bytes=row["bytes"], sha256=row["sha256"],
                  status="needs_input", method=None, path=None, attempts=attempts)
    if row["blocked_reason"]:
        return dict(result, reason=row["blocked_reason"])
    target = D.safe(target_dir)
    dest = installed_path(target, row)
    cache = D.safe(target / ".material-cache" / row["sha256"])
    cache.mkdir(parents=True, exist_ok=True)
    lock = cache / "object.lock"
    if not lock.exists():
        try:
            with D.exclusive_file(D, lock, create=True):
                pass
        except FileExistsError:
            pass
    with D.exclusive_file(D, lock), D.directories([target]):
        if dest.exists():
            with D.protected(dest) as stream:
                if verify(stream, row, cancel):
                    return dict(result, status="ready", method="existing", path=str(dest), reason="已验证安装文件")
            return dict(result, reason="目标同名文件摘要或格式不同，保留原文件。")
        candidates = index_local(local_roots, cancel, sizes=[row["bytes"]]).get(row["bytes"], ())
        dest.parent.mkdir(parents=True, exist_ok=True)
        with D.directories(dest.parents):
            for candidate in candidates:
                cancel()
                temp = None
                try:
                    require_room(dest.parent, row["bytes"])
                    with D.protected(candidate) as src, tempfile.NamedTemporaryFile(
                            dir=dest.parent, prefix=".copy-", delete=False) as dst:
                        temp = Path(dst.name)
                        ok = verify(src, row, cancel, dst, emit)
                        dst.flush()
                        os.fsync(dst.fileno())
                    if ok:
                        install_file(temp, dest)
                        return dict(result, status="ready", method="local-sha256", path=str(dest), reason="本地材料摘要匹配")
                    attempts.append(dict(method="local", outcome="摘要不匹配"))
                except (PermissionError, FileNotFoundError, ValueError) as error:
                    attempts.append(dict(method="local", outcome=type(error).__name__))
                finally:
                    if temp:
                        temp.unlink(missing_ok=True)
            if not allow_network:
                return dict(result, reason="离线模式下未找到同摘要材料")
            transport = transport or D.PublicHTTP(hosts)
            for url in row["urls"]:
                cancel()
                source_key = hashlib.sha256(url.encode()).hexdigest()[:24]
                source_cache = D.safe(cache / source_key)
                source_cache.mkdir(exist_ok=True)
                entry = dict(bytes=row["bytes"], sha256=row["sha256"], urls=[url], access="public")
                partial = D.safe(source_cache / "material.part")
                early_offset = partial.stat().st_size if partial.is_file() else 0
                def reserve(n):
                    require_room(source_cache, n)
                try:
                    require_room(source_cache, max(0, row["bytes"] - early_offset))
                    def retry(attempt, delay):
                        emit(dict(phase="retry", object=row["label"], attempt=attempt, delay=delay))
                    if "bioc_export_date" in row:
                        D.retry_transfer(lambda: bioc_export(row, url, transport, dest, cancel), cancel, retry)
                        attempts.append(dict(method="bioc-export", host=urlsplit(url).hostname, outcome="verified"))
                        return dict(result, status="ready", method="bioc-export", path=str(dest),
                                    reason="已从 NCBI 取回 XML，恢复原导出日期并核对全文摘要。")
                    def direct(fresh=False):
                        return D.acquire(D, source_cache, "material", entry, transport, cancel,
                                         lambda event: emit(dict(event, object=row["label"])), reserve, fresh=fresh)
                    try:
                        part, check = D.retry_transfer(direct, cancel, retry)
                    except D.DamagedTransfer:
                        emit(dict(phase="重新下载校验异常的文件", object=row["label"]))
                        part, check = direct(fresh=True)
                except (ValueError, OSError, EOFError, http.client.HTTPException) as error:
                    # Only the frozen public hostname is recorded; redirect query tokens are transient.
                    attempts.append(dict(method="https", host=urlsplit(url).hostname, outcome=str(error)[:180]))
                    continue
                with D.protected(part) as handle:
                    if check["identity"] != D.file_identity(handle):
                        raise ValueError("Verified cache changed before installation")
                    if row["kind"] == "pdf" and b"%PDF-" not in handle.read(1024):
                        return dict(result, reason="来源提供的文件不是 PDF。")
                install_file(part, dest)
                for suffix in (".owner.json", ".http.json"):
                    D.safe(source_cache / ("material" + suffix)).unlink(missing_ok=True)
                attempts.append(dict(method="https", host=urlsplit(url).hostname, outcome="verified"))
                return dict(result, status="ready", method="https", path=str(dest), reason="已按冻结长度和摘要下载")
            if row.get("historical_archive"):
                try:
                    archive_member(row, transport, dest, cancel, emit)
                except (ValueError, OSError, EOFError, KeyError, http.client.HTTPException, zipfile.BadZipFile) as error:
                    attempts.append(dict(method="archive-member", outcome=type(error).__name__ + ": " + str(error)[:120]))
                else:
                    attempts.append(dict(method="archive-member", outcome="verified"))
                    return dict(result, status="ready", method="archive-member", path=str(dest), reason="已从定版 ZIP 取得并核对原料")
    summary = "；".join(f"{a.get('host') or a['method']} {a['outcome']}" for a in attempts
                       if a["method"] != "local")
    reason = "未取得匹配原件，可选择有权使用的本地目录后续装。"
    return dict(result, reason=reason + (" 本次来源结果：" + summary if summary else ""))


def inspect(target, source_dir=None):
    data = catalog()
    known = index_local([source_dir]) if source_dir else {}
    results = []
    for row in data["objects"]:
        status, reason = "blocked", row["blocked_reason"]
        dest = installed_path(target, row)
        if not reason and dest.is_file():
            with D.protected(dest) as stream:
                ok = verify(stream, row, lambda: None)
            status, reason = ("verified", "已验证安装文件") if ok else ("failed", "目标同名文件摘要或格式不同")
        elif not reason and (row["urls"] or row["bytes"] in known):
            status, reason = "available", "有固定来源或同长度本地候选，运行时校验摘要"
        elif not reason:
            reason = "须选择有权使用的本地原件"
        results.append(dict(id=row["id"], label=row["label"], status=status, reason=reason, optional=row["optional"]))
    return results


def run(target, source_dir, cancel_check, emit_progress):
    candidates = index_local([source_dir], cancel_check) if source_dir else LocalIndex()
    rows = []
    for obj in catalog()["objects"]:
        r = obtain(obj["id"], target, local_roots=candidates, cancel=cancel_check, emit=emit_progress)
        rows.append(dict(id=obj["id"], label=obj["label"], status="verified" if r["status"]=="ready" else "blocked",
                         reason=r["reason"], optional=obj["optional"], receipt=r))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    get = sub.add_parser("get")
    get.add_argument("id")
    get.add_argument("--target", required=True)
    get.add_argument("--local", action="append", default=[])
    get.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    result = catalog() if args.action=="list" else obtain(args.id,args.target,local_roots=args.local,allow_network=not args.offline)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if args.action=="list" or result["status"]=="ready" else 2)
