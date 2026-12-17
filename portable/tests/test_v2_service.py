"""Small generated records only. Never read an end user's library or profile."""
import gzip
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"desktop"),str(ROOT/"app")]

import library_v2 as lib
from diagnostics import Fault
from store_v2 import uid
from assets_v2 import member


class Desktop(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.home=self.root/"个人管理"
        self.service=lib.LibraryService(self.home)
        self.addCleanup(lambda:self.service.close())
        self.parent=self.root/"资料盘"
        self.parent.mkdir()
        self.key=self.service.connect("new",str(self.parent))["library"]

    def wait(self,job,status="complete"):
        until=time.monotonic()+40
        while time.monotonic()<until:
            row=self.service.store.get("job",job)
            if row["status"] not in ("running","queued","cancelling"):
                self.assertEqual(row["status"],status,row.get("error"))
                return row
            time.sleep(.05)
        self.fail(str(self.service.failure or row))

    def test_open_backup_requires_a_confirmed_directory(self):
        from types import SimpleNamespace
        from portable_boot import api
        from exports_v2 import backup_id
        target=self.root/"换机备份"
        target.mkdir()
        server=SimpleNamespace(app=self.service)
        data=dict(kind="completed-backup",job="synthetic",library=self.key)
        record=dict(status="complete",kind="export_library",library=self.key,
                    receipt=json.dumps(dict(backup_folder=str(target))))
        with patch.object(self.service.store,"get",return_value=record),patch("portable_boot.os.startfile",create=True) as reveal:
            for value in (None,"wrong"):
                record["source"]=json.dumps(dict(query=dict(backup_id=value)))
                with self.assertRaises(Fault) as caught:
                    api(server,"open",data)
                self.assertEqual(caught.exception.code,"version_conflict")
            reveal.assert_not_called()
            if os.name=="nt":
                record["source"]=json.dumps(dict(query=dict(backup_id=backup_id(target))))
                api(server,"open",data)
                reveal.assert_called_once_with(str(target),"explore")

    def test_base_probe_distinguishes_empty_and_incompatible_tables(self):
        import sqlite3
        from assets_v2 import check_species_table
        from contextlib import closing
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE taxa(taxon_id,ncbi_taxid,scientific_name,common_name)")
            db.execute("INSERT INTO taxa VALUES(1,1,'  ','unknown')")
            with self.assertRaises(Fault) as empty:
                check_species_table(db)
            self.assertEqual(empty.exception.code,"no_probe")
            db.execute("INSERT INTO taxa VALUES(2,2,'Fixture organism',NULL)")
            check_species_table(db)
            db.execute("ALTER TABLE taxa RENAME COLUMN common_name TO incompatible")
            with self.assertRaises(Fault) as bad:
                check_species_table(db)
            self.assertEqual(bad.exception.code,"bad_index")

    def test_empty_and_name_only_probes_do_not_need_a_private_research_baseline(self):
        from queries_v2 import Queries
        empty=Queries(self.service).acceptance(self.key)
        self.assertFalse(empty["passed"])
        self.assertEqual(empty["checks"],[])
        name=self.root/"partial.gz"
        name.write_bytes(gzip.compress(b"87\t=IndependentOnly\n"))
        self.wait(self.service.enqueue(self.key,"names_local",dict(path=str(name)),uid()))
        def verify():
            job=self.wait(self.service.enqueue(self.key,"verify_library",{},uid()))
            return json.loads(job["receipt"])["verification"]
        r=verify()
        self.assertTrue(r["file_integrity"] and r["readback_ok"] and r["coverage_complete"])
        self.assertEqual([c["kind"] for c in r["checks"]],["names"])
        self.assertIn("base",r["inactive"])
        self.assertNotIn("IndependentOnly",json.dumps(r))
        self.assertFalse(r["verified_recovery"])
        self.assertFalse(r["has_baseline"])
        with patch.object(Queries,"export",return_value=b"cid,synonym\n42,fake\n"):
            failed=verify()
        self.assertTrue(failed["file_integrity"])
        self.assertFalse(failed["readback_ok"])
        self.assertEqual(failed["checks"][0]["code"],"export")

    def test_shared_files_are_counted_once_but_conflicting_owners_block_migration(self):
        from types import SimpleNamespace
        from catalogue_v2 import Snapshot
        import migration_v2 as migrate
        note=self.root/"sample.txt"
        note.write_bytes(b"two references to one file")
        self.wait(self.service.enqueue(self.key,"personal_import",{"paths":[str(note)]},uid()))
        snap=Snapshot(self.service,self.key)
        rows=list(snap.files())
        _,rel,digest=rows[0]
        alias=SimpleNamespace(data={"files":{rel:digest}},seen={})
        snap.pins["archive"]=alias
        self.assertEqual(list(snap.files()),rows)
        self.assertEqual(list(snap.files({"archive"})),[("archive",rel,digest)])
        target=self.root/"other-volume"
        target.mkdir()
        alias.data["files"][rel]="0"*64
        with self.assertRaises(Fault) as exc:
            migrate.inventory(snap,str(target))
        self.assertEqual(exc.exception.code,"hash_mismatch")
        self.assertFalse((target/lib.LEAF).exists())

    def test_unplugged_backup_before_queue_and_before_first_write(self):
        import exports_v2 as exports
        from catalogue_v2 import Snapshot
        note=self.root/"synthetic.txt"
        note.write_bytes(b"do not send this to the replacement disk")
        self.wait(self.service.enqueue(self.key,"personal_import",{"paths":[str(note)]},uid()))
        snap=Snapshot(self.service,self.key)
        target=self.root/"backup"
        target.mkdir()
        args=dict(format="documents",scope="all",tables=[],token=snap.token,query=dict(backup_folder=str(target)))
        preview=exports.metadata(snap,args)
        self.assertEqual(preview["files"],1)
        self.assertEqual(preview["input_bytes"],note.stat().st_size)
        args["query"]["backup_id"]=preview["backup_id"]
        prior=self.root/"detached"
        target.rename(prior)
        target.mkdir()
        with self.assertRaises(Fault) as caught:
            self.service.enqueue(self.key,"export_library",args,uid())
        self.assertEqual(caught.exception.code,"version_conflict")
        self.assertFalse(list(target.iterdir()))
        target.rename(self.root/"replacement")
        prior.rename(target)
        def swap(root,*a,**kw):
            target.rename(prior)
            target.mkdir()
        with patch.object(exports,"check_room",side_effect=swap):
            job=self.wait(self.service.enqueue(self.key,"export_library",args,uid()),"failed")
        self.assertEqual(json.loads(job["error"])["code"],"version_conflict")
        self.assertFalse(list(target.iterdir()))
        self.assertFalse(list(prior.iterdir()))
        # Retrying must not silently re-pin the replacement.
        retry=self.wait(self.service.retry(self.key,job["id"],uid()),"failed")
        self.assertEqual(json.loads(retry["error"])["code"],"version_conflict")
        target.rename(self.root/"replacement2")
        prior.rename(target)
        restored=self.wait(self.service.retry(self.key,job["id"],uid()))
        self.assertTrue((target/json.loads(restored["receipt"])["file"]).is_file())

    def test_backup_never_published_after_target_change_or_full_disk(self):
        import errno
        import exports_v2 as exports
        from catalogue_v2 import Snapshot
        note=self.root/"note.md"
        note.write_bytes(b"synthetic notes")
        self.wait(self.service.enqueue(self.key,"personal_import",dict(paths=[str(note)]),uid()))
        snap=Snapshot(self.service,self.key)
        target=self.root/"other"
        target.mkdir()
        existing=target/"archive.zip"
        existing.write_bytes(b"existing")
        args=dict(format="zip",scope="all",tables=[],token=snap.token,
                  query=dict(backup_folder=str(target),filename="archive"))
        identify=exports.backup_id
        read=exports.digests
        replaced=False
        def replace_after_read(*a,**kw):
            nonlocal replaced
            answer=read(*a,**kw)
            replaced=True
            return answer
        with patch.object(exports,"digests",side_effect=replace_after_read), \
             patch.object(exports,"backup_id",side_effect=lambda p: "changed" if replaced else identify(p)):
            failed=self.wait(self.service.enqueue(self.key,"export_library",args,uid()),"failed")
        self.assertTrue(replaced)
        self.assertEqual(json.loads(failed["error"])["code"],"version_conflict")
        with patch.object(exports,"save_archive",side_effect=OSError(errno.ENOSPC,"disk full")):
            blocked=self.wait(self.service.enqueue(self.key,"export_library",args,uid()),"blocked")
        self.assertEqual(json.loads(blocked["error"])["code"],"space")
        self.assertEqual(list(target.iterdir()),[existing])
        self.assertEqual(existing.read_bytes(),b"existing")
        self.assertEqual(Snapshot(self.service,self.key).ids,snap.ids)
        self.assertTrue(self.service.worker.is_alive())

    def test_restoration_rechecks_early_members_after_last_binding(self):
        import restore_v2 as restore
        from catalogue_v2 import Snapshot
        note=self.root/"note.md"
        note.write_bytes(b"original content")
        self.wait(self.service.enqueue(self.key,"personal_import",dict(paths=[str(note)]),uid()))
        snap=Snapshot(self.service,self.key)
        saved=self.wait(self.service.enqueue(self.key,"export_library",
                       dict(format="zip",scope="all",tables=[],token=snap.token,query={}),uid()))
        info=json.loads(saved["receipt"])
        archive=snap.root/".fish-v2"/"exports"/info["file"]
        args=dict(token=snap.token,path=str(archive),sha256=info["sha256"])
        real=restore.rebase
        altered=[]
        def change(ctx,receipt,component,destinations,**kw):
            answer=real(ctx,receipt,component,destinations,**kw)
            path=next(iter(destinations.values()))
            with path.open("ab") as fp:
                fp.write(b"changed after readback")
            altered.append(path)
            return answer
        with patch.object(restore,"rebase",side_effect=change):
            failed=self.wait(self.service.enqueue(self.key,"restore_library",args,uid()),"failed")
        self.assertTrue(altered)
        self.assertEqual(json.loads(failed["error"])["code"],"source_changed")
        self.assertEqual(Snapshot(self.service,self.key).ids,snap.ids)
        self.assertEqual(note.read_bytes(),b"original content")
        check=json.loads(self.wait(self.service.enqueue(self.key,"verify_library",{},uid()))["receipt"])
        self.assertFalse(check["verification"]["has_baseline"])
        self.assertTrue(check["verification"]["file_integrity"])
        # An abandoned, damaged member used to make every later attempt fail.
        damaged=altered[0].read_bytes()
        with patch("restore_v2.check_room",side_effect=Fault("space")):
            self.wait(self.service.enqueue(self.key,"restore_library",args,uid()),"blocked")
        self.assertEqual(Snapshot(self.service,self.key).ids,snap.ids)
        restored=self.wait(self.service.enqueue(self.key,"restore_library",args,uid()))
        self.assertTrue(json.loads(restored["receipt"])["preserved_damaged_copy"])
        self.assertEqual(altered[0].read_bytes(),damaged)
        clean=Snapshot(self.service,self.key)
        again=self.wait(self.service.enqueue(self.key,"restore_library",dict(args,token=clean.token),uid()))
        self.assertEqual(json.loads(again["receipt"])["reused"],len(list(clean.files())))
        self.assertEqual(Snapshot(self.service,self.key).ids,clean.ids)
        self.assertEqual(altered[0].read_bytes(),damaged)

    def test_migration_loses_target_after_space_check_before_creation(self):
        import migration_v2 as migrate
        note=self.root/"example.txt"
        note.write_bytes(b"on the first volume only")
        self.wait(self.service.enqueue(self.key,"personal_import",{"paths":[str(note)]},uid()))
        target=self.root/"removable"
        target.mkdir()
        plan=migrate.plan(self.service,self.key,str(target))
        args={k:plan[k] for k in ("token","path","quote")}
        original=self.root/"disconnected"
        def swap(folder,*a,**kw):
            self.assertEqual(folder,target.resolve())
            target.rename(original)
            target.mkdir()
        with patch.object(migrate,"check_room",side_effect=swap):
            outcome=self.wait(self.service.enqueue(self.key,"migrate_library",args,uid()),"failed")
        self.assertEqual(json.loads(outcome["error"])["code"],"version_conflict")
        self.assertEqual(list(target.iterdir()),[])
        self.assertEqual(list(original.iterdir()),[])
        self.assertEqual(len(self.service.store.libraries()),1)

    def test_migration_rejects_changed_scope_bad_media_and_torn_copies(self):
        import migration_v2 as migrate
        from catalogue_v2 import Snapshot
        source=self.parent/lib.LEAF
        note=self.root/"private.txt"
        note.write_text("simulated private record",encoding="utf-8")
        self.wait(self.service.enqueue(self.key,"personal_import",{"paths":[str(note)]},uid()))
        snap=Snapshot(self.service,self.key)
        target=self.root/"迁移"
        target.mkdir()
        with self.assertRaises(Fault):
            migrate.plan(self.service,self.key,str(source))
        with self.assertRaises(Fault):
            migrate.plan(self.service,self.key,str(self.home))
        def prepare():
            p=migrate.plan(self.service,self.key,str(target))
            self.assertEqual(p["files"],len(list(snap.files())))
            self.assertEqual(p["budget"],p["total"]+128*1024**2)
            return {k:p[k] for k in ("token","path","quote")}
        args=prepare()
        collision=target/lib.LEAF
        collision.mkdir()
        conflict=self.wait(self.service.enqueue(self.key,"migrate_library",args,uid()),"failed")
        self.assertEqual(json.loads(conflict["error"])["code"],"version_conflict")
        self.assertEqual(list(collision.iterdir()),[])
        collision.rename(target/"unrelated")
        with patch.object(migrate,"check_room",side_effect=Fault("space")):
            self.wait(self.service.enqueue(self.key,"migrate_library",args,uid()),"blocked")
        self.assertFalse(collision.exists())
        with self.assertRaises(Fault):
            self.service.enqueue(self.key,"migrate_library",{**args,"token":"0"*64},uid())
        changed=self.wait(self.service.enqueue(self.key,"migrate_library",{**args,"quote":"0"*64},uid()),"failed")
        self.assertEqual(json.loads(changed["error"])["code"],"version_conflict")
        self.assertFalse(collision.exists())
        foreign=source/"not-registered.txt"
        foreign.write_bytes(b"not shipped")
        original=migrate.write_member
        def stop_after_one(*a):
            original(*a)
            raise Fault("interrupted")
        with patch.object(migrate,"write_member",side_effect=stop_after_one):
            first=self.wait(self.service.enqueue(self.key,"migrate_library",args,uid()),"interrupted")
        self.assertFalse((collision/lib.MARKER).exists())
        self.assertEqual(len(self.service.store.libraries()),1)
        result=json.loads(self.wait(self.service.retry(self.key,first["id"],uid()))["receipt"])
        self.assertGreater(result["reused"],0)
        self.assertEqual(self.service.store.selected(),self.key)
        self.assertEqual(len(self.service.store.libraries()),2)
        self.assertFalse((collision/foreign.name).exists())
        self.assertNotIn(str(target),json.dumps(result,ensure_ascii=False))
        self.assertNotIn("private.txt",json.dumps(self.service.summary()))
        self.service.store.select(result["destination"])
        destination=Snapshot(self.service,result["destination"])
        self.assertEqual(list(destination.files()),list(snap.files()))
        self.assertNotEqual(destination.token,snap.token)
        self.assertTrue(foreign.is_file())
        source.rename(self.parent/"原盘已拔出")
        checked=self.wait(self.service.enqueue(destination.key,"verify_library",{},uid()))
        r=json.loads(checked["receipt"])["verification"]
        self.assertTrue(r["file_integrity"] and r["readback_ok"])
        self.assertFalse(r["verified_recovery"])

    def test_migration_does_not_publish_corrupt_sources_or_overwrite_a_bad_partial_copy(self):
        import migration_v2 as migrate
        from catalogue_v2 import Snapshot
        note=self.root/"real.txt"
        note.write_bytes(b"12345")
        self.wait(self.service.enqueue(self.key,"personal_import",{"paths":[str(note)]},uid()))
        target=self.root/"second"
        target.mkdir()
        plan=migrate.plan(self.service,self.key,str(target))
        args={k:plan[k] for k in ("token","path","quote")}
        snap=Snapshot(self.service,self.key)
        relative=snap.pins["personal"].data["items"][0]["path"]
        path=snap.path("personal",relative)
        path.write_bytes(b"WRONG")
        first=self.wait(self.service.enqueue(self.key,"migrate_library",args,uid()),"failed")
        self.assertEqual(json.loads(first["error"])["code"],"hash_mismatch")
        self.assertFalse((target/lib.LEAF/lib.MARKER).exists())
        self.assertEqual(len(self.service.store.libraries()),1)
        path.write_bytes(note.read_bytes())
        bad=target/lib.LEAF/relative
        bad.parent.mkdir(parents=True,exist_ok=True)
        bad.write_bytes(b"OTHER")
        retry=self.wait(self.service.retry(self.key,first["id"],uid()),"failed")
        self.assertEqual(json.loads(retry["error"])["code"],"hash_mismatch")
        self.assertEqual(bad.read_bytes(),b"OTHER")
        self.assertEqual(self.service.store.selected(),self.key)

    def test_ui_does_not_publish_completion_while_the_library_is_locked(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        reached,release,reading=Event(),Event(),Event()
        original=lib.Context.save_hint
        def hold(ctx,component):
            reached.set()
            release.wait(10)
            return original(ctx,component)
        def observe():
            reading.set()
            return self.service.state()["jobs"]["items"][0]
        names=self.root/"source.gz"
        names.write_bytes(gzip.compress(b"12345\tFixture\n"))
        with patch.object(lib.Context,"save_hint",hold), ThreadPoolExecutor(1) as pool:
            key=self.service.enqueue(self.key,"names_local",dict(path=str(names)),uid())
            try:
                self.assertTrue(reached.wait(20))
                pending=pool.submit(observe)
                self.assertTrue(reading.wait(5))
                if self.service.control.acquire(blocking=False):
                    self.service.control.release()
                    self.fail("Task completion was exposed before the library was released")
                self.assertFalse(pending.done())
            finally:
                release.set()
            result=pending.result(timeout=10)
            self.assertEqual((result["id"],result["status"]),(key,"complete"))
            with lib.lease(self.parent/lib.LEAF/".fish-intake.lock"):
                self.assertFalse(self.service.failure)

    def test_transient_management_locks_do_not_repeat_worker_effects(self):
        import sqlite3
        store=self.service.store
        claim,finish,audit=store.claim,store.finish,lib.Context.audit
        executions=[]
        attempts={"claim":0,"finish":0}
        def retryable(op,original,*args,**kwargs):
            attempts[op]+=1
            if attempts[op]==1:
                busy=sqlite3.OperationalError("busy")
                busy.sqlite_errorcode=sqlite3.SQLITE_BUSY
                raise busy
            return original(*args,**kwargs)
        def work(ctx):
            executions.append(ctx.job)
            return audit(ctx)
        with patch.object(store,"claim",side_effect=lambda:retryable("claim",claim)), \
             patch.object(store,"finish",side_effect=lambda *a,**k:retryable("finish",finish,*a,**k)), \
             patch.object(lib.Context,"audit",work):
            key=self.service.enqueue(self.key,"audit",{},uid())
            self.wait(key)
        self.assertEqual(executions,[key])
        self.assertGreaterEqual(attempts["claim"],2)
        self.assertEqual(attempts["finish"],2)
        self.assertEqual(store.get("job",key)["attempts"],1)
        self.assertFalse(self.service.failure)
        self.wait(self.service.enqueue(self.key,"audit",{},uid()))

    def test_post_commit_hint_and_log_faults_allow_the_next_task(self):
        source=self.root/"one.gz"
        source.write_bytes(gzip.compress(b"101\tFirst Name\n"))
        with patch.object(lib.Context,"save_hint",side_effect=PermissionError()), \
             patch.object(self.service.store,"event",side_effect=PermissionError()):
            key=self.service.enqueue(self.key,"names_local",dict(path=str(source)),uid())
            self.wait(key)
            # The event log is written after the primary state commits.
            limit=time.monotonic()+5
            while not self.service.post_commit and time.monotonic()<limit:
                time.sleep(.01)
        self.assertEqual(self.service.post_commit,(key,"permission"))
        self.assertIsNotNone(self.service.store.current(self.key,"names"))
        self.assertFalse(self.service.failure)
        self.assertTrue(self.service.worker.is_alive())
        self.wait(self.service.enqueue(self.key,"audit",{},uid()))
        self.assertEqual(self.service.store.get("job",key)["status"],"complete")

    def test_batch_request_replay_cannot_substitute_silent_version_changes(self):
        request=uid()
        original=dict(pubchem=dict(source_version="a"*64))
        with self.service.control:
            batch=self.service.queue_sources(self.key,["pubchem"],request,original)
            try:
                self.assertEqual(batch,self.service.queue_sources(self.key,["pubchem"],request,original))
                for change in (None,dict(pubchem=dict(source_version="b"*64)),
                               dict(pubchem=dict(source_version="a"*64,reuse_generation="3"*64))):
                    with self.assertRaises(Fault) as caught:
                        self.service.queue_sources(self.key,["pubchem"],request,change)
                    self.assertEqual(caught.exception.code,"version_conflict")
                self.assertEqual(self.service.store.jobs(self.key)["total"],2)
            finally:
                self.service.cancel_batch(self.key,request)

    def test_estimate_rechecks_selection_without_opening_a_database_per_file(self):
        def many(kind,cancel,**kwargs):
            for _ in range(2000):
                cancel()
            return {}
        store=self.service.store
        with patch.object(lib.sources,"estimate",side_effect=many), \
             patch.object(store,"selected",wraps=store.selected) as selected:
            self.service.estimate(self.key,"pubchem")
            self.assertLess(selected.call_count,20)
        with patch.object(lib.sources,"estimate",side_effect=many), \
             patch.object(store,"selected",side_effect=[self.key,self.key,None]):
            with self.assertRaises(Fault) as changed:
                self.service.estimate(self.key,"pubchem")
            self.assertEqual(changed.exception.code,"version_conflict")

    def test_reject_wrong_disk_and_nested_locations(self):
        with self.assertRaises(Fault):
            self.service.connect("new",str(self.parent))
        with self.assertRaises(Fault):
            self.service.connect("new",str(self.parent/lib.LEAF))
        with self.assertRaises(Fault):
            self.service.connect("new",str(self.home))
        with self.assertRaises(Fault):
            self.service.connect("attach",str(self.root))
        with self.assertRaises(Fault):
            lib.LibraryService(self.home)
        result=self.service.connect("attach",str(self.parent))
        self.wait(result["job"])
        self.assertEqual(result["library"],self.key)
        self.assertFalse(self.service.state()["jobs"]["items"][0]["receipt"]["complete_library"])
        self.assertFalse(self.service.state()["versions"])
        receipt=self.service.state()["jobs"]["items"][0]["receipt"]
        self.assertTrue(receipt["empty"])
        self.assertEqual(receipt["issues"],0)
        self.assertEqual({r["component"] for r in receipt["checked"] if r.get("optional")},
                         {"names","base","documents",*lib.sources.FOLDERS})

    def test_audit_of_active_archive_distinguishes_missing_files_from_optional_sources(self):
        import hashlib
        root=self.parent/lib.LEAF
        content=b"synthetic independent source"
        sha=hashlib.sha256(content).hexdigest()
        path=root/".fish-v2"/"archives"/sha/"source.bin"
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
        hint=root/".fish-v2"/"selection"/"archive.json"
        hint.parent.mkdir(parents=True,exist_ok=True)
        hint.write_text(json.dumps(dict(format=1,component="archive",relative=path.relative_to(root).as_posix())),"utf8")
        def audit():
            return json.loads(self.wait(self.service.enqueue(self.key,"audit",{},uid()))["receipt"])
        first=audit()
        self.assertFalse(first["empty"])
        self.assertEqual(first["issues"],0)
        version=self.service.store.current(self.key,"archive")
        self.assertIsNotNone(version)
        path.rename(path.with_suffix(".removed"))
        for _ in range(2):
            failed=audit()
            self.assertFalse(failed["empty"])
            self.assertEqual(failed["issues"],1)
            error,=[x for x in failed["checked"] if x.get("error")]
            self.assertEqual((error["component"],error["error"]["code"]),("archive","missing"))
            self.assertEqual(self.service.store.current(self.key,"archive")["id"],version["id"])

    def test_audit_preserves_fault_for_incomplete_discovery_and_stale_hint(self):
        root=self.parent/lib.LEAF
        (root/"current-pubchem-synonyms"/("d"*32)).mkdir(parents=True)
        hint=root/".fish-v2"/"selection"/"pubchem.json"
        hint.parent.mkdir(parents=True,exist_ok=True)
        hint.write_text(json.dumps(dict(format=1,component="pubchem",relative="bad/path")),"utf8")
        receipt=json.loads(self.wait(self.service.enqueue(self.key,"audit",{},uid()))["receipt"])
        self.assertFalse(receipt["empty"])
        self.assertEqual(receipt["issues"],2)
        self.assertEqual({r["component"] for r in receipt["checked"] if r.get("error")},{"names","pubchem"})

    def test_different_disk_same_path_never_inherits_a_library(self):
        root=self.parent/lib.LEAF
        root.rename(self.parent/"removed")
        replacement=lib.new_root(self.parent)
        self.assertFalse(self.service.state()["online"])
        with self.assertRaises(Fault) as mismatch:
            self.service.enqueue(self.key,"audit",{},uid())
        self.assertEqual(mismatch.exception.code,"version_conflict")
        self.assertFalse((replacement/".fish-v2").exists())
        other=self.service.connect("attach",str(replacement))
        self.assertNotEqual(other["library"],self.key)
        self.wait(other["job"])
        self.assertEqual(self.service.store.jobs(self.key)["total"],0)

    def test_demo_does_not_touch_real_library_and_reopens(self):
        old=list((self.parent/lib.LEAF).iterdir())
        other=self.service.connect("example")
        self.wait(other["job"])
        self.assertEqual(old,list((self.parent/lib.LEAF).iterdir()))
        self.assertEqual(len(self.service.state()["versions"]),2)
        self.assertTrue(self.service.summary()["example"])
        with self.assertRaises(Fault):
            self.service.enqueue(other["library"],"names_online",{},uid())
        self.service.close()
        self.service=lib.LibraryService(self.home)
        self.assertEqual(other["library"],self.service.state()["library"])
        self.service.store.select(self.key)
        self.assertFalse(self.service.state()["versions"])
        self.assertNotIn(str(self.root),json.dumps(self.service.summary(),ensure_ascii=False))

    def test_file_pages_resolve_visible_files_only_and_keep_exact_global_filters(self):
        from catalogue_v2 import Snapshot
        path=self.root/"terms.gz"
        path.write_bytes(gzip.compress(b"381\tName-a\n392\tName-b\n"))
        self.wait(self.service.enqueue(self.key,"names_local",dict(path=str(path)),uid()))
        snap=Snapshot(self.service,self.key)
        for order in ("path","component"):
            for desc in (False,True):
                args=dict(sort=order,desc=desc,limit=1,offset=1)
                all_files=snap.inventory(args)
                with patch("catalogue_v2.member",wraps=member) as visit:
                    page=snap.inventory(dict(args,page_only=True))
                    self.assertEqual(visit.call_count,1)
                self.assertGreater(page["total"],2)
                self.assertIsNone(page["bytes"])
                self.assertEqual(page["page_bytes"],page["items"][0]["size"])
                for field in ("total","items","selection_key","token"):
                    self.assertEqual(page[field],all_files[field])
        for filters in (dict(sort="size"),dict(sort="status"),dict(minimum=1),dict(maximum=12345),
                        dict(status="verified"),dict(term="synonym-binding")):
            self.assertEqual(snap.inventory(dict(filters,page_only=True)),snap.inventory(filters))
        last=Path(page["items"][0]["location"])
        last.rename(last.with_name(last.name+".detached"))
        changed=snap.inventory(dict(args,page_only=True))
        self.assertEqual(changed["items"][0]["status"],"missing")
        self.assertEqual(changed["page_bytes"],0)
        self.assertEqual(snap.inventory(dict(status="missing",page_only=True))["total"],1)

    def test_historical_file_export_keeps_the_selected_copy_and_does_not_activate_it(self):
        import base64
        import zipfile
        from catalogue_v2 import Snapshot
        from exports_v2 import metadata
        versions=[]
        for n in (31,42):
            path=self.root/f"source-{n}.gz"
            path.write_bytes(gzip.compress(f"{n}\tName-{n}\n".encode()))
            self.wait(self.service.enqueue(self.key,"names_local",dict(path=str(path)),uid()))
            versions.append(self.service.store.current(self.key,"names"))
        first,second=versions
        snap=Snapshot(self.service,self.key)
        listing=snap.inventory(dict(generation=first["id"],sort="size",desc=True,term="synonym-binding"))
        item=next(row for row in listing["items"] if row["path"]==first["receipt"]["binding"])
        number=item["number"]
        selection=(1<<number).to_bytes(number//8+1,"little")
        query=dict(file_generation=first["id"],file_bits=base64.b64encode(selection).decode(),
                   selection_key=listing["selection_key"])
        args=dict(token=snap.token,scope="files",format="zip",query=query,tables=[])
        details=metadata(snap,args)
        self.assertEqual(details["versions"],{"names":first["revision"]})
        self.assertTrue(details["historical_files"])
        active=snap.inventory(dict(generation=second["id"]))
        current=dict(file_generation=second["id"],file_bits="AQ==",selection_key=active["selection_key"])
        self.assertFalse(metadata(snap,dict(args,query=current))["historical_files"])
        self.assertEqual(snap.pins["names"].g["id"],second["id"])
        for bad in (dict(query,file_generation=second["id"]),dict(query,file_bits="%%%"),dict(query,file_bits="AA=="),
                    dict(query,files=[item["path"]]),dict(query,selection_key="f"*64)):
            with self.assertRaises(Fault):
                metadata(snap,dict(args,query=bad))
        job=self.wait(self.service.enqueue(self.key,"export_library",args,uid()))
        saved=json.loads(job["receipt"])
        self.assertEqual(saved["versions"],{"names":first["revision"]})
        with zipfile.ZipFile(snap.root/".fish-v2/exports"/saved["file"]) as doc:
            manifest=json.loads(doc.read("library-manifest.json"))
            self.assertEqual(manifest["scope"],"files")
            self.assertEqual(manifest["versions"],{"names":first["revision"]})
            self.assertEqual(doc.read("library/"+item["path"]),(snap.root/item["path"]).read_bytes())
        self.assertEqual(self.service.store.current(self.key,"names")["id"],second["id"])
        self.service.store.set_registration(self.key,first["id"],"disabled")
        with self.assertRaises(Fault):
            metadata(snap,args)
        rejected=self.wait(self.service.enqueue(self.key,"export_library",args,uid()),"failed")
        self.assertEqual(json.loads(rejected["error"])["code"],"version_conflict")

    def test_binding_digest_rejects_changed_canonical_json_before_file_use_and_backup(self):
        from catalogue_v2 import Snapshot
        from store_v2 import pack
        source=self.root/"document.txt"
        source.write_text("Synthetic data","utf8")
        self.wait(self.service.enqueue(self.key,"personal_import",dict(paths=[str(source)]),uid()))
        store=self.service.store
        version=store.current(self.key,"personal")
        self.assertEqual(Snapshot(self.service,self.key).pins["personal"].data,version["receipt"])
        self.assertTrue(store.backup().is_file())
        with store.connection(write=True) as db:
            db.execute("UPDATE generation SET receipt=? WHERE id=?",
                       (pack(dict(version["receipt"],label="damaged")),version["id"]))
        for action in (lambda:Snapshot(self.service,self.key),store.backup):
            with self.assertRaises(Fault) as caught:
                action()
            self.assertEqual(caught.exception.code,"damaged_state")
        self.assertEqual(len(list((store.home/"backups").glob("*.sqlite"))),1)

    def test_real_names_worker_switch_and_refuse_corrupt_rollback(self):
        versions=[]
        for n in (10,20):
            path=self.root/f"private-{n}.gz"
            src=gzip.compress(f"{n}\tlabel\n".encode())
            path.write_bytes(src)
            self.wait(self.service.enqueue(self.key,"names_local",dict(path=str(path)),uid()))
            self.assertEqual(path.read_bytes(),src)
            versions.append(self.service.store.current(self.key,"names"))
        first,second=versions
        self.assertNotEqual(first["id"],second["id"])
        def switch(target,expected):
            return self.service.enqueue(self.key,"rollback",dict(generation=target["id"],expected=expected["id"]),uid())
        self.wait(switch(first,second))
        self.assertEqual(self.service.store.current(self.key,"names")["id"],first["id"])
        member(self.parent/lib.LEAF,second["receipt"]["binding"]).write_text("{}")
        self.wait(switch(second,first),"failed")
        self.assertEqual(self.service.store.current(self.key,"names")["id"],first["id"])
        self.assertNotIn("private",str(self.service.summary()))
        self.assertIn("hash_mismatch",str(self.service.summary()))

    def test_probe_reuse_and_changed_source_never_starts_an_unconfirmed_transfer(self):
        import current_synonyms as synonyms
        import hashlib
        root=Path(self.service.store.get("library",self.key)["location"])
        content=gzip.compress(b"105\tSynthetic Alias\n")
        version=hashlib.md5(content).hexdigest()
        contact=dict(md5=version,bytes=len(content),files=1)
        original=root/"current-pubchem-synonyms"/version/synonyms.net.SYNONYM_NAME
        original.parent.mkdir(parents=True)
        original.write_bytes(content)
        name="names_online"
        with patch.object(synonyms,"inspect",return_value=contact),patch.object(lib.Transfer,"fetch") as fetch:
            estimate=self.service.estimate(self.key,name)
            self.assertEqual(estimate["transfer_bytes"],len(content))
            self.assertIsNone(estimate["reuse_generation"])
            args=dict(source_version=estimate["source_version"])
            self.wait(self.service.enqueue(self.key,name,args,uid()))
            first=self.service.store.current(self.key,"names")
            local=self.service.estimate(self.key,name)
            self.assertEqual(local["budget"],0)
            self.assertEqual(local["reuse_generation"],first["id"])
            self.assertEqual(local["reusable_bytes"],len(content))
            self.assertEqual(local["transfer_bytes"],0)
            quote=dict(args,reuse_generation=first["id"])
            done=self.wait(self.service.enqueue(self.key,name,quote,uid()))
            self.assertTrue(json.loads(done["receipt"])["reused"])
            with self.assertRaises(Fault):
                self.service.queue_sources(self.key,[name],uid(),dict(pubchem=quote))
            with self.assertRaises(Fault):
                self.service.enqueue(self.key,name,dict(args,unexpected=True),uid())
            with patch.object(synonyms,"inspect",return_value=dict(contact,md5="f"*32)):
                failed=self.wait(self.service.enqueue(self.key,name,args,uid()),"failed")
                self.assertEqual(json.loads(failed["error"])["code"],"source_changed")
            self.assertEqual(self.service.store.current(self.key,"names")["id"],first["id"])
            self.service.store.clear_cache()
            self.assertIsNone(self.service.estimate(self.key,name)["reuse_generation"])
            fetch.assert_not_called()

    def test_interrupted_plan_retries_same_generation(self):
        with patch.object(lib.assets,"names") as build:
            observed=[]
            def broken(ctx,online):
                observed.append(ctx.plan(lambda:dict(md5=uid())))
                raise Fault("disconnected")
            build.side_effect=broken
            initial=self.service.enqueue(self.key,"names_online",{},uid())
            self.wait(initial,"failed")
            self.wait(self.service.retry(self.key,initial,uid()),"failed")
            self.assertEqual(observed[0],observed[1])
            self.wait(self.service.enqueue(self.key,"names_online",{},uid()),"failed")
            self.assertNotEqual(observed[0],observed[2])

    def test_restore_preserves_old_database_and_checks_integrity(self):
        from recovery_v2 import restore,validate
        self.service.configure(2)
        backup=self.service.store.backup()
        self.service.configure(3)
        database=self.service.store.db
        with self.assertRaises(Fault) as locked:
            restore(self.home,backup.name)
        self.assertEqual(locked.exception.code,"locked")
        self.service.close()
        old=database.read_bytes()
        data=backup.read_bytes()
        backup.write_bytes(data[:-1]+bytes([data[-1]^1]))
        with self.assertRaises(Fault) as broken:
            restore(self.home,backup.name)
        self.assertEqual(broken.exception.code,"hash_mismatch")
        self.assertFalse((database.parent/"active-store.json").exists())
        backup.write_bytes(data)
        recovered=restore(self.home,backup.name)
        validate(recovered)
        self.assertNotEqual(recovered,database)
        self.assertEqual(database.read_bytes(),old)
        self.service=lib.LibraryService(self.home)
        self.assertEqual(self.service.connections(),2)
        self.assertEqual(self.service.state()["library"],self.key)
        self.assertEqual(self.service.store.db,recovered)

    def test_local_error_stage_and_untrusted_diagnostic_fields(self):
        source=self.root/"private-error.gz"
        source.write_bytes(b"this archive is not compressed")
        key=self.service.enqueue(self.key,"names_local",dict(path=str(source)),uid())
        row=self.wait(key,"failed")
        error=json.loads(row["error"])
        self.assertEqual(error["code"],"hash_mismatch")
        self.assertEqual(error["stage"],"检查同义词原件格式")
        self.assertNotIn(error["stage"],str(self.service.summary()))
        with self.service.store.connection(write=True) as db:
            db.execute("UPDATE job SET status=?,kind=?,error=? WHERE id=?",
                    ("private/status","private/kind",json.dumps(dict(code="private/code")),key))
        summary=self.service.summary()
        self.assertNotIn("private",str(summary))
        self.assertEqual(summary["tasks"][0]["status"],"unknown")
        self.assertIsNone(summary["tasks"][0]["error"])

    def test_cancel_active_no_publish(self):
        import threading
        started=threading.Event()
        def wait(ctx,online):
            started.set()
            ctx.stop.wait(3)
            ctx.cancel()
            raise AssertionError
        with patch.object(lib.assets,"names",side_effect=wait):
            initial=self.service.enqueue(self.key,"names_online",{},uid())
            self.assertTrue(started.wait(3))
            queued=self.service.enqueue(self.key,"audit",{},uid())
            second=self.root/"资料盘2"
            second.mkdir()
            other=self.service.connect("new",str(second))["library"]
            self.assertEqual(self.service.state()["jobs"]["elsewhere"],{self.key:2})
            for key in (self.key,other):
                with self.assertRaises(Fault) as invalid:
                    self.service.cancel(initial,key)
                self.assertEqual(invalid.exception.code,"version_conflict")
            self.service.store.select(self.key)
            self.service.cancel(queued)
            self.service.cancel(initial)
            self.assertEqual(self.wait(queued,"cancelled")["stage"],"已停止")
            self.wait(initial,"cancelled")
            self.assertEqual(self.service.state()["versions"],[])
