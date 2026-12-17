"""Hosted synthetic persistence and crash tests."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'app')]

from diagnostics import Fault, classify
from store_v2 import Store, uid, atomic, pack


class DurableState(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP'))
        self.addCleanup(folder.cleanup)
        self.top=Path(folder.name)
        self.root=self.top/"接续库"
        self.root.mkdir()
        self.home=self.top/"config"
        self.store=Store(self.home)
        self.lib=self.store.connect(self.root,"attached")

    def add(self):
        key=self.store.enqueue(self.lib,'audit',{},uid())
        self.assertEqual(self.store.claim()['id'],key)
        return key

    def test_local_path_checks_the_volume_and_every_name_before_io(self):
        from store_v2 import local_path, safe
        chosen=self.root/"目录 with spaces"/"α.txt"
        self.assertEqual(safe(str(chosen)),chosen)
        self.assertEqual(safe(chosen),chosen)
        bad=[None,42,b"not text","relative/name",self.root.anchor,str(self.root/".."/"other"),"bad\x00name"]
        if os.name=="nt":
            self.assertEqual(local_path("e:/个人资料/常用 名称.txt"),Path("E:/个人资料/常用 名称.txt"))
            bad.extend([r"\\server\share\dir",r"\\?\C:\example",r"c:relative\name"])
            bad.extend(str(self.root/name/"test") for name in
                       ["NUL","aux.txt","COM¹.log","Lpt2","conin$","folder.","name ","short~1","file:stream","odd?"])
        for value in bad:
            with self.subTest(value=value),self.assertRaises(Fault) as failed:
                local_path(value)
            self.assertEqual(failed.exception.code,"unsafe_path")

    def test_management_backup_only_publishes_complete_pairs_and_preserves_other_writers(self):
        import errno
        from unittest.mock import patch
        from store_v2 import publish
        from recovery_v2 import manifest, validate
        first=self.store.backup()
        folder=first.parent
        existing={p.name:p.read_bytes() for p in folder.iterdir()}

        def stop(part,target):
            if target.suffix==".sqlite":
                self.assertFalse(target.exists())
                self.assertEqual(json.loads(target.with_suffix(".json").read_bytes())["file"],target.name)
                raise OSError(errno.ENOSPC,"synthetic out of space")
            publish(part,target)

        with patch("store_v2.atomic",side_effect=OSError(errno.ENOSPC,"metadata full")), self.assertRaises(OSError):
            self.store.backup()
        with patch("store_v2.publish",side_effect=stop), self.assertRaises(OSError) as full:
            self.store.backup()
        self.assertEqual(classify(full.exception).code,"space")
        self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()},existing)

        def collision(part,target):
            if target.suffix==".sqlite":
                target.write_bytes(b"separate concurrent writer")
            publish(part,target)

        with patch("store_v2.publish",side_effect=collision), self.assertRaises(FileExistsError):
            self.store.backup()
        other,=[p for p in folder.iterdir() if p.name not in existing]
        self.assertEqual(other.read_bytes(),b"separate concurrent writer")
        self.assertFalse(other.with_suffix(".json").exists())
        with self.assertRaises(Fault) as unpaired:
            manifest(self.home,other.name)
        self.assertEqual(unpaired.exception.code,"backup_pair")
        for name,content in existing.items():
            self.assertEqual((folder/name).read_bytes(),content)
        final=self.store.backup()
        db,meta=manifest(self.home,final.name)
        validate(db)
        self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(),meta["sha256"])

    def test_management_backup_keeps_one_snapshot_during_live_commits(self):
        from contextlib import closing
        from unittest.mock import patch
        import shutil
        second=self.top/"第二个合成库"
        second.mkdir()
        key=self.store.connect(second,"attached",select=False)
        disk=shutil.disk_usage

        def update(folder):
            self.store.select(key)
            return disk(folder)

        with patch("store_v2.shutil.disk_usage",side_effect=update):
            path=self.store.backup()
        self.assertEqual(self.store.selected(),key)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            self.assertEqual(db.execute("SELECT value FROM settings WHERE key='selected'").fetchone()[0],self.lib)
        with patch("store_v2.MAX_MANAGEMENT_BACKUP",1),self.assertRaises(Fault) as limit:
            self.store.backup()
        self.assertEqual(limit.exception.code,"backup_limit")
        self.assertEqual({p.name for p in path.parent.iterdir()},{path.name,path.with_suffix(".json").name})

    def test_management_restore_rejects_missing_mixed_or_invalid_descriptor(self):
        from recovery_v2 import manifest
        backup=self.store.backup()
        other=self.store.backup()
        descriptor=backup.with_suffix(".json")
        original=descriptor.read_bytes()
        for bad in (b"",b"{",b"[]",b"x"*4097,other.with_suffix(".json").read_bytes(),
                    pack(dict(json.loads(original),sha256="not-a-digest")).encode()):
            descriptor.write_bytes(bad)
            with self.assertRaises(Fault) as refused:
                manifest(self.home,backup.name)
            self.assertEqual(refused.exception.code,"backup_pair")
        descriptor.write_bytes(original)
        self.assertEqual(manifest(self.home,backup.name)[0],backup)
        self.assertEqual(self.store.selected(),self.lib)

    def test_disappearing_history_and_zero_length_file_are_not_reinitialized(self):
        db=self.store.db
        elsewhere=db.with_suffix(".offline")
        db.rename(elsewhere)
        for action in (self.store.selected,lambda:Store(self.home)):
            with self.assertRaises(Fault) as missing:
                action()
            self.assertEqual(missing.exception.code,"damaged_state")
            self.assertFalse(db.exists())
        db.write_bytes(elsewhere.read_bytes())
        with self.assertRaises(Fault):
            self.store.selected()
        db.write_bytes(b"")
        with self.assertRaises(Fault):
            Store(self.home)
        self.assertEqual(db.stat().st_size,0)
        self.assertGreater(elsewhere.stat().st_size,0)

    def test_lost_restore_selector_never_falls_back_to_the_old_database(self):
        from recovery_v2 import restore
        manager=self.top/"manager"
        pointer=manager/"active-store.json"
        marker=manager/"initialized.json"
        original=Store(manager)
        key=original.connect(self.root,"attached")
        backup=original.backup()
        with original.connection(write=True) as db:
            db.execute("INSERT INTO settings VALUES('connections','3')")
        old=original.db.read_bytes()
        recovered=restore(self.top,backup.name)
        # Legacy recovery copies also prevent a fallback before the first
        # successful rc.8 startup, when no restored marker exists yet.
        selection=pointer.read_bytes()
        pointer.unlink()
        with self.assertRaises(Fault) as lost:
            Store(manager)
        self.assertEqual(lost.exception.code,"damaged_state")
        atomic(pointer,selection)
        active=Store(manager)
        self.assertEqual(active.db,recovered)
        with self.assertRaises(Fault) as changed:
            with active.connection(write=True) as db:
                db.execute("INSERT INTO settings VALUES('connections','4')")
                pointer.unlink()
        self.assertEqual(changed.exception.code,"damaged_state")
        with self.assertRaises(Fault):
            active.selected()
        atomic(pointer,selection)
        with Store(manager).connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM settings WHERE key='connections'").fetchone())
        self.assertTrue(json.loads(marker.read_bytes())["restored"])
        pointer.unlink()
        recovered.rename(recovered.with_suffix(".offline"))
        with self.assertRaises(Fault):
            Store(manager)
        self.assertEqual(original.db.read_bytes(),old)
        next_copy=restore(self.top,backup.name)
        self.assertEqual(Store(manager).db,next_copy)
        self.assertEqual(Store(manager).selected(),key)
        self.assertEqual(original.db.read_bytes(),old)

    def test_failed_selector_publication_preserves_original_and_allows_retry(self):
        from recovery_v2 import restore
        from unittest.mock import patch
        manager=self.top/"manager"
        pointer=manager/"active-store.json"
        current=Store(manager)
        key=current.connect(self.root,"attached")
        backup=current.backup()
        previous=current.db.read_bytes()
        replace=os.replace
        def publish(src,dest):
            if Path(dest)==pointer:
                raise PermissionError("destination locked")
            return replace(src,dest)
        with patch.object(os,"replace",publish),self.assertRaises(PermissionError):
            restore(self.top,backup.name)
        self.assertFalse(pointer.exists())
        self.assertFalse(list(manager.glob("tasks-*.sqlite")))
        self.assertEqual(current.db.read_bytes(),previous)
        self.assertEqual(Store(manager).selected(),key)
        recovered=restore(self.top,backup.name)
        self.assertEqual(Store(manager).db,recovered)
        self.assertEqual(Store(manager).selected(),key)

    def test_refuse_incomplete_schema_without_rebuilding_tables(self):
        from recovery_v2 import validate
        with self.store.connection(write=True) as db:
            db.execute("DROP TABLE activation")
        with self.assertRaises(Fault):
            Store(self.home)
        with self.assertRaises(Fault):
            validate(self.store.db)
        with self.assertRaises(Fault):
            self.store.backup()
        self.assertFalse(list((self.home/"backups").iterdir()))
        with self.store.connection() as db:
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='activation'").fetchone())

    def test_early_schema_2_migration_preserves_history(self):
        task=self.add()
        self.store.finish(task,"complete")
        with self.store.connection(write=True) as db:
            db.execute("DROP INDEX history")
            for table in ("source_digest","plan","download"):
                db.execute("DROP TABLE "+table)
        old=Store(self.home)
        self.assertEqual(old.get("job",task)["status"],"complete")
        self.assertEqual(old.selected(),self.lib)
        self.assertTrue(old.backup().is_file())

    def test_refuse_cross_library_binding_even_when_all_foreign_keys_exist(self):
        from recovery_v2 import validate
        self.store.finish(self.add(),"complete",changes=[
            dict(component="names",revision="1"*64,receipt=dict(files={}))])
        other=self.top/"other"
        other.mkdir()
        new=self.store.connect(other,"attached")
        with self.store.connection(write=True) as db:
            db.execute("UPDATE current SET library=?",(new,))
            self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
        for action in (lambda:Store(self.home),lambda:validate(self.store.db),
                       lambda:self.store.current(new,"names"),self.store.backup):
            with self.assertRaises(Fault) as corrupted:
                action()
            self.assertEqual(corrupted.exception.code,"damaged_state")

    def test_invalid_retry_ancestry_and_damaged_receipts(self):
        key=self.add()
        self.store.finish(key,"failed",error=Fault("network_timeout"))
        followup=self.store.retry(key,uid())
        with self.store.connection(write=True) as db:
            db.execute("UPDATE job SET parent_id=? WHERE id=?",(followup,key))
        with self.assertRaises(Fault):
            Store(self.home)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE job SET parent_id=NULL,progress='{' WHERE id=?",(key,))
        with self.assertRaises(Fault):
            Store(self.home)
        self.assertEqual(self.store.get("job",followup)["status"],"queued")

    def test_maximum_compact_selection_fits_without_relaxing_unrelated_input_limits(self):
        from exports_v2 import selected_files
        from types import SimpleNamespace
        import base64
        selection=bytearray(37500)
        selection[0]=1
        selection[-1]=128
        data=dict(file_bits=base64.b64encode(selection).decode(),selection_key="a"*64)
        args=dict(scope="files",format="zip",query=data)
        key=self.store.enqueue(self.lib,"export_library",args,uid())
        self.assertEqual(json.loads(self.store.get("job",key)["source"]),args)
        snap=SimpleNamespace(file_selection_key=lambda:"a"*64,
                             files=lambda:(("names",f"p-{i:06}","b"*64) for i in reversed(range(300000))))
        self.assertEqual([x[1] for x in selected_files(snap,args)],["p-000000","p-299999"])
        with self.assertRaises(Fault):
            self.store.enqueue(self.lib,"audit",args,uid())
        with self.assertRaises(Fault):
            self.store.enqueue(self.lib,"export_library",dict(args,other="z"*17000),uid())

    def test_mixed_history_has_no_32_task_ceiling(self):
        for i in range(105):
            key=self.add()
            self.store.finish(key,("failed","cancelled","interrupted","complete","blocked")[i%5])
        self.assertEqual(self.store.jobs(self.lib)["total"],105)
        self.assertEqual(len(self.store.jobs(self.lib,100)["items"]),5)
        self.assertIsNotNone(self.add())

    def test_retry_is_idempotent_and_version_conflicts_rollback(self):
        first=self.add()
        self.store.finish(first,'failed',error=Fault("network_timeout"))
        request=uid()
        second=self.store.retry(first,request)
        self.assertEqual(self.store.retry(first,request),second)
        with self.assertRaises(Fault):
            self.store.enqueue(self.lib,'example',{},request)
        self.store.claim()
        self.store.finish(second,'complete',changes=[dict(component="names",revision="0"*64,receipt={"count":12})])
        prior=self.store.current(self.lib,"names")
        third=self.add()
        with self.assertRaises(Fault):
            self.store.finish(third,'complete',changes=[
                dict(component="names",revision="1"*64,receipt={}),
                dict(component="base",revision="2"*64,receipt={},expected="unknown")])
        self.assertEqual(self.store.current(self.lib,"names"),prior)
        self.assertIsNone(self.store.current(self.lib,"base"))
        self.assertEqual(len(self.store.versions(self.lib)),1)
        self.store.cancel(third)
        self.store.finish(third,'complete',changes=[dict(component="base",revision="1"*64,receipt={})])
        self.assertEqual(self.store.get('job',third)['status'],'cancelled')
        self.assertIsNone(self.store.current(self.lib,"base"))

    def test_version_delta_counts_content_scopes_and_does_not_return_file_names(self):
        for index,files in enumerate([{"a":"1","copy":"1","original":"2"},{"a":"1","renamed":"2","other":"3"}]):
            receipt={"label":"batch"+str(index),"files":{k:v*64 for k,v in files.items()}}
            self.store.finish(self.add(),"complete",changes=[dict(component="base",revision=str(index)*64,receipt=receipt)])
            if not index:
                old=self.store.current(self.lib,"base")
        active=self.store.current(self.lib,"base")
        delta=self.store.version_delta(self.lib,old["id"])
        self.assertEqual(delta,dict(component="base",expected=active["id"],revision=active["revision"],
                                    current="batch1",shared=2,incoming=1,outgoing=1))
        self.assertEqual(self.store.version_delta(self.lib,active["id"])["shared"],3)
        with self.assertRaises(Fault):
            self.store.version_delta("unknown",old["id"])

    def test_interrupted_progress_includes_newest_flushed_blocks(self):
        task=self.add()
        for n in [1024,2048,4096]:
            self.store.update(task,"下载中",done=n,total=65536,rate=111,eta=554,mode="ranges",private="never")
        self.store.finish(task,"interrupted",error=Fault("interrupted"))
        progress=self.store.jobs(self.lib)["items"][0]["progress"]
        self.assertEqual(progress,dict(done=4096,total=65536,rate=111,eta=554,mode="ranges"))

    def test_process_death_before_commit_and_reopen(self):
        task=self.add()
        self.store.update(task,"校验断点",done=120,total=230)
        script="""import sqlite3,sys,os
