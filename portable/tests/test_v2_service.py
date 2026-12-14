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
            self.service.cancel(queued)
            self.service.cancel(initial)
            self.wait(queued,"cancelled")
            self.wait(initial,"cancelled")
            self.assertEqual(self.service.state()["versions"],[])
