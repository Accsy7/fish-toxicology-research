"""Only synthetic materials, only on the hosted QA volume."""
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"desktop"),str(ROOT/"app")]
from catalogue_v2 import Snapshot
from diagnostics import Fault
from documents_v2 import BACKUP,LEGACY_BACKUP,archive_sources,read,search,segments
from library_v2 import LibraryService
from store_v2 import uid


class Documents(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.app=LibraryService(self.folder/"state")
        self.addCleanup(self.app.close)
        self.key=self.app.connect("new",str(self.folder))["library"]

    def job(self,kind,**args):
        key=self.app.enqueue(self.key,kind,args,uid())
        end=time.monotonic()+45
        while time.monotonic()<end:
            j=self.app.store.get("job",key)
            if j["status"]=="complete":
                return json.loads(j["receipt"])
            if j["status"] not in ("queued","running"):
                self.fail(j)
            time.sleep(.03)
        self.fail("task timeout")

    def test_verification_reads_real_bytes_even_with_primed_cache(self):
        note=self.folder/"not-in-receipt.txt"
        note.write_bytes(b"confidential text")
        self.job("personal_import",paths=[str(note)])
        proof=self.job("verify_library")["verification"]
        self.assertFalse(proof["verified_recovery"])
        self.assertIsNone(proof["archive_sha256"])
        self.assertTrue(proof["file_integrity"] and proof["readback_ok"])
        self.assertEqual([r["kind"] for r in proof["checks"]],["personal"])
        self.assertFalse(proof["notes"])
        self.assertFalse(proof["restarted"])
        for secret in (note.name,str(self.folder),"confidential"):
            self.assertNotIn(secret,json.dumps(proof))
        snap=Snapshot(self.app,self.key)
        rel=snap.pins["personal"].data["items"][0]["path"]
        path=snap.path("personal",rel)
        old=path.stat()
        path.write_bytes(b"X"*old.st_size)
        os.utime(path,ns=(old.st_atime_ns,old.st_mtime_ns))
        key=self.app.enqueue(self.key,"verify_library",{},uid())
        end=time.monotonic()+15
        while time.monotonic()<end:
            j=self.app.store.get("job",key)
            if j["status"] not in ("running","queued"):
                break
            time.sleep(.03)
        self.assertEqual(json.loads(j["error"])["code"],"hash_mismatch")
        self.assertFalse(j["receipt"])
        self.assertEqual(snap.ids,Snapshot(self.app,self.key).ids)
        self.assertEqual(note.read_bytes(),b"confidential text")

    def test_documents_and_restore(self):
        a=self.folder/"示例资料.md"
        b=self.folder/"fixture.csv"
        a.write_text("first\n第二行 synthetic token\n<script>literal text</script>\n",encoding="utf8")
        b.write_bytes(b'field,value\n"comma,value",2\n')
        result=self.job("personal_import",paths=[str(a),str(b)])
        self.assertEqual(result["added"],2)
        cur=self.app.store.current(self.key,"personal")
        self.assertEqual(self.job("personal_import",paths=[str(a)])["duplicates"],1)
        data=search(self.app,self.key,dict(generation=cur["id"],term="SYNTHETIC"))
        row=data["rows"][0]
        self.assertEqual(row["location"],"第 2 行")
        query=dict(id=row["document_id"],generation=cur["id"])
        self.assertEqual(read(self.app,self.key,query,original=True)[0],a.read_bytes())
        self.assertEqual(len(read(self.app,self.key,query)["rows"]),3)
        snap=Snapshot(self.app,self.key)
        saved=self.job("export_library",format="documents",scope="all",query={},tables=[],token=snap.token)
        path=snap.root/".fish-v2"/"exports"/saved["file"]
        self.assertEqual(len(list(archive_sources(path,lambda:None))),2)
        second=self.folder/"next"
        second.mkdir()
        self.key=self.app.connect("new",str(second))["library"]
        self.assertEqual(self.job("personal_restore",path=str(path))["added"],2)
        current=self.app.store.current(self.key,"personal")
        self.assertEqual(read(self.app,self.key,dict(query,generation=current["id"]),original=True)[0],a.read_bytes())
        self.assertNotIn("示例资料",json.dumps(self.app.summary(),ensure_ascii=False))
        a.write_bytes(b"more")
        self.job("personal_import",paths=[str(a)])
        with self.assertRaises(Fault):
            read(self.app,self.key,dict(query,generation=current["id"]))
        latest=self.app.store.current(self.key,"personal")
        self.assertEqual(latest["receipt"]["count"],3)
        self.job("rollback",generation=current["id"],expected=latest["id"])
        self.assertEqual(self.app.store.current(self.key,"personal")["receipt"]["count"],2)

    def test_handoff_is_optional_private_and_bound_to_the_selected_backup(self):
        from restore_v2 import plan
        from receiver_v2 import inventory
        note=self.folder/"private-title.txt"
        note.write_bytes(b"private passage")
        self.job("personal_import",paths=[str(note)])
        snap=Snapshot(self.app,self.key)
        def save():
            return self.job("export_library",format="zip",scope="all",query={},tables=[],token=snap.token)
        saved=save()
        archive=snap.root/".fish-v2"/"exports"/saved["file"]
        data=saved["handoff"]
        raw=json.dumps(data)
        self.assertEqual(data["archive_sha256"],saved["sha256"])
        self.assertEqual(data["archive_bytes"],archive.stat().st_size)
        self.assertEqual(data["files"],len(list(snap.files())))
        for private in [str(self.folder),saved["file"],note.name,"private passage",*(sha for _,_,sha in snap.files())]:
            self.assertNotIn(private,raw)
        self.assertEqual(data["inventory_sha256"],inventory({"personal":snap.pins["personal"].data})[1])
        self.assertLess(len(raw),16384)
        scope=dict(path=str(archive),sha256=saved["sha256"])
        self.assertEqual(plan(self.app,self.key,scope)["review"]["via"],"digest")
        review=plan(self.app,self.key,dict(scope,handoff=raw))
        self.assertEqual(review["review"]["via"],"handoff")
        self.assertFalse(review["partial"])
        bad=[dict(files=data["files"]+1),dict(schema=True),dict(bytes=-1),dict(components=[]),
             dict(archive_sha256="0"*64),dict(inventory_sha256="0"*64),
             dict(archive_bytes=data["archive_bytes"]+1),dict(versions_sha256="0"*64),
             dict(version="0.0.1"),dict(extra="field")]
        for other in ["{",raw[:-1]+',"schema":1}'," "*32769]+[json.dumps(dict(data,**m)) for m in bad]:
            with self.assertRaises(Fault) as ex:
                plan(self.app,self.key,dict(scope,handoff=other))
            self.assertEqual(ex.exception.code,"handoff")
        self.assertEqual(snap.ids,Snapshot(self.app,self.key).ids)
        # Substitution with identical bytes after preview still needs consent again.
        old=archive.with_name("original.zip")
        archive.rename(old)
        archive.write_bytes(old.read_bytes())
        with self.assertRaises(Fault) as ex:
            self.app.enqueue(self.key,"restore_library",dict(scope,token=snap.token,review=review["review"]),uid())
        self.assertEqual(ex.exception.code,"backup_changed")
        self.assertEqual(snap.ids,Snapshot(self.app,self.key).ids)
        review=plan(self.app,self.key,dict(scope,handoff=raw))
        self.job("restore_library",token=snap.token,review=review["review"],**scope)
        record=self.job("verify_library")["verification"]
        self.assertTrue(record["handoff_checked"] and record["archive_matches"] and record["inventory_compared"])
        self.assertEqual(record["inventory_sha256"],data["inventory_sha256"])
        self.assertEqual(record["backup_origin"],{f:data[f] for f in ("archive_bytes","version","versions_sha256")})
        self.assertFalse(record["verified_recovery"])
        self.assertNotIn(note.name,json.dumps(record))

    def test_handoff_preserves_multiplicity_coverage_and_component_boundaries(self):
        from receiver_v2 import inventory
        sha="a"*64
        def one(names,**settings):
            return dict(files=dict.fromkeys(names,sha),**settings)
        groups,expected=inventory({"personal":one(["a","b"])})
        self.assertEqual(groups[0]["files"],2)
        self.assertEqual(expected,inventory({"personal":one(["c","d"])})[1])
        self.assertNotEqual(expected,inventory({"personal":one(["a"])})[1])
        self.assertNotEqual(expected,inventory({"documents":one(["a","b"])})[1])
        partial,changed=inventory({"personal":one(["a","b"],count=2,required=3,skipped=1)})
        self.assertEqual(partial[0]["missing"],1)
        self.assertNotEqual(expected,changed)

    def test_incomplete_or_duplicate_readbacks_cannot_confirm_recovery(self):
        from receiver_v2 import readback_status
        names=dict(kind="names",rows=1,ok=True,formats=["csv"])
        personal=dict(kind="personal",ok=True)
        self.assertIsNone(readback_status({"archive","legacy-originals"},[]))
        groups={"personal","names","archive"}
        self.assertTrue(readback_status(groups,[names,personal]))
        for bad in [[],[names],[names,names],[names,personal,personal],
                    [dict(names,rows=0),personal],[dict(names,formats=[]),personal],
                    [dict(names,ok=False),personal]]:
            self.assertFalse(readback_status(groups,bad))
        self.assertTrue(readback_status({"documents"},[dict(kind="original",ok=True)]))
        self.assertTrue(readback_status({"documents"},[dict(kind="pdf",ok=True)]))

    def test_shared_member_survives_restore_and_export(self):
        from assets_v2 import signature
        from restore_v2 import plan
        from receiver_v2 import handoff
        note=self.folder/"shared.txt"
        note.write_bytes(b"synthetic shared source")
        self.job("personal_import",paths=[str(note)])
        snap=Snapshot(self.app,self.key)
        saved=self.job("export_library",format="zip",scope="all",query={},tables=[],token=snap.token)
        archive=snap.root/".fish-v2"/"exports"/saved["file"]
        shared=self.folder/"shared.zip"
        with zipfile.ZipFile(archive) as source,zipfile.ZipFile(shared,"x") as output:
            doc=json.loads(source.read("library-manifest.json"))
            for row in doc["files"]:
                name="library/"+row["path"]
                output.writestr(name,source.read(name))
            # A second component legitimately owns one of the same paths.
            first=doc["files"][0]
            rec=dict(label="Shared",count=1,files={first["path"]:first["sha256"]})
            doc["receipts"]["legacy-originals"]=rec
            doc["versions"]["legacy-originals"]=signature(["legacy-originals",rec])
            output.writestr("library-manifest.json",json.dumps(doc))
        sha=hashlib.sha256(shared.read_bytes()).hexdigest()
        ticket=handoff(doc,shared.stat().st_size,sha)
        self.assertEqual(sum(c["files"] for c in ticket["components"]),ticket["files"]+1)
        other=self.folder/"other"
        other.mkdir()
        self.key=self.app.connect("new",str(other))["library"]
        review=plan(self.app,self.key,dict(path=str(shared),handoff=json.dumps(ticket)))
        self.job("restore_library",path=str(shared),sha256=sha,token=review["token"],review=review["review"])
        record=self.job("verify_library")["verification"]
        self.assertTrue(record["inventory_compared"] and record["archive_matches"] and record["readback_ok"])
        self.assertEqual(record["file_only"],["legacy-originals"])
        next_ticket=self.job("export_library",format="zip",scope="all",query={},tables=[],
                             token=Snapshot(self.app,self.key).token)["handoff"]
        for key in ("files","bytes","inventory_sha256","components"):
            self.assertEqual(record[key],ticket[key])
            self.assertEqual(next_ticket[key],ticket[key])

    def test_whole_archive_relocation_and_boundaries(self):
        import gzip
        from restore_v2 import plan,data_path
        from queries_v2 import match_names,Pin
        src=self.folder/"project.txt"
        src.write_bytes(b"synthetic content")
        self.job("personal_import",paths=[str(src)])
        synonyms=self.folder/"synonyms.gz"
        synonyms.write_bytes(gzip.compress(b"682\tLocal Name\n"))
        self.job("names_local",path=str(synonyms))
        snap=Snapshot(self.app,self.key)
        saved=self.job("export_library",format="zip",scope="all",query={},tables=[],token=snap.token)
        archive=snap.root/".fish-v2"/"exports"/saved["file"]
        other=self.folder/"relocated"
        other.mkdir()
        self.key=self.app.connect("new",str(other))["library"]
        preview=plan(self.app,self.key,dict(path=str(archive)))
        self.assertEqual(len(preview["sources"]),2)
        self.job("restore_library",path=str(archive),sha256=saved["sha256"],token=preview["token"])
        restored=Snapshot(self.app,self.key)
        self.assertEqual(set(restored.pins),{"personal","names"})
        self.assertEqual(int(match_names(restored.pins["names"],"Local Name",5,0)[0][0]["cid"]),682)
        personal=restored.pins["personal"]
        query=dict(generation=personal.g["id"],id=personal.data["items"][0]["id"])
        self.assertEqual(read(self.app,self.key,query,original=True)[0],src.read_bytes())
        for test in ("../file","C:/data","dir/nul","dir/a.exe","a//b","file:metadata","a. "):
            with self.assertRaises(Fault):
                data_path(test)
        selected=self.job("export_library",format="zip",scope="files",query=dict(files=[next(restored.files())[1]]),
                          tables=[],token=restored.token)
        self.assertNotIn("handoff",selected)
        with self.assertRaises(Fault):
            plan(self.app,self.key,dict(path=str(restored.root/".fish-v2"/"exports"/selected["file"])))

    def test_only_damaged_files_repaired_and_relocatable_again(self):
        import gzip
        from restore_v2 import plan
        from queries_v2 import match_names
        note=self.folder/"original.txt"
        note.write_bytes(b"keep intact")
        self.job("personal_import",paths=[str(note)])
        names=self.folder/"names.gz"
        names.write_bytes(gzip.compress(b"516\tSame Version\n"))
        self.job("names_local",path=str(names))
        initial=Snapshot(self.app,self.key)
        saved=self.job("export_library",format="zip",scope="all",query={},tables=[],token=initial.token)
        archive=initial.root/".fish-v2"/"exports"/saved["file"]
        args=dict(path=str(archive),sha256=saved["sha256"])
        self.assertTrue(plan(self.app,self.key,args)["can_repair"])
        same=self.job("repair_library",token=initial.token,**args)
        self.assertEqual(same["repaired"],0)
        self.assertNotIn("transfer",same)
        self.assertEqual(initial.ids,Snapshot(self.app,self.key).ids)
        target=self.folder/"restored-again"
        target.mkdir()
        self.key=self.app.connect("new",str(target))["library"]
        preview=plan(self.app,self.key,args)
        self.assertFalse(preview["can_repair"])
        self.job("restore_library",token=preview["token"],**args)
        snap=Snapshot(self.app,self.key)
        bucket=next(r for r in snap.pins["names"].data["files"] if r.endswith(".parquet"))
        index=snap.path("names",bucket)
        item=snap.pins["personal"].data["items"][0]["path"]
        bad=snap.path("personal",item)
        old=bad.stat()
        bad.write_bytes(b"?"*old.st_size)
        os.utime(bad,ns=(old.st_atime_ns,old.st_mtime_ns))
        index.rename(index.with_suffix(".detached"))
        self.assertTrue(plan(self.app,self.key,args)["can_repair"])
        for alternate,expected in [({**args,"sha256":"0"*64},"hash_mismatch"),(args,"space")]:
            with patch("restore_v2.check_room",side_effect=Fault("space")):
                key=self.app.enqueue(self.key,"repair_library",dict(token=snap.token,**alternate),uid())
                end=time.monotonic()+15
                while time.monotonic()<end:
                    job=self.app.store.get("job",key)
                    if job["status"] not in ("queued","running"):
                        break
                    time.sleep(.03)
                self.assertEqual(json.loads(job["error"])["code"],expected)
                self.assertEqual(snap.ids,Snapshot(self.app,self.key).ids)
        proof=self.job("repair_library",token=snap.token,**args)
        self.assertEqual(proof["repaired"],2)
        self.assertGreaterEqual(proof["copied"],2)
        self.assertGreaterEqual(proof["reused"],1)
        self.assertFalse(index.exists())
        self.assertEqual(bad.read_bytes(),b"?"*old.st_size)
        self.assertEqual(note.read_bytes(),b"keep intact")
        clean=Snapshot(self.app,self.key)
        self.assertNotEqual(clean.ids,snap.ids)
        self.assertEqual(clean.pins["personal"].data["database"],snap.pins["personal"].data["database"])
        self.assertEqual(int(match_names(clean.pins["names"],"Same Version",5,0)[0][0]["cid"]),516)
        self.assertEqual(clean.path("personal",clean.pins["personal"].data["items"][0]["path"]).read_bytes(),note.read_bytes())
        report=self.job("verify_library")["verification"]
        self.assertTrue(report["file_integrity"] and report["readback_ok"] and report["archive_matches"])
        self.assertFalse(report["verified_recovery"])
        self.assertEqual(self.job("repair_library",token=clean.token,**args)["repaired"],0)
        again=self.job("export_library",format="zip",scope="all",query={},tables=[],token=clean.token)
        backup=clean.root/".fish-v2"/"exports"/again["file"]
        target=self.folder/"moved-once-more"
        target.mkdir()
        self.key=self.app.connect("new",str(target))["library"]
        self.job("restore_library",token=Snapshot(self.app,self.key).token,path=str(backup),sha256=again["sha256"])
        self.assertTrue(self.job("verify_library")["verification"]["readback_ok"])

    def test_standalone_backup_partial_restore_and_restart(self):
        import gzip
        from exports_v2 import metadata
        from restore_v2 import plan
        from queries_v2 import match_names
        note=self.folder/"原始笔记.md"
        note.write_bytes(b"offline backup source")
        self.job("personal_import",paths=[str(note)])
        initial=Snapshot(self.app,self.key)
        args=dict(format="zip",scope="all",query={},tables=[],token=initial.token)
        backup=self.folder/"另存的备份"
        backup.mkdir()
        for unsafe in [self.folder/"missing",initial.root,self.app.home,self.app.store.home]:
            with self.assertRaises(Fault):
                metadata(initial,dict(args,query=dict(backup_folder=str(unsafe))))
        args["query"]=dict(backup_folder=str(backup))
        preview=metadata(initial,args)
        self.assertEqual(Path(preview["output"]),backup)
        args["query"]["filename"]=preview["suggested_filename"]
        receipt=self.job("export_library",**args)
        self.assertEqual(receipt["file"],preview["suggested_filename"])
        archive=backup/receipt["file"]
        trusted=hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(trusted,receipt["sha256"])
        self.assertNotIn(str(backup),json.dumps(self.app.summary(),ensure_ascii=False))
        # Exit the sending application before physically detaching its files.
        self.app.close()
        self.assertFalse(self.app.worker.is_alive())
        initial.root.rename(self.folder/"unplugged-source")
        note.rename(self.folder/"unplugged-note")
        target=self.folder/"new-target"
        target.mkdir()
        home=self.folder/"new-manager"
        from contextlib import ExitStack
        active=ExitStack()
        self.addCleanup(active.close)
        self.app=LibraryService(home)
        active.callback(self.app.close)
        self.key=self.app.connect("new",str(target))["library"]
        names=self.folder/"index.gz"
        names.write_bytes(gzip.compress(b"9827\tRetain\n"))
        self.job("names_local",path=str(names))
        original=Snapshot(self.app,self.key)
        preview=plan(self.app,self.key,dict(path=str(archive)))
        self.assertEqual(preview["retained"],["names"])
        self.assertIsNone(preview["sources"][0]["current"])
        self.assertEqual(preview["sources"][0]["incoming"],initial.pins["personal"].g["revision"])
        bad=self.app.enqueue(self.key,"restore_library",dict(path=str(archive),sha256="f"*64,token=preview["token"]),uid())
        end=time.monotonic()+15
        while time.monotonic()<end:
            job=self.app.store.get("job",bad)
            if job["status"] not in ("running","queued"):
                break
            time.sleep(.03)
        self.assertEqual(json.loads(job["error"])["code"],"hash_mismatch")
        self.assertEqual(Snapshot(self.app,self.key).ids,original.ids)
        self.assertFalse((original.root/".fish-v2"/"restored").exists())
        self.job("restore_library",path=str(archive),sha256=trusted,token=preview["token"])
        again=plan(self.app,self.key,dict(path=str(archive)))
        self.assertTrue(again["sources"][0]["current"])
        active.close()
        archive.rename(self.folder/"unplugged-backup.zip")
        with self.subTest("restore does not retain a dependency on either original or archive"):
            self.app=LibraryService(home)
            self.addCleanup(self.app.close)
            restored=Snapshot(self.app,self.key)
            self.assertEqual(restored.ids["names"],original.ids["names"])
            proof=self.job("verify_library")["verification"]
            self.assertEqual(proof["archive_sha256"],trusted)
            self.assertTrue(proof["restarted"])
            self.assertTrue(proof["readback_ok"])
            self.assertEqual({r["kind"] for r in proof["checks"]},{"names","personal"})
            self.assertFalse(proof["archive_matches"])
            self.assertEqual(proof["additional"],["names"])
            self.assertFalse(proof["verified_recovery"])
            self.assertEqual(int(match_names(restored.pins["names"],"Retain",5,0)[0][0]["cid"]),9827)
            personal=restored.pins["personal"]
            query=dict(generation=personal.g["id"],id=personal.data["items"][0]["id"])
            self.assertEqual(read(self.app,self.key,query,original=True)[0],b"offline backup source")

    def test_legacy_projection_and_integrity(self):
        raw=b"public mock"
        sha=hashlib.sha256(raw).hexdigest()
        meta=dict(schema=LEGACY_BACKUP,documents={"sha256:"+sha:dict(store="safe",metadata=dict(
            label="fixture.txt",original="raw.txt",source_bytes=len(raw),source_sha256=sha))},
            files=[dict(path="safe/raw.txt",bytes=len(raw),sha256=sha)])
        for i,content in enumerate((raw,b"public nope")):
            path=self.folder/f"test{i}.zip"
            with zipfile.ZipFile(path,"w") as z:
                z.writestr("workspace-manifest.json",json.dumps(meta))
                z.writestr("safe/raw.txt",content)
            if i:
                with self.assertRaises(Fault):
                    list(archive_sources(path,lambda:None))
            else:
                self.assertEqual(list(archive_sources(path,lambda:None))[0][2],raw)
        with zipfile.ZipFile(self.folder/"extra.zip","w") as z:
            z.writestr("workspace-manifest.json",json.dumps(meta))
            z.writestr("../unwanted",b"no")
        with self.assertRaises(Fault):
            list(archive_sources(self.folder/"extra.zip",lambda:None))

    def test_legacy_data_only(self):
        import gzip,legacy_v2
        src=self.folder/"prior"
        tsv=src/"addons/kegg-local/raw/example.tsv"
        tsv.parent.mkdir(parents=True)
        tsv.write_bytes(b"x\ty\n1\t2\n")
        digest=hashlib.sha256(tsv.read_bytes()).hexdigest()
        owner=self.folder/"software/app"
        owner.mkdir(parents=True)
        listing=owner/"reader-files.json.gz"
        listing.write_bytes(gzip.compress(b"synthetic"))
        def mock_rows(*args):
            return listing,[
                ["",tsv.relative_to(src).as_posix(),"",["kegg-local"],tsv.stat().st_size,digest],
                ["","addons/kegg-local/skip.py","",["kegg-local"],5,"0"*64],
                ["","addons/kegg-local/raw/missing.tsv","",["kegg-local"],1,"1"*64]]
        params=dict(path=str(src),owner=str(self.folder))
        with patch("legacy_v2.manifest",mock_rows),patch("assets_v2.BASE_LIST",hashlib.sha256(listing.read_bytes()).hexdigest()):
            rows=legacy_v2.plan(self.app,self.key,params)
            row=next(r for r in rows["groups"] if r["group"]=="kegg-local")
            self.assertEqual((row["found"],row["required"],row["skipped"]),(1,2,1))
            result=self.job("adopt_legacy",**params,groups=["kegg-local"],max_copy=row["copy_bytes"])
            self.assertTrue(result["checked"][0]["partial"])
        snap=Snapshot(self.app,self.key)
        table=next(t for t in snap.info()["tables"] if t["name"]=="kegg_rows")
        self.assertEqual(snap.query(dict(table=table["id"]))["rows"][1]["field_2"],"2")
        self.assertEqual(hashlib.sha256(tsv.read_bytes()).hexdigest(),digest)
        g=self.app.store.versions(self.key)[0]
        for mode in ("disabled","removed"):
            self.app.store.set_registration(self.key,g["id"],mode)
            self.assertEqual(self.app.store.versions(self.key)[0]["registration"],mode)
            with self.assertRaises(Fault):
                snap.inventory(dict(generation=g["id"]))
            self.assertEqual(len(snap.query(dict(table=table["id"]))["rows"]),2)
        self.app.store.set_registration(self.key,g["id"],"enabled")
        self.assertEqual(snap.inventory(dict(generation=g["id"]))["total"],2)

    def test_archived_notes_only_from_pinned_json(self):
        import media_v2
        item=self.folder/"example.zip"
        payload=json.dumps(dict(schema="fish-project-notes-v1",source_version="fixture",
            credits="example",scope="mock",records=[dict(id="1",kind="study",title="sample",source="test",
             note="synthetic",extra="skip this field")])).encode()
        with zipfile.ZipFile(item,"w") as z:
            z.writestr("FishToxicology/software/app/release-reference/project-research-notes.json",payload)
        with self.assertRaises(Fault):
            media_v2.read_notes(str(item))
        with patch.object(media_v2,"NOTES_SHA",hashlib.sha256(payload).hexdigest()):
            doc=media_v2.read_notes(str(item))
            self.assertEqual(doc["items"][0]["note"],"synthetic")
            self.assertNotIn("extra",doc["items"][0])
        self.assertFalse(Snapshot(self.app,self.key).pins)

    def test_reference_before_connecting(self):
        import media_v2
        item=self.folder/"release.zip"
        payload=b"CREATE TABLE demo(value TEXT);"
        with zipfile.ZipFile(item,"w") as z:
            z.writestr("FishToxicology/software/app/release-reference/schema.sql",payload)
            z.writestr("FishToxicology/software/app/release-reference/other.txt",b"other")
        for name in ("schema.sql","other.txt","../schema.sql",None):
            with self.assertRaises(Fault):
                media_v2.reference(str(item),name)
        refs={"schema.sql":(hashlib.sha256(payload).hexdigest(),"application/sql")}
        with patch.object(media_v2,"REFERENCES",refs):
            self.assertEqual(media_v2.reference(str(item),"schema.sql"),(payload,"application/sql","schema.sql"))

    def test_pinned_catalog_import(self):
        import assets_v2,media_v2
        from pathlib import Path
        item=self.folder/"transfer-test.zip"
        contents={"reader-files.json.gz":b"fixture","sources/material_catalog.json":b"{}"}
        pins={k:hashlib.sha256(v).hexdigest() for k,v in contents.items()}
        with zipfile.ZipFile(item,"w") as z:
            for k,v in contents.items():
                z.writestr("FishToxicology/software/app/"+k,v)
            z.writestr("FishToxicology/software/app/other.txt",b"do not extract")
            z.writestr("../escape",b"do not extract")
        with self.assertRaises(Fault):
            media_v2.catalog_members(item,dict(pins,**{"reader-files.json.gz":"0"*64}))
        with patch.object(media_v2,"PINS",{"reader-files.json.gz":pins["reader-files.json.gz"]}),\
             patch.object(assets_v2,"DOC_LIST",pins["sources/material_catalog.json"]):
            result=self.job("catalog_zip",path=str(item))
            self.assertEqual(result["catalog_files"],2)
            base=Path(self.app.store.get("library",self.key)["location"])/".fish-v2/catalog"
            self.assertEqual({p.relative_to(base).as_posix():p.read_bytes()
                              for p in base.rglob("*") if p.is_file()},contents)
            self.assertFalse((self.folder/"escape").exists())
            self.assertEqual(self.job("catalog_zip",path=str(item))["catalog_files"],2)

    def test_grouped_queue_is_atomic_and_stoppable(self):
        import library_v2
        request=uid()
        # Block the claimant until the queue is cancelled. No network request.
        with self.app.control,patch.object(library_v2.sources,"frozen_source",side_effect=AssertionError()):
            ids=self.app.queue_sources(self.key,["pubchem","ecotox"],request)
            self.assertEqual(self.app.queue_sources(self.key,["pubchem","ecotox"],request),ids)
            self.assertEqual([self.app.store.get("job",k)["kind"] for k in ids],["audit","ecotox","pubchem"])
            with self.assertRaises(Fault):
                self.app.queue_sources(self.key,["pathways","pubchem"],uid())
            self.assertEqual(self.app.store.jobs(self.key)["total"],3)
            self.assertEqual(self.app.cancel_batch(self.key,request),3)
            self.assertEqual([self.app.store.get("job",k)["status"] for k in ids],["cancelled"]*3)
            self.assertEqual(self.app.cancel_batch(self.key,request),0)
            with self.assertRaises(Fault):
                self.app.queue_sources(self.key,["archive"],uid())

    def test_standalone_browser_manifest_without_owner(self):
        import media_v2,public_current_base as browser
        src=self.folder/"offline"
        src.mkdir()
        data=b"only synthetic bytes"
        buf=BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("example.txt",data)
        archive=buf.getvalue()
        digest=lambda b:hashlib.sha256(b).hexdigest()
        name="fixture.zip"
        obj=dict(name=name,bytes=len(archive),sha256=digest(archive))
        row=dict(path="data/example.txt",bytes=len(data),sha256=digest(data),
                 route=dict(kind="zip-member",object_name=name,object_sha256=obj["sha256"],
                            object_bytes=len(archive),member_name="example.txt"))
        doc=dict(schema="fish-base-exact-restore-v1",revision="synthetic",objects=[obj],files=[row])
        raw=json.dumps(doc).encode()
        def installed(ctx):
            from assets_v2 import generation
            path=ctx.root/"public-base-data/data/example.txt"
            self.assertEqual(path.read_bytes(),data)
            return generation(ctx,"base",{path:digest(data)},count=1,label="fixture")
        params=dict(path=str(src),owner="")
        with patch.object(browser,"RELEASE_BYTES",len(raw)),patch.object(browser,"RELEASE_SHA",digest(raw)),\
             patch.object(browser,"BUNDLE_LIMIT",64),patch.object(media_v2,"FRAGMENT_BYTES",64),\
             patch.object(media_v2,"base",installed),patch.object(media_v2,"check_room"),patch("full_recovery.space"):
            (src/browser.RELEASE).write_bytes(b"!"*len(raw))
            with self.assertRaises(Fault) as mismatch:
                media_v2.inspect_media(self.app,self.key,params)
            self.assertEqual(mismatch.exception.code,"hash_mismatch")
            (src/browser.RELEASE).unlink()
            def browser_bundle(count,broken=False):
                pieces=[archive[i:i+64] for i in range(0,len(archive),64)]
                with zipfile.ZipFile(src/"dataverse_files.zip","w") as z:
                    z.writestr(browser.RELEASE,raw)
                    for idx,chunk in enumerate(pieces[:count]):
                        if idx==0 and broken:
                            chunk=b"!"*len(chunk)
                        z.writestr(f"{name}.part-{idx+1:04d}-of-{len(pieces):04d}.bin",chunk)
            browser_bundle(1)
            info=media_v2.inspect_media(self.app,self.key,params)
            self.assertTrue(info["standalone"] and info["missing"])
            self.assertEqual(info["batches"],[])
            browser_bundle(80,True)
            import public_base_media as reader
            plan=media_v2.prepare(self.app,self.key,params)
            with tempfile.TemporaryDirectory(dir=self.folder) as td,self.assertRaises(ValueError):
                with reader.archive_path(plan[5][name],plan[4]["objects"][name],Path(td),lambda:None):
                    self.fail("corrupt archive was accepted")
            browser_bundle(80)
            self.assertEqual(media_v2.inspect_media(self.app,self.key,params)["ready"],1)
            self.job("base_media",**params)
            self.assertEqual(media_v2.inspect_media(self.app,self.key,dict(path="",owner=""))["restored"],1)
            self.assertTrue((src/"dataverse_files.zip").exists())

    def test_history_is_not_silently_truncated(self):
        import gzip
        from queries_v2 import match_names
        store=self.app.store
        def install(number):
            path=self.folder/f"synonyms-{number}.gz"
            path.write_bytes(gzip.compress(f"{number}\tArchived name\n".encode()))
            self.job("names_local",path=str(path))
            return store.current(self.key,"names")
        earliest=install(101)
        with store.connection(write=True) as con:
            con.execute("UPDATE generation SET checked=checked-60000 WHERE id=?",(earliest["id"],))
            for n in range(261):
                store._activate(con,self.key,dict(component="names",revision=f"{n:064x}",
                    receipt=dict(label=f"Revision {n:03}",count=1)),"fixture")
        newest=install(202)
        page=store.version_page(self.key)
        self.assertEqual(page["total"],263)
        all_ids=[r["revision"] for n in range(0,263,25) for r in store.version_page(self.key,n)["items"]]
        self.assertEqual(len(set(all_ids)),263)
        self.assertTrue(page["items"][0]["active"])
        hit=self.app.state(history=dict(component="names",term="revision 000"))["history"]
        self.assertEqual(hit["items"][0]["revision"],"0"*64)
        self.assertEqual(store.version_page(self.key,term="0"*64)["total"],1)
        self.assertEqual(store.version_page(self.key,component="base")["total"],0)
        last=store.version_page(self.key,999)
        self.assertEqual(last["offset"],250)
        self.assertEqual(last["items"][-1]["id"],earliest["id"])
        self.job("rollback",generation=last["items"][-1]["id"],expected=newest["id"])
        switched=Snapshot(self.app,self.key)
        self.assertEqual(switched.ids["names"],earliest["id"])
        self.assertEqual(int(match_names(switched.pins["names"],"Archived name",5,0)[0][0]["cid"]),101)
        self.assertEqual(store.version_page(self.key)["items"][0]["id"],earliest["id"])
        with self.assertRaises(Fault):
            store.version_page(self.key,component="unknown")
        with self.assertRaises(Fault):
            self.app.state(history={"limit":99999})

    def test_base_media(self):
        import media_v2,public_current_base as browser
        source=self.folder/"input"
        source.mkdir()
        owner=self.folder/"fixture/software/app"
        owner.mkdir(parents=True)
        data=b"data-only synthetic row"
        raw=dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
        doc=dict(schema="fish-full-recovery-manifest-v1",scope="example",
                 files=[dict(raw,path="data/example.txt",route={"object":"part.bin"})],
                 objects={"part.bin":dict(raw,kind="file")})
        key=hashlib.sha256(b"ok").hexdigest()
        paths={"public-base-recovery.json":doc,
               "public-base-parts.json":dict(archives=[],manifest_sha256=key),
               "dataverse-files.json":{"part.bin":1,browser.RELEASE:2}}
        pins={}
        for name,value in paths.items():
            body=json.dumps(value).encode()
            (owner/name).write_bytes(body)
            pins[name]=hashlib.sha256(body).hexdigest()
        params=dict(path=str(source),owner=str(owner.parents[1]))
        def installed(ctx):
            from assets_v2 import generation
            path=ctx.root/"public-base-data/data/example.txt"
            self.assertEqual(path.read_bytes(),data)
            return generation(ctx,"base",{path:raw["sha256"]},count=1,label="Synthetic data")
        with patch.object(browser,"RELEASE_BYTES",2),patch.object(browser,"RELEASE_SHA",key),\
             patch.object(media_v2,"PINS",pins),patch.object(media_v2,"base",installed),\
             patch.object(media_v2,"check_room"),patch("full_recovery.space"):
            info=media_v2.inspect_media(self.app,self.key,params)
            self.assertEqual(len(info["missing"]),2)
            self.assertEqual(info["batches"][0]["ids"],[2,1])
            (source/browser.RELEASE).write_bytes(b"ok")
            (source/"part.bin").write_bytes(data)
            self.assertEqual(media_v2.inspect_media(self.app,self.key,params)["ready"],1)
            self.job("base_media",**params)
            self.assertEqual(media_v2.inspect_media(self.app,self.key,params)["restored"],1)
            self.assertEqual((source/"part.bin").read_bytes(),data)
            # A different manifest selects the historical edition. The public
            # download IDs must not even be offered for a missing private part.
            other=self.folder/"historical"
            other.mkdir()
            (other/browser.RELEASE).write_bytes(b"old")
            (owner/media_v2.HISTORIC).write_bytes((owner/"public-base-recovery.json").read_bytes())
            pins[media_v2.HISTORIC]=pins["public-base-recovery.json"]
            params["path"]=str(other)
            def previous(ctx):
                from assets_v2 import generation
                path=ctx.root/"base-data/data/example.txt"
                self.assertEqual(path.read_bytes(),data)
                return generation(ctx,"base",{path:raw["sha256"]},count=1,label="Old data")
            with patch.object(media_v2,"HISTORIC_RELEASE",hashlib.sha256(b"old").hexdigest()),\
                 patch.object(media_v2,"base",previous):
                info=media_v2.inspect_media(self.app,self.key,params)
                self.assertTrue(info["historical"])
                self.assertEqual(info["missing"],["part.bin"])
                self.assertEqual(info["batches"],[])
                (other/"part.bin").write_bytes(data)
                self.job("base_media",**params)
                self.assertEqual(media_v2.inspect_media(self.app,self.key,params)["restored"],1)
                self.assertEqual((other/browser.RELEASE).read_bytes(),b"old")

    def test_extraction(self):
        from openpyxl import Workbook
        from pypdf import PdfWriter
        book=Workbook()
        sheet=book.active
        sheet.title="原文"
        sheet.append(["heading",123,"=B1+2"])
        data=BytesIO()
        book.save(data)
        line=next(segments(data.getvalue(),"xlsx",lambda:None))
        self.assertEqual(line[1],"原文 · 第 1 行")
        self.assertIn("C1 =B1+2",line[2])
        self.assertIn("未保存",line[2])
        pdf=PdfWriter()
        pdf.add_blank_page(width=220,height=240)
        pdfdata=BytesIO()
        pdf.write(pdfdata)
        self.assertEqual(list(segments(pdfdata.getvalue(),"pdf",lambda:None)),[])
        self.assertIn("B",next(segments(b"A\tB","tsv",lambda:None))[2])
        self.assertEqual(next(segments(b"<script>ignore</script><p>OK</p>","html",lambda:None))[2],"OK")

    def test_local_semantic_index(self):
        src=self.folder/"private.txt"
        src.write_bytes(b"Other\nMatch")
        self.job("personal_import",paths=[str(src)])
        params=dict(port=8778,model="fixture",local_consent=True)
        def fake(port,model,terms):
            return [[1.,0.] if term=="Match" else [0.,1.] for term in terms]
        with patch("semantic_v2.embeddings",side_effect=fake):
            generation=self.app.store.current(self.key,"personal")["id"]
            self.job("personal_embed",**params,generation=generation)
            cur=self.app.store.current(self.key,"personal")
            args=dict(params,term="Match",semantic=True,generation=cur["id"])
            hit=search(self.app,self.key,args)["rows"][0]
            self.assertEqual(hit["ordinal"],2)
            self.assertEqual(hit["similarity"],1)
            with self.assertRaises(Fault):
                search(self.app,self.key,dict(args,local_consent=False))
            with self.assertRaises(Fault):
                search(self.app,self.key,dict(args,model="changed"))
        self.assertEqual({t["name"] for t in Snapshot(self.app,self.key).info()["tables"]},{"documents","passages"})