c=sqlite3.connect(sys.argv[1])
c.execute("BEGIN IMMEDIATE")
c.execute("UPDATE job SET status='complete' WHERE id=?",(sys.argv[2],))
os._exit(17)
"""
        child=subprocess.run([sys.executable,"-I","-B","-c",script,str(self.store.db),task])
        self.assertEqual(child.returncode,17)
        recovered=Store(self.home)
        self.assertEqual(recovered.get("job",task)["status"],"interrupted")
        row=recovered.get("job",task)
        self.assertEqual(json.loads(row["error"])["stage"],"校验断点")
        self.assertEqual(json.loads(row["progress"])["done"],120)
        self.assertIsNone(recovered.claim())
        snapshot=recovered.backup()
        db=sqlite3.connect(snapshot)
        try:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("SELECT count(*) FROM job").fetchone()[0],1)
        finally:
            db.close()

    def test_batch_hints_never_cover_missing_or_changed_files(self):
        reports=[]
        sample=self.root/"note.txt"
        with self.store.digest_batch():
            for i in range(127):
                file=self.root/f"{i}.txt"
                file.write_text("sample","utf8")
                self.store.hash(file,report=lambda *a,**k:reports.append(a))
            self.assertEqual(self.store.count_cache(),0)
            self.assertFalse(reports)
            sample.write_bytes(b"A")
            self.store.hash(sample)
            self.assertEqual(self.store.count_cache(),128)
            with self.store.digest_batch():
                sample.write_bytes(b"changed")
                actual=hashlib.sha256(b"changed").hexdigest()
                self.assertEqual(self.store.hash(sample),actual)
                self.assertEqual(self.store.hash(sample),actual)
            self.assertEqual(self.store.clear_cache(),128)
        self.assertEqual(self.store.count_cache(),0)
        with self.assertRaises(TimeoutError):
            with self.store.digest_batch():
                self.store.hash(sample)
                raise TimeoutError()
        self.assertEqual(self.store.count_cache(),0)
        with self.store.digest_batch():
            self.store.hash(sample)
            with self.assertRaises(Fault):
                self.store.hash(sample,md5="0"*32)
            actual=hashlib.md5(sample.read_bytes()).hexdigest()
            self.store.hash(sample,md5=actual)
            sample.unlink()
            with self.assertRaises((Fault,OSError)):
                self.store.hash(sample)

    def test_legacy_import_scoped_readonly_and_hash_cache(self):
        history=self.top/"runtime/data-preparation/state.json"
        raw=pack({"jobs":{uid():{"spec":{"directories":{"target":str(p)}},"status":"failed"}
                          for p in [self.root,self.top]}}).encode()
        atomic(history,raw)
        self.assertEqual(self.store.import_legacy(self.lib,self.top),1)
        self.assertEqual(self.store.import_legacy(self.lib,self.top),0)
        self.assertEqual(history.read_bytes(),raw)
        src=self.root/'source'
        src.write_bytes(b'first')
        self.assertEqual(self.store.hash(src),hashlib.sha256(b'first').hexdigest())
        src.write_bytes(b'other')
        self.assertEqual(self.store.hash(src),hashlib.sha256(b'other').hexdigest())
        self.assertEqual(self.store.clear_cache(),1)
        self.assertTrue(src.is_file())
        self.assertEqual(classify(TimeoutError()).code,"network_timeout")
