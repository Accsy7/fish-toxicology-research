"""Offline, copy-on-restore management database recovery. Never open raw data."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from diagnostics import Fault, classify
from library_v2 import lease
from store_v2 import MAX_MANAGEMENT_BACKUP, SCHEMA, atomic, pack, read_object, safe, tick, uid, validate_state

NAME=re.compile(r"management-[0-9]{12,16}-[0-9a-f]{8}\.sqlite")


def manifest(manager,name):
    if not NAME.fullmatch(name):
        raise Fault("unsafe_path")
    db=safe(manager/"backups"/name,file=True)
    try:
        meta=read_object(db.with_suffix(".json"),4096)
    except Fault as exc:
        if exc.code not in ("missing","source_invalid"):
            raise
        raise Fault("backup_pair") from exc
    except (ValueError,RecursionError) as exc:
        raise Fault("backup_pair") from exc
    size=db.stat().st_size
    if size>MAX_MANAGEMENT_BACKUP:
        raise Fault("backup_limit")
    if (meta.get("file")!=name or meta.get("schema")!=SCHEMA or
            not isinstance(meta.get("sha256"),str) or not re.fullmatch("[a-f0-9]{64}",meta["sha256"]) or
            type(meta.get("bytes")) is not int or meta["bytes"]!=size or size<=0):
        raise Fault("backup_pair")
    return db,meta


def validate(db):
    with closing(sqlite3.connect(safe(db,file=True).as_uri()+"?mode=ro&immutable=1",uri=True)) as src:
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("PRAGMA query_only=ON")
        validate_state(src,full=True)


def restore(home,name):
    manager=safe(home/"manager")
    with lease(home/".service.lock"):
        db,meta=manifest(manager,name)
        folder=safe(manager/("tasks-"+uid()+".sqlite"))
        pointer=safe(manager/"active-store.json")
        digest=hashlib.sha256()
        # A partial copy is never mistaken for a previously restored database.
        # Prepare both files before changing anything in the active profile.
        with tempfile.TemporaryDirectory(prefix="preparing-restore-",dir=manager) as scratch:
            pending=safe(Path(scratch)/folder.name)
            selection=safe(Path(scratch)/pointer.name)
            with db.open("rb") as src,pending.open("xb") as dest:
                while block:=src.read(4*1024**2):
                    dest.write(block)
                    digest.update(block)
                dest.flush()
                os.fsync(dest.fileno())
            if digest.hexdigest()!=meta["sha256"]:
                raise Fault("hash_mismatch","管理备份的 SHA-256 不一致。")
            validate(pending)
            atomic(selection,pack(dict(database=folder.name,source=name,restored=tick())).encode())
            if pointer.exists():
                atomic(manager/("prior-"+uid()+".json"),pointer.read_bytes())
            os.rename(pending,folder)
            try:
                os.replace(selection,pointer)
            except OSError:
                # The selector was not published. Return only our new copy to
                # the staging area and leave the old database and WAL intact.
                os.rename(folder,pending)
                raise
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
