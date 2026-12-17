"""Per-user transactional state. The research databases are never opened for writes."""
from contextlib import closing, contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
import uuid
from types import SimpleNamespace

from diagnostics import Fault, classify

VERSION = "2.0.0-rc.11"
SCHEMA = 2
MAX_MANAGEMENT_BACKUP = 16*1024**3
KINDS = {"migrate_library","verify_library","catalog_zip","base_media","restore_library","repair_library","adopt_legacy","personal_import","personal_index","personal_restore","personal_embed","export_library","audit","names_local","names_online","ecotox","ecotox_local","bioassay","pathways","pubchem","documents","base","verify","rollback","example","archive"}
STATES = ("queued","running","cancelling","cancelled","complete","interrupted","failed","blocked")
LEGACY_GROUPS=("epa-toxval","fulltext","kegg-local","molecular-sources","originals","rebuilt-sources",
               "source-catalogs","toxref","ecotox","reactome-goa","activity-source","bioassay-snapshots","synonym-source")
COMPONENTS = ("base","personal","names","documents","pubchem","bioassay","ecotox","pathways","archive",
              *("legacy-"+g for g in LEGACY_GROUPS))
DDL = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS library(
 id TEXT PRIMARY KEY, location TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
 owner TEXT, created INTEGER NOT NULL, mode TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS generation(
 id TEXT PRIMARY KEY, library TEXT REFERENCES library(id), component TEXT NOT NULL,
 revision TEXT NOT NULL, receipt TEXT NOT NULL, created INTEGER NOT NULL, checked INTEGER NOT NULL,
 UNIQUE(library,component,revision));
CREATE TABLE IF NOT EXISTS current(
 library TEXT REFERENCES library(id), component TEXT, generation TEXT NOT NULL REFERENCES generation(id),
 changed INTEGER NOT NULL, PRIMARY KEY(library,component));
CREATE TABLE IF NOT EXISTS activation(
 sequence INTEGER PRIMARY KEY, library TEXT NOT NULL, component TEXT NOT NULL,
 before_id TEXT, after_id TEXT NOT NULL, reason TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS job(
 id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, library TEXT REFERENCES library(id),
 kind TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL,
 progress TEXT NOT NULL DEFAULT '{}', error TEXT, receipt TEXT, parent_id TEXT,
 created INTEGER NOT NULL, updated INTEGER NOT NULL, attempts INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS bytime ON job(created DESC,id DESC);
CREATE INDEX IF NOT EXISTS queue ON job(status,created);
CREATE INDEX IF NOT EXISTS bylib ON job(library,updated DESC);
CREATE INDEX IF NOT EXISTS history ON job(library,(status IN ('queued','running','cancelling')) DESC,created DESC);
CREATE TABLE IF NOT EXISTS event(
 sequence INTEGER PRIMARY KEY, job TEXT REFERENCES job(id),
 kind TEXT NOT NULL, fields TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS byjob ON event(job,sequence);
CREATE TABLE IF NOT EXISTS verified(
 path TEXT PRIMARY KEY, identity TEXT NOT NULL, sha TEXT NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS source_digest(
 path TEXT PRIMARY KEY, identity TEXT NOT NULL, md5 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy(
 library TEXT NOT NULL REFERENCES library(id), legacy_id TEXT NOT NULL, status TEXT NOT NULL,
 imported INTEGER NOT NULL, PRIMARY KEY(library,legacy_id));
CREATE TABLE IF NOT EXISTS checkpoint(
 id TEXT PRIMARY KEY, library TEXT NOT NULL, data TEXT NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS block(
 id TEXT NOT NULL REFERENCES checkpoint(id) ON DELETE CASCADE,
 start INTEGER NOT NULL, length INTEGER NOT NULL, sha TEXT NOT NULL, PRIMARY KEY(id,start));
CREATE TABLE IF NOT EXISTS plan(
 job TEXT PRIMARY KEY REFERENCES job(id), sha TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS download(
 id TEXT PRIMARY KEY, sha TEXT NOT NULL, updated INTEGER NOT NULL);
PRAGMA user_version=2;
COMMIT;
"""


def pack(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",",":"), sort_keys=True, allow_nan=False)


def verified_receipt(row):
    """Verify the exact canonical text persisted by _activate before decoding it."""
    component=row["component"]
    raw=row["receipt"]
    revision=row["revision"]
    # signature([component,receipt]) is a compact JSON array. Reading the
    # persisted payload avoids re-sorting and serializing thousands of paths.
    expected=hashlib.sha256(pack([row["library"],component,revision]).encode()).hexdigest()
    if expected!=row["id"] or component not in COMPONENTS or not isinstance(raw,str):
        raise Fault("damaged_state")
    h=hashlib.sha256(b"["+pack(component).encode()+b",")
    h.update(raw.encode())
    h.update(b"]")
    if h.hexdigest()!=revision:
        raise Fault("damaged_state","登记内容与版本摘要不符。")
    return json.loads(raw)


def tick():
    return time.time_ns()//1000000


def uid():
    return uuid.uuid4().hex


_DRIVES = {letter+":": letter+":\\" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])",re.I)
_INVALID_WIN_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]|~[0-9]+(?:[.]|$)')


def local_path(value):
    """Build an absolute path from a known root and individual file names.

    The user can choose a local folder on any drive. Reject device/UNC roots,
    alternate streams, DOS aliases and ambiguous names before any file access.
    This check does not replace the individual library or backup identity check.
    """
    try:
        raw=os.fspath(value)
    except TypeError as exc:
        raise Fault("unsafe_path") from exc
    if not isinstance(raw,str) or "\x00" in raw or raw.startswith(("//","\\\\")):
        raise Fault("unsafe_path")
    source=Path(raw)
    if not source.is_absolute() or len(source.parts)<2:
        raise Fault("unsafe_path")
    if os.name=="nt":
        anchor=_DRIVES.get(source.drive.upper())
        if not anchor or not re.match(r"^[A-Za-z]:[\\/]",raw):
            raise Fault("unsafe_path")
    else:
        anchor="/"
    names=[]
    for part in source.parts[1:]:
        name=os.path.basename(part)
        if name!=part or name in ("",".",".."):
            raise Fault("unsafe_path")
        if os.name=="nt" and (name.endswith((" ",".")) or _INVALID_WIN_NAME.search(name)
                              or _DEVICE.fullmatch(name.partition(".")[0].rstrip(" "))):
            raise Fault("unsafe_path")
        names.append(name)
    return Path(anchor,*names)


def safe(value, *, file=False):
    p=local_path(value)
    for member in reversed((p,*p.parents)):
        try:
            item=member.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(item.st_mode) or getattr(item,"st_file_attributes",0)&0x400:
            raise Fault("unsafe_path")
        if member==p and not stat.S_ISDIR(item.st_mode):
            if not stat.S_ISREG(item.st_mode) or item.st_nlink!=1:
                raise Fault("unsafe_path")
    if file and not p.is_file():
        raise Fault("missing",p.name)
    return p


def identity(path):
    p=safe(path,file=True)
    if os.name=="nt":
        from portable_common import ident
        return pack(ident(p))
    s=p.stat()
    return pack([s.st_dev,s.st_ino,s.st_size,s.st_ctime_ns,s.st_mtime_ns,s.st_nlink])


def read_object(path,limit=1024**2):
    with safe(path,file=True).open("rb") as src:
        data=src.read(limit+1)
    if len(data)>limit:
        raise Fault("source_invalid","登记文件超出大小限制。")
    doc=json.loads(data)
    if not isinstance(doc,dict):
        raise Fault("source_invalid","登记文件格式错误。")
    return doc


def atomic(path,data):
    path=safe(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=safe(path.with_name("."+uid()+".tmp"))
    try:
        with temp.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp,safe(path))
    finally:
        temp.unlink(missing_ok=True)


def publish(part,target):
    # A second writer must never be overwritten on a race.
    if os.name=="nt":
        safe(part).rename(safe(target))
    else:
        os.link(safe(part),safe(target))
        part.unlink()



def validate_state(con,*,full=False):
    """Accept issued management schemas only, before running any additive DDL."""
    schema="SELECT type,name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
    with closing(sqlite3.connect(":memory:")) as expected:
        expected.executescript(DDL)
        rows=expected.execute(schema).fetchall()
    # Early schema-2 builds added these objects in sequence. Missing a core
    # table must never turn into an apparently successful empty migration.
    earlier=(set(),{"history"},{"history","source_digest"},{"history","source_digest","plan","download"})
    actual=[tuple(row) for row in con.execute(schema)]
    if (con.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA or
            not any(actual==[r for r in rows if r[1] not in missing] for missing in earlier)):
        raise Fault("damaged_state","管理记录的表或索引不完整，原文件已保留。")
    check="PRAGMA integrity_check" if full else "PRAGMA quick_check"
    if con.execute(check).fetchone()[0]!="ok" or con.execute("PRAGMA foreign_key_check").fetchone():
        raise Fault("damaged_state","管理记录未通过完整性检查。")

    # Foreign keys alone cannot tell that a valid generation belongs to a
    # different library, or that a retry points at another job family.
    queries=(
        """SELECT 1 FROM current c JOIN generation g ON c.generation=g.id
           WHERE c.library IS NOT g.library OR c.component IS NOT g.component LIMIT 1""",
        """SELECT 1 FROM settings s WHERE key='selected'
           AND NOT EXISTS(SELECT 1 FROM library WHERE id=s.value) LIMIT 1""",
        """SELECT 1 FROM job j LEFT JOIN job p ON p.id=j.parent_id
           WHERE j.parent_id IS NOT NULL AND
           (p.id IS NULL OR j.library IS NOT p.library OR j.kind IS NOT p.kind) LIMIT 1""",
        """SELECT 1 FROM generation WHERE library IS NULL OR NOT json_valid(receipt)
           OR json_type(receipt)!='object' LIMIT 1""",
        """SELECT 1 FROM job WHERE library IS NULL OR NOT json_valid(source)
           OR json_type(source)!='object' OR NOT json_valid(progress) OR json_type(progress)!='object'
           OR (error IS NOT NULL AND (NOT json_valid(error) OR json_type(error)!='object'))
           OR (receipt IS NOT NULL AND (NOT json_valid(receipt) OR json_type(receipt)!='object')) LIMIT 1""",
    )
    try:
        invalid=any(con.execute(sql).fetchone() for sql in queries)
    except sqlite3.OperationalError as exc:
        if "malformed JSON" not in str(exc):
            raise
        invalid=True
    if invalid:
        raise Fault("damaged_state","管理记录中的资料库、任务或版本对应关系不完整。")
    if full:
        cursor=con.execute("SELECT id,library,component,revision,receipt FROM generation")
        cursor.row_factory=sqlite3.Row
        for generation in cursor:
            verified_receipt(generation)
    parents=dict(con.execute("SELECT id,parent_id FROM job WHERE parent_id IS NOT NULL"))
    while parents:
        key=next(iter(parents))
        seen=set()
        while key in parents:
            seen.add(key)
            key=parents.pop(key)
        if key in seen:
            raise Fault("damaged_state","接续任务引用了自身。")


def selector_stamp(path):
    try:
        st=path.lstat()
    except FileNotFoundError:
        return None
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns


class Store:
    def __init__(self,home):
        self.home=safe(home)
        self.home.mkdir(parents=True,exist_ok=True)
        self._selector=safe(self.home/"active-store.json")
        self._selection=selector_stamp(self._selector)
        witness=safe(self.home/"initialized.json")
        try:
            history=read_object(witness,4096) if witness.exists() else {}
        except (ValueError,Fault) as exc:
            if self._selection is None:
                raise Fault("damaged_state","管理记录的初始化标记损坏。请恢复管理记录。") from exc
            history={}  # A verified offline restore can repair a damaged marker.
        if self._selection is not None:
            try:
                config=read_object(self._selector,4096)
            except (ValueError,Fault) as exc:
                raise Fault("damaged_state","管理记录指针损坏。请恢复管理记录。") from exc
            name=config.get("database","")
            if not isinstance(name,str) or not re.fullmatch(r"tasks-[a-f0-9]{32}\.sqlite",name):
                raise Fault("damaged_state","管理记录指针无效。")
            self.db=safe(self.home/name)
            if not self.db.is_file():
                raise Fault("damaged_state","已恢复的管理记录不在原位置。")
        else:
            # A restored profile keeps its old tasks.sqlite. If cleanup removed
            # the selector, opening that file would silently undo the recovery.
            # Older versions did not leave a marker, so check their copies too.
            if (history.get("restored") or any(self.home.glob("tasks-*.sqlite"))
                    or any(self.home.glob("prior-*.json"))):
                raise Fault("damaged_state","找不到恢复后的管理记录指针。已保留原文件，请恢复管理记录。")
            self.db=safe(self.home/"tasks.sqlite")
        for suffix in ("-wal","-shm","-journal"):
            safe(str(self.db)+suffix)
        self._last={}
        self._latest={}
        self._digests=threading.local()
        self._cache_epoch=0
        new=not self.db.exists()
        if new and (witness.exists() or any(Path(str(self.db)+s).exists() for s in ("-wal","-journal","-shm"))
                    or any(safe(self.home/"backups").glob("management-*.*"))):
            raise Fault("damaged_state","检测到旧管理记录，但当前文件缺失。请核对管理目录或恢复备份。")
        if new:
            # A power loss or a full disk on first launch must not leave an
            # empty tasks.sqlite indistinguishable from a truncated history.
            with tempfile.TemporaryDirectory(prefix="initializing-",dir=self.home) as scratch:
                fresh=safe(Path(scratch)/"new.sqlite")
                with closing(sqlite3.connect(fresh,isolation_level=None)) as con:
                    con.executescript(DDL)
                if self.db.exists():
                    raise Fault("busy")
                os.rename(fresh,self.db)
        st=self.db.stat()
        self._file_id=(st.st_dev,st.st_ino)
        with self.connection() as con:
            rev=con.execute("PRAGMA user_version").fetchone()[0]
            if rev>SCHEMA:
                raise Fault("version_conflict","管理记录来自更新版本。请用相同版本打开。")
            validate_state(con)
            if con.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower()!="wal":
                raise Fault("damaged_state","需要支持本机数据库事务的磁盘。")
            con.executescript(DDL)
        if self._selection is not None and history.get("restored") is not True:
            atomic(witness,pack(dict(schema=SCHEMA,restored=True)).encode())
        elif not witness.exists():
            atomic(witness,pack(dict(schema=SCHEMA)).encode())
        with self.connection(write=True) as con:
            for row in con.execute("SELECT id,stage FROM job WHERE status IN ('running','cancelling','queued')").fetchall():
                error=dict(Fault("interrupted").public(),stage=row["stage"])
                con.execute("UPDATE job SET status='interrupted',stage='已中断',error=?,updated=? WHERE id=?",
                            (pack(error),tick(),row["id"]))
                self._event(con,row["id"],"interrupted",{})

    def _check_selection(self):
        if selector_stamp(self._selector)!=self._selection:
            raise Fault("damaged_state","管理记录指针已变化，已停止写入。请关闭程序并核对管理记录。")

    def _active_file(self):
        self._check_selection()
        db=safe(self.db)
        try:
            st=db.stat()
        except FileNotFoundError as exc:
            raise Fault("damaged_state","管理文件缺失，已停止写入。") from exc
        if not st.st_size or (st.st_dev,st.st_ino)!=self._file_id:
            raise Fault("damaged_state","管理文件为空或已更换，已停止写入。")
        return db

    @contextmanager
    def connection(self,write=False,*,timeout=10):
        db=self._active_file()
        # Never let a vanished database be silently re-created by a poll.
        con=sqlite3.connect(db.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=timeout)
        con.row_factory=sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("PRAGMA synchronous=FULL")
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
            if write:
                self._active_file()
                con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.rollback()
            raise
        finally:
            con.close()

    def backup(self):
        # SQLite's online backup captures committed pages, including any WAL.
        folder=safe(self.home/"backups")
        folder.mkdir(exist_ok=True)
        path=safe(folder/("management-"+str(tick())+"-"+uid()[:8]+".sqlite"))
        with tempfile.TemporaryDirectory(prefix="preparing-",dir=folder) as scratch:
            pending=safe(Path(scratch)/"copy.sqlite")
            with closing(sqlite3.connect(pending)) as dest:
                dest.execute("PRAGMA trusted_schema=OFF")
                # Hold one read snapshot while copying in small steps. Ongoing
                # WAL writes no longer force an unbounded sequence of restarts.
                with self.connection() as src:
                    src.execute("BEGIN")
                    pages=src.execute("PRAGMA page_count").fetchone()[0]
                    size=pages*src.execute("PRAGMA page_size").fetchone()[0]
                    if size>MAX_MANAGEMENT_BACKUP:
                        raise Fault("backup_limit")
                    if shutil.disk_usage(folder).free<size+4096:
                        raise Fault("space","管理记录备份需要约 "+str((size+1024**2-1)//1024**2)+" MiB。")
                    progress_at=time.monotonic()
                    def advance(status,remaining,total):
                        nonlocal progress_at
                        if status in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
                            if time.monotonic()-progress_at>10:
                                raise Fault("busy","管理记录暂时不能复制。")
                        else:
                            progress_at=time.monotonic()
                    src.backup(dest,pages=256,progress=advance,sleep=0.1)
                dest.execute("PRAGMA journal_mode=DELETE")
                validate_state(dest,full=True)
            with pending.open("r+b") as stream:
                os.fsync(stream.fileno())
                sha=hashlib.file_digest(stream,"sha256").hexdigest()
            meta=dict(schema=SCHEMA,version=VERSION,created=tick(),file=path.name,
                      sha256=sha,bytes=pending.stat().st_size)
            if meta["bytes"]>MAX_MANAGEMENT_BACKUP:
                raise Fault("backup_limit")
            # The recovery picker enumerates .sqlite files. Prepare both files
            # and publish the database last. A crash cannot expose a new
            # selectable database before its own checksum is in place.
            staged=pending.with_suffix(".json")
            note=path.with_suffix(".json")
            atomic(staged,pack(meta).encode())
            self._active_file()
            if path.exists() or note.exists():
                raise Fault("version_conflict","同名备份已存在，请重新备份。")
            prepared=staged.stat()
            publish(staged,note)
            try:
                self._active_file()
                publish(pending,path)
            except BaseException as failure:
                # Never remove a concurrent replacement, or the sidecar of
                # a completed rename/link interrupted immediately afterwards.
                try:
                    if (pending.exists() and (not path.exists() or not path.samefile(pending))
                            and note.exists() and os.path.samestat(prepared,safe(note).stat())
                            and note.stat().st_size==prepared.st_size and note.read_bytes()==pack(meta).encode()):
                        note.unlink()
                except (OSError,Fault) as cleanup:
                    failure.add_note("Could not clean up the backup descriptor: "+type(cleanup).__name__)
                raise
        return path

    def get(self,table,key):
        if table not in ("library","generation","job","checkpoint"):
            raise Fault("invalid_request")
        with self.connection() as con:
            row=con.execute("SELECT * FROM "+table+" WHERE id=?",(key,)).fetchone()
        if not row:
            raise Fault("missing")
        return dict(row)

    @staticmethod
    def _event(con,job,kind,fields):
        con.execute("INSERT INTO event(job,kind,fields,created) VALUES(?,?,?,?)",(job,kind,pack(fields),tick()))

    def event(self,job,kind,fields):
        with self.connection(write=True) as con:
            self._event(con,job,kind,fields)

    def events(self,job):
        with self.connection() as con:
            rows=con.execute("SELECT * FROM event WHERE job=? ORDER BY sequence DESC LIMIT 100",(job,)).fetchall()
        return [dict(kind=r["kind"],fields=json.loads(r["fields"]),created=r["created"]) for r in rows]

    def connect(self,location,mode,owner=None,*,select=True,stamp=None):
        root=safe(location)
        if not root.is_dir() or mode not in ("attached","created","example"):
            raise Fault("no_library")
        if owner is not None:
            owner=str(safe(owner))
        normalized=os.path.normcase(str(root))
        if stamp is not None:
            if not re.fullmatch("[0-9a-f]{32}",stamp):
                raise Fault("unsafe_path")
            normalized+="|"+stamp
        with self.connection(write=True) as con:
            con.execute("""INSERT INTO library VALUES(?,?,?,?,?,?) ON CONFLICT(normalized)
                DO UPDATE SET owner=coalesce(excluded.owner,library.owner)""",
                (uid(),str(root),normalized,owner,tick(),mode))
            key=con.execute("SELECT id FROM library WHERE normalized=?",(normalized,)).fetchone()[0]
            if select:
                con.execute("INSERT OR REPLACE INTO settings VALUES('selected',?)",(key,))
        return key

    def select(self,key):
        record=self.get("library",key)
        if not safe(record["location"]).is_dir():
            raise Fault("missing","资料盘未接入。")
        with self.connection(write=True) as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES('selected',?)",(key,))

    def selected(self):
        with self.connection() as con:
            chosen=con.execute("SELECT value FROM settings WHERE key='selected'").fetchone()
            return chosen[0] if chosen else None

    def libraries(self):
        with self.connection() as con:
            return [dict(r) for r in con.execute("SELECT id,location,mode,created FROM library ORDER BY created DESC")]

    def import_legacy(self,library,owner):
        path=safe(Path(owner)/"runtime/data-preparation/state.json")
        if not path.is_file():
            return 0
        doc=read_object(path,4*1024**2)
        if not isinstance(doc.get("jobs"),dict):
            raise Fault("source_invalid","旧版任务清单格式错误。")
        location=Path(self.get("library",library)["location"])
        count=0
        with self.connection(write=True) as con:
            for key,item in doc["jobs"].items():
                if not re.fullmatch(r"[a-f0-9]{32}",key) or not isinstance(item,dict):
                    continue
                spec=item.get("spec")
                directories=spec.get("directories") if isinstance(spec,dict) else None
                target=directories.get("target") if isinstance(directories,dict) else None
                if not isinstance(target,str) or Path(target)!=location:
                    continue
                status=item.get("status")
                if status not in STATES:
                    status="unknown"
                count+=con.execute("INSERT OR IGNORE INTO legacy VALUES(?,?,?,?)",(library,key,status,tick())).rowcount
        return count

    def enqueue(self,library,kind,source,request_id,*,parent=None,transaction=None):
        if kind not in KINDS or not isinstance(source,dict):
            raise Fault("invalid_request")
        # A 300,000-entry selection occupies at most 50,000 Base64 characters.
        limit=16384
        if kind=="export_library" and source.get("scope")=="files" and isinstance(source.get("query"),dict):
            bits=source["query"].get("file_bits")
            if isinstance(bits,str) and len(bits)<=50000:
                limit+=len(bits)
        if len(pack(source))>limit:
            raise Fault("invalid_request")
        if not isinstance(request_id,str) or not re.fullmatch("[0-9A-Za-z-]{8,80}",request_id):
            raise Fault("invalid_request")
        if not library:
            raise Fault("no_library")
        key=uid()
        with (self.connection(write=True) if transaction is None else nullcontext(transaction)) as con:
            old=con.execute("SELECT * FROM job WHERE request_id=?",(request_id,)).fetchone()
            if old:
                if (old["library"]!=library or old["kind"]!=kind
                        or old["source"]!=pack(source) or old["parent_id"]!=parent):
                    raise Fault("version_conflict","同一次点击的参数发生改变。")
                return old["id"]
            if not con.execute("SELECT id FROM library WHERE id=?",(library,)).fetchone():
                raise Fault("no_library")
            if parent:
                original=con.execute("SELECT * FROM job WHERE id=?",(parent,)).fetchone()
                if not original or original["library"]!=library or original["kind"]!=kind or original["status"] not in (
                        "failed","blocked","cancelled","interrupted"):
                    raise Fault("invalid_request","只能继续已停止、失败或中断的任务。")
            match=con.execute("""SELECT id FROM job WHERE library=? AND kind=? AND source=?
                AND status IN ('queued','running','cancelling') LIMIT 1""",(library,kind,pack(source))).fetchone()
            if match:
                return match["id"]
            now=tick()
            con.execute("""INSERT INTO job(id,request_id,library,kind,source,status,stage,parent_id,created,updated)
                VALUES(?,?,?,?,?,'queued','等待执行',?,?,?)""",(key,request_id,library,kind,pack(source),parent,now,now))
            self._event(con,key,"queued",{})
        return key

    def retry(self,job,request):
        row=self.get("job",job)
        return self.enqueue(row["library"],row["kind"],json.loads(row["source"]),request,parent=job)

    def claim(self):
        with self.connection(write=True,timeout=0.5) as con:
            row=con.execute("SELECT * FROM job WHERE status='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if row is None:
                return None
            con.execute("UPDATE job SET status='running',stage='准备资料',attempts=attempts+1,updated=? WHERE id=?",
                        (tick(),row["id"]))
            self._event(con,row["id"],"running",{})
            return dict(row)

    def cancel(self,job,library=None,*,transaction=None):
        with (self.connection(write=True) if transaction is None else nullcontext(transaction)) as con:
            row=con.execute("SELECT status,library FROM job WHERE id=?",(job,)).fetchone()
            if not row:
                raise Fault("missing")
            if library is not None and (row["library"]!=library or not con.execute(
                    "SELECT 1 FROM settings WHERE key='selected' AND value=?",(library,)).fetchone()):
                raise Fault("version_conflict","资料库已切换。请到对应资料库的任务记录中操作。")
            if row[0]=="queued":
                target="cancelled"
            elif row[0]=="running":
                target="cancelling"
            else:
                return row[0]
            con.execute("""UPDATE job SET status=?,updated=?,
                        stage=CASE WHEN status='queued' THEN '已停止' ELSE stage END WHERE id=?""",
                        (target,tick(),job))
            self._event(con,job,target,{})
            return target

    def update(self,job,stage,**fields):
        # Only the running row changes. Commit at most twice a second per stage.
        now=time.monotonic()
        payload={k:v for k,v in fields.items() if k in (
            "label","done","total","unit","retry","wait","rate","eta","mode","connections","received","reused","code","item","count")}
        self._latest[job]=payload
        previous=self._last.get(job)
        if previous and stage==previous[0] and now-previous[1]<.5 and fields.get("done",-1)!=fields.get("total"):
            return
        with self.connection(write=True) as con:
            if not con.execute("UPDATE job SET progress=?,stage=?,updated=? WHERE id=? AND status='running'",
                    (pack(payload),stage[:120],tick(),job)).rowcount:
                raise Fault("cancelled")
        self._last[job]=(stage,now)

    def finish(self,job,status,receipt=None,*,error=None,changes=(),migration=None):
        if status not in ("complete","failed","blocked","interrupted","cancelled"):
            raise Fault("invalid_request")
        with self.connection(write=True,timeout=2) as con:
            item=con.execute("SELECT * FROM job WHERE id=?",(job,)).fetchone()
            if item is None or item["status"] not in ("running","cancelling"):
                raise Fault("version_conflict")
            if item["status"]=="cancelling":
                status="cancelled"
                receipt=None
                error=Fault("cancelled")
            if status=="complete":
                target=item["library"]
                if item["kind"]=="migrate_library":
                    if not migration or migration["key"]!=receipt.get("destination"):
                        raise Fault("version_conflict")
                    target=migration["key"]
                    location=migration["root"]
                    normalized=os.path.normcase(location)+"|"+migration["stamp"]
                    if con.execute("SELECT 1 FROM library WHERE normalized=?",(normalized,)).fetchone():
                        raise Fault("version_conflict","新库已登记，请先核对资料。")
                    con.execute("INSERT INTO library VALUES(?,?,?,?,?,?)",
                                (target,location,normalized,None,tick(),"created"))
                for change in changes:
                    self._activate(con,target,change,item["kind"])
            details=pack(dict(error.public(local=True),stage=item["stage"])) if error else None
            stage="已完成" if status=="complete" else (str(error) if error else "已停止")
            progress=self._latest.get(job)
            con.execute("UPDATE job SET status=?,stage=?,error=?,receipt=?,updated=?,progress=? WHERE id=?",
                        (status,stage,details,pack(receipt) if receipt is not None else None,tick(),
                         pack(progress) if progress is not None else item["progress"],job))
            self._event(con,job,status,{"code":error.code} if error else {})
        self._last.pop(job,None)
        self._latest.pop(job,None)
        return status

    def _activate(self,con,library,change,reason):
        component=change["component"]
        revision=change["revision"]
        if component not in COMPONENTS or not re.fullmatch("[0-9a-f]{64}",revision):
            raise Fault("source_invalid")
        key=hashlib.sha256(pack([library,component,revision]).encode()).hexdigest()
        now=tick()
        current=con.execute("SELECT generation FROM current WHERE library=? AND component=?",
                            (library,component)).fetchone()
        previous=current[0] if current else None
        if "expected" in change and change["expected"]!=previous:
            raise Fault("version_conflict")
        con.execute("""INSERT INTO generation VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(library,component,revision) DO UPDATE SET checked=excluded.checked,receipt=excluded.receipt""",
            (key,library,component,revision,pack(change["receipt"]),now,now))
        if previous!=key:
            con.execute("INSERT OR REPLACE INTO current VALUES(?,?,?,?)",(library,component,key,now))
            con.execute("INSERT INTO activation(library,component,before_id,after_id,reason,created) VALUES(?,?,?,?,?,?)",
                        (library,component,previous,key,reason,now))

    def current(self,library,component):
        with self.connection() as con:
            row=con.execute("""SELECT g.* FROM generation g JOIN current c ON c.generation=g.id
                WHERE c.library=? AND c.component=?""",(library,component)).fetchone()
        if not row:
            return None
        if row["library"]!=library or row["component"]!=component:
            raise Fault("damaged_state")
        return dict(dict(row),receipt=json.loads(row["receipt"]))

    def selected_binding(self,library,component,*,metadata=True):
        """Read the selected library and its exact binding in one snapshot."""
        with self.connection() as con:
            con.execute("BEGIN")
            record=con.execute("""SELECT l.* FROM library l JOIN settings s ON l.id=s.value
                                  WHERE s.key='selected' AND l.id=?""",(library,)).fetchone()
            if not record:
                raise Fault("version_conflict")
            columns="g.*" if metadata else "g.id,g.revision"
            row=con.execute(f"""SELECT {columns} FROM current c
                LEFT JOIN generation g ON c.generation=g.id AND c.library=g.library AND c.component=g.component
                WHERE c.library=? AND c.component=?""",(library,component)).fetchone()
        if not row:
            return dict(record),None
        if row["id"] is None:
            raise Fault("damaged_state")
        return dict(record),dict(row)

    def set_registration(self,library,generation,action):
        # The management entry and the read-only query binding are independent.
        if action not in ("enabled","disabled","removed"):
            raise Fault("invalid_request")
        with self.connection(write=True) as con:
            row=con.execute("SELECT library FROM generation WHERE id=?",(generation,)).fetchone()
            if not row or row[0]!=library:
                raise Fault("version_conflict")
            con.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",("copy:"+generation,action))

    def registration(self,generation):
        with self.connection() as con:
            row=con.execute("SELECT value FROM settings WHERE key=?",("copy:"+generation,)).fetchone()
            return row[0] if row else "enabled"

    def version_delta(self,library,generation):
        """Compare registered file digests, counting repeated content once per copy."""
        from collections import Counter
        if not isinstance(generation,str) or not re.fullmatch("[0-9a-f]{64}",generation):
            raise Fault("invalid_request")
        with self.connection() as con:
            row=con.execute("""SELECT t.component,t.receipt AS selected,a.id,a.receipt,a.revision
                    FROM generation t LEFT JOIN current c ON c.library=t.library AND c.component=t.component
                    LEFT JOIN generation a ON a.id=c.generation WHERE t.library=? AND t.id=?""",
                    (library,generation)).fetchone()
        if not row:
            raise Fault("version_conflict")
        current=json.loads(row["receipt"]) if row["receipt"] else {}
        selected=json.loads(row["selected"])
        a=Counter(current.get("files",{}).values())
        b=Counter(selected.get("files",{}).values())
        return dict(component=row["component"],expected=row["id"],current=current.get("label"),
                    revision=row["revision"],shared=sum((a&b).values()),outgoing=sum((a-b).values()),
                    incoming=sum((b-a).values()))

    def version_page(self,library,offset=0,component="",term="",*,limit=25):
        if (type(offset) is not int or not 0<=offset<=10**9 or type(limit) is not int or not 1<=limit<=100
                or not isinstance(component,str) or (component and component not in COMPONENTS)
                or not isinstance(term,str) or len(term)>80):
            raise Fault("invalid_request")
        where="g.library=?"
        params=[library]
        if component:
            where+=" AND g.component=?"
            params.append(component)
        if term.strip():
            where+=" AND (instr(g.revision,?)>0 OR instr(lower(json_extract(g.receipt,'$.label')),?)>0)"
            params.extend([term.strip().lower()]*2)
        with self.connection() as con:
            # Count and select from the same snapshot, even during an activation.
            con.execute("BEGIN")
            total=con.execute("SELECT count(*) FROM generation g WHERE "+where,params).fetchone()[0]
            offset=min(offset,max(0,(total-1)//limit*limit))
            data=con.execute("""SELECT g.id,g.component,g.revision,g.checked,g.created,c.changed,
                    coalesce(s.value,'enabled') AS registration,(c.generation IS NOT NULL) AS active,
                    json_extract(g.receipt,'$.count') AS count,json_extract(g.receipt,'$.label') AS label,
                    json_extract(g.receipt,'$.required') AS required
                FROM generation g LEFT JOIN current c ON c.generation=g.id
                LEFT JOIN settings s ON s.key='copy:'||g.id WHERE """+where+
                " ORDER BY active DESC,g.checked DESC,g.id LIMIT ? OFFSET ?",[*params,limit,offset]).fetchall()
            con.commit()
        return dict(items=[dict(row) for row in data],offset=offset,total=total,limit=limit)

    def versions(self,library):
        # The status snapshot needs active versions plus a short list of recent
        # copies. The full, independently pageable history is available above.
        return self.version_page(library,limit=max(len(COMPONENTS),25))["items"]

    def jobs(self,library,offset=0,limit=25):
        if not 0<=offset<=10000000 or not 1<=limit<=100:
            raise Fault("invalid_request")
        with self.connection() as con:
            con.execute("BEGIN")
            total=con.execute("SELECT count(*) FROM job WHERE library=?",(library,)).fetchone()[0]
            pending=dict(con.execute("""SELECT library,count(*) FROM job
                        WHERE status IN ('queued','running','cancelling') GROUP BY library"""))
            active=sum(pending.values())
            pending.pop(library,None)
            old=con.execute("SELECT count(*) FROM legacy WHERE library=?",(library,)).fetchone()[0]
            rows=con.execute("""SELECT id,kind,library,status,stage,progress,receipt,error,created,updated,parent_id,
                               json_extract(source,'$.batch') AS batch
                        FROM job WHERE library=? ORDER BY (status IN ('queued','running','cancelling')) DESC,
                        created DESC,rowid DESC LIMIT ? OFFSET ?""",
                    (library,limit,offset)).fetchall()
            con.commit()
        items=[]
        for row in rows:
            data=dict(row)
            for field in ("progress","receipt","error"):
                if data[field]:
                    data[field]=json.loads(data[field])
            items.append(data)
        return dict(total=total,active=active,elsewhere=pending,legacy=old,items=items)

    @contextmanager
    def digest_batch(self):
        """Amortize rebuildable hints only. Never hold a write lock over file I/O."""
        if getattr(self._digests,"batch",None) is not None:
            yield
            return
        with self.connection() as reader:
            batch=SimpleNamespace(reader=reader,pending={},epoch=self._cache_epoch)
            self._digests.batch=batch
            try:
                yield
                self._flush_digests(batch)
            finally:
                del self._digests.batch

    def _flush_digests(self,batch):
        if not batch.pending:
            return
        with self.connection(write=True) as con:
            # clear_cache() advances the epoch while holding the same SQLite
            # writer lock. Do not resurrect buffered entries across a clear.
            if batch.epoch==self._cache_epoch:
                con.executemany("INSERT OR REPLACE INTO verified VALUES(?,?,?,?)",batch.pending.values())
            batch.epoch=self._cache_epoch
            batch.pending.clear()

    def hash(self,path,cancel=lambda:None,*,force=False,report=None,md5=None):
        path=safe(path,file=True)
        before=identity(path)
        batch=getattr(self._digests,"batch",None)
        if batch:
            if batch.epoch!=self._cache_epoch:
                batch.pending.clear()
                batch.epoch=self._cache_epoch
            if md5:
                # Keep publisher digests paired with SHA-256 in a single transaction.
                self._flush_digests(batch)
                batch=None
            elif not force:
                row=batch.pending.get(str(path))
                if row and row[1]==before:
                    return row[2]
        if not force:
            with (nullcontext(batch.reader) if batch else self.connection()) as con:
                cached=con.execute("SELECT sha FROM verified WHERE path=? AND identity=?",(str(path),before)).fetchone()
                if cached and md5:
                    original=con.execute("SELECT md5 FROM source_digest WHERE path=? AND identity=?",
                                         (str(path),before)).fetchone()
                    if original and original[0]!=md5:
                        raise Fault("hash_mismatch",path.name)
                    if not original:
                        cached=None
            if cached:
                return cached[0]
        sha=hashlib.sha256()
        publisher=hashlib.md5() if md5 else None
        total=path.stat().st_size
        with path.open("rb") as src:
            while data:=src.read(4*1024**2):
                cancel()
                sha.update(data)
                if publisher:
                    publisher.update(data)
                if report and (not batch or total>4*1024**2):
                    report("核对文件摘要",label=path.name,done=src.tell(),total=total,unit="bytes")
        if identity(path)!=before:
            raise Fault("source_changed",path.name)
        value=sha.hexdigest()
        if publisher and publisher.hexdigest()!=md5:
            raise Fault("hash_mismatch",path.name)
        row=(str(path),before,value,tick())
        if batch:
            batch.pending[str(path)]=row
            if len(batch.pending)>=128:
                self._flush_digests(batch)
        else:
            with self.connection(write=True) as con:
                if publisher:
                    con.execute("INSERT OR REPLACE INTO source_digest VALUES(?,?,?)",(str(path),before,md5))
                con.execute("INSERT OR REPLACE INTO verified VALUES(?,?,?,?)",row)
        return value

    def count_cache(self):
        with self.connection() as con:
            return con.execute("SELECT count(*) FROM verified").fetchone()[0]

    def clear_cache(self):
        with self.connection(write=True) as con:
            self._cache_epoch+=1
            con.execute("DELETE FROM source_digest")
            count=con.execute("DELETE FROM verified").rowcount
        return count

    def plan(self,job,parent,inspect):
        with self.connection() as con:
            row=con.execute("""WITH RECURSIVE lineage(id,depth) AS (
                SELECT ?,0 UNION ALL SELECT j.parent_id,l.depth+1 FROM job j JOIN lineage l ON j.id=l.id
                WHERE j.parent_id IS NOT NULL AND l.depth<256)
                SELECT data,sha FROM plan JOIN lineage ON plan.job=lineage.id ORDER BY depth LIMIT 1""",
                (parent or job,)).fetchone()
        if row:
            text,sha=row
            if hashlib.sha256(text.encode()).hexdigest()!=sha:
                raise Fault("damaged_state")
        else:
            text=pack(inspect())
            sha=hashlib.sha256(text.encode()).hexdigest()
        with self.connection(write=True) as con:
            con.execute("INSERT OR IGNORE INTO plan VALUES(?,?,?)",(job,sha,text))
            self._event(con,job,"plan",{"reused":bool(row),"version":sha[:12]})
        return json.loads(text)

    def download_pin(self,key,sha=None):
        with self.connection(write=bool(sha)) as con:
            row=con.execute("SELECT sha FROM download WHERE id=?",(key,)).fetchone()
            if sha:
                if row and row[0]!=sha:
                    raise Fault("source_changed","相同的来源版本返回了不同的内容。")
                con.execute("INSERT OR REPLACE INTO download VALUES(?,?,?)",(key,sha,tick()))
            return row[0] if row else None

    def checkpoint(self,key,library,metadata):
        text=pack(metadata)
        with self.connection(write=True) as con:
            old=con.execute("SELECT * FROM checkpoint WHERE id=?",(key,)).fetchone()
            if old and (old["library"]!=library or old["data"]!=text):
                raise Fault("source_changed")
            if not old:
                con.execute("INSERT INTO checkpoint VALUES(?,?,?,?)",(key,library,text,tick()))
            return [dict(r) for r in con.execute("SELECT * FROM block WHERE id=? ORDER BY start",(key,))]

    def pin(self,key,rows):
        with self.connection(write=True) as con:
            con.executemany("INSERT OR REPLACE INTO block VALUES(?,?,?,?)",[(key,*r) for r in rows])

    def discard_block(self,key,start):
        with self.connection(write=True) as con:
            con.execute("DELETE FROM block WHERE id=? AND start=?",(key,start))

    def close_checkpoint(self,key):
        with self.connection(write=True) as con:
            con.execute("DELETE FROM checkpoint WHERE id=?",(key,))
