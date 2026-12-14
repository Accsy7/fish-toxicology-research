"""Offline, copy-on-restore management database recovery. Never open raw data."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from diagnostics import Fault, classify
from library_v2 import lease
from store_v2 import DDL, SCHEMA, atomic, pack, read_object, safe, tick, uid

NAME=re.compile(r"management-[0-9]{12,16}-[0-9a-f]{8}\.sqlite")


def manifest(manager,name):
    if not NAME.fullmatch(name):
        raise Fault("unsafe_path")
    db=safe(manager/"backups"/name,file=True)
    meta=read_object(db.with_suffix(".json"),4096)
    if (meta.get("file")!=name or meta.get("schema")!=SCHEMA or not meta.get("sha256")
            or meta.get("bytes")!=db.stat().st_size or not 0<db.stat().st_size<=16*1024**3):
        raise Fault("damaged_state","备份文件与对应说明不一致。")
    return db,meta


def validate(db):
    with (closing(sqlite3.connect(safe(db,file=True).as_uri()+"?mode=ro&immutable=1",uri=True)) as src,
          closing(sqlite3.connect(":memory:")) as expected):
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("PRAGMA query_only=ON")
        expected.executescript(DDL)
        schema="SELECT type,name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        # A previously issued schema-2 backup may predate the queue sorting index.
        # Accept only the exact definitions we know, with or without that index.
        rows=expected.execute(schema).fetchall()
        without_history=[r for r in rows if r[:2]!=("index","history")]
        if (src.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA or
                src.execute(schema).fetchall() not in (rows,without_history) or
                src.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or
                src.execute("PRAGMA foreign_key_check").fetchone()):
            raise Fault("damaged_state","备份内容未通过结构与完整性检查。")


def restore(home,name):
    manager=safe(home/"manager")
    with lease(home/".service.lock"):
        db,meta=manifest(manager,name)
        folder=safe(manager/("tasks-"+uid()+".sqlite"))
        digest=hashlib.sha256()
        created=False
        try:
            with db.open("rb") as src,folder.open("xb") as dest:
                created=True
                while block:=src.read(4*1024**2):
                    dest.write(block)
                    digest.update(block)
                dest.flush()
                os.fsync(dest.fileno())
            if digest.hexdigest()!=meta["sha256"]:
                raise Fault("hash_mismatch","管理备份的 SHA-256 不一致。")
            validate(folder)
        except BaseException:
            # Keep the current database, WAL and all backups intact.
            if created and folder.is_file():
                safe(folder).unlink()
            raise
        # Publication requires only a single rename. A crash beforehand leaves
        # the original database (including its -wal) selected and untouched.
        pointer=safe(manager/"active-store.json")
        if pointer.exists():
            atomic(manager/("prior-"+uid()+".json"),pointer.read_bytes())
        atomic(pointer,pack(dict(database=folder.name,source=name,restored=tick())).encode())
        return folder


if __name__=="__main__":
    try:
        if len(sys.argv)!=3 or sys.argv[1]!="--restore":
            raise Fault("invalid_request")
        restore(safe(os.environ["FISH_V2_STATE"]),sys.argv[2])
    except Exception as exc:
        err=classify(exc)
        print(str(err)+"。"+err.public()["action"])
        raise SystemExit(2)
