"""Exercise all shipped component parsers and readers with tiny synthetic inputs.

Use the *installed* embedded runtime on a disposable Windows VM. The mock layer
replaces the internet, not the file transfer, worker, SQL or application code.
"""
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

if os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted" or os.environ.get("FISH_ISOLATED_LIBRARY_QA")!="1":
    raise SystemExit("Disposable hosted test only")
APP=Path(sys.executable).parents[3]
sys.path.insert(0,str(APP))

import assets_v2 as assets
import current_pathways as pathways
import current_synonyms as syn
import public_ecotox as eco
from components import current_pubchem_sdf as sdf, current_bioassay as bio
from diagnostics import Fault
from library_v2 import LibraryService, LEAF
from queries_v2 import Queries
from store_v2 import uid, pack

MEASUREMENTS={}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def gz(text):
    return gzip.compress(text.encode(),mtime=0)


class MockSource:
    def __init__(self):
        self.data={}
        self.calls=0

    def open(self,url,headers,cancel):
        cancel()
        self.calls+=1
        body=self.data[url]
        start,stop=map(int,re.findall("[0-9]+",headers["Range"]))
        stop=min(stop,len(body)-1)
        reply=io.BytesIO(body[start:stop+1])
        reply.status=206
        reply.headers={"Content-Range":f"bytes {start}-{stop}/{len(body)}","ETag":'"sample"',
                       "Content-Length":str(stop-start+1)}
        return reply

    def close(self,reply):
        reply.close()


class Adapters(unittest.TestCase):
    timeout=85

    def setUp(self):
        t=tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"])
        self.addCleanup(t.cleanup)
        self.top=Path(t.name)
        self.app=LibraryService(self.top/"profile")
        self.addCleanup(self.app.close)
        self.web=self.app.web=MockSource()
        self.folder=self.top/"本机资料"
        self.folder.mkdir()
        self.key=self.app.connect("new",str(self.folder))["library"]
        self.root=self.folder/LEAF
        self.reader=Queries(self.app)

    def wait(self,job,status="complete"):
        until=time.monotonic()+self.timeout
        while time.monotonic()<until:
            info=self.app.store.get("job",job)
            if info["status"] not in ("queued","running","cancelling"):
                self.assertEqual(info["status"],status,info.get("error"))
                return info
            time.sleep(.1)
        self.fail(self.app.failure or "Worker did not finish")

    def build(self,kind,mod,plan):
        with patch.object(mod,"inspect",return_value=plan):
            self.wait(self.app.enqueue(self.key,kind,{},uid()))
            n=self.web.calls
            self.assertGreater(n,0)
            self.wait(self.app.enqueue(self.key,kind,{},uid()))
            self.assertEqual(self.web.calls,n,"Same generation downloaded a second time")
            if kind=="pubchem":
                estimate=dict(estimated_bytes=sum(map(len,self.web.data.values())),files=len(plan["entries"]),
                              listing_id=plan["listing_id"],index_workspace=64*1024**2)
                with patch.object(sdf,"preview",return_value=estimate):
                    quote=self.app.estimate(self.key,kind)
            else:
                quote=self.app.estimate(self.key,kind)
            self.assertEqual(quote["transfer_bytes"],0,kind)
            self.assertEqual(quote["budget"],0)
            self.assertEqual(quote["index_workspace"],0)
            self.assertEqual(quote["reusable_bytes"],quote["bytes"])
            args={k:quote[k] for k in ("source_version","reuse_generation")}
            self.wait(self.app.enqueue(self.key,kind,args,uid()))
            self.assertEqual(self.web.calls,n,"Local verification consulted a download URL")

    def query(self,kind,term):
        return self.reader.query(self.key,dict(kind=kind,term=term))["rows"]

    def fresh_profile(self):
        self.app.close()
        moved=self.top/"another-PC"
        self.root.rename(moved)
        self.root=moved
        self.app=LibraryService(self.top/"other-profile")
        self.addCleanup(self.app.close)
        result=self.app.connect("attach",str(moved))
        self.key=result["library"]
        self.wait(result["job"])
        self.reader=Queries(self.app)

    def export_and_restore(self):
        # Exercise the entire installed queue and read the restored version
        # from a second library, never the previous profile's source paths.
        import restore_v2
        from catalogue_v2 import Snapshot
        snap=Snapshot(self.app,self.key)
        expected={k:sorted(pin.data["files"].values()) for k,pin in snap.pins.items()}
        tables=sorted((t["component"],t["name"]) for t in snap.discover().values())
        task=dict(format="zip",scope="all",query={},tables=[],token=snap.token)
        with patch.object(restore_v2,"BASE_SHA",assets.BASE_SHA):
            saved=json.loads(self.wait(self.app.enqueue(self.key,"export_library",task,uid()))["receipt"])
        path=snap.root/".fish-v2"/"exports"/saved["file"]
        self.assertEqual(sha(path.read_bytes()),saved["sha256"])
        self.key=self.app.connect("new",str(self.folder))["library"]
        with patch.object(restore_v2,"BASE_SHA",assets.BASE_SHA):
            preview=restore_v2.plan(self.app,self.key,dict(path=str(path)))
            args=dict(path=str(path),sha256=saved["sha256"],token=preview["token"])
            self.wait(self.app.enqueue(self.key,"restore_library",args,uid()))
        restored=Snapshot(self.app,self.key)
        self.assertNotEqual(restored.root,snap.root)
        self.assertEqual({k:sorted(pin.data["files"].values()) for k,pin in restored.pins.items()},expected)
        self.assertEqual(tables,sorted((t["component"],t["name"]) for t in restored.discover().values()))
        for component,rel,_ in restored.files():
            self.assertTrue(restored.path(component,rel).is_relative_to(restored.root/".fish-v2"/"restored"))
        self.root=restored.root
        print("RESTORE_READBACK",",".join(sorted(expected)),len(tables))

    def test_pubchem_workspace_covers_two_largest_concurrent_builders(self):
        mib=1024**2
        listing={str(i):["time",size,"time","32"] for i,size in enumerate(["2M","900M","1.2G","64M"])}
        with patch.object(sdf,"_listing",return_value=listing):
            preview=sdf.preview()
        self.assertEqual(preview["estimated_bytes"],966*mib+int(1.2*1024*mib))
        self.assertEqual(preview["index_workspace"],4*(901*mib+sdf._upper_bytes("1.2G")))
        self.assertGreater(sdf._upper_bytes("1.2G"),int(1.2*1024*mib))
        self.assertEqual(sdf._upper_bytes("500"),500)
        self.assertEqual(sdf._upper_bytes("2.0G"),sdf.MAX_SHARD)
        self.assertEqual(sdf._index_space(1024),64*mib)
        for value in (None,0,-1,True,sdf.MAX_SHARD*8+1):
            with patch.object(sdf,"preview",return_value=dict(preview,index_workspace=value)),self.assertRaises(Fault):
                self.app.estimate(self.key,"pubchem")

    def test_estimation_is_explicit_and_does_not_create_jobs_or_downloads(self):
        gib=1024**3
        cases=[
            ("pubchem",sdf,"preview",dict(estimated_bytes=9*gib,files=12,listing_id="a"*64,index_workspace=8*gib),32*gib),
            ("names_online",syn,"inspect",dict(bytes=3*gib,files=1,md5="b"*32),36*gib),
            ("bioassay",bio,"inspect",dict(bytes=2*gib,files=3,snapshot_id="c"*64),27*gib),
            ("pathways",pathways,"inspect",dict(estimated_bytes=3*1024**2,files=3,snapshot_id="d"*64),16*gib),
            ("ecotox",eco,"inspect",dict(estimated_bytes=gib,name="ecotox_ascii_01_01_2025.zip",validator='"demo"'),25*gib)]
        initial=list(self.root.rglob("*"))
        for kind,mod,method,estimate,budget in cases:
            with patch.object(mod,method,return_value=estimate) as endpoints:
                item=self.app.estimate(self.key,kind)
                endpoints.assert_called_once()
                self.assertEqual(item["budget"],budget)
                self.assertEqual(item["indexes_extra"],kind=="pubchem")
                self.assertEqual(item["index_workspace"],8*gib if kind=="pubchem" else 0)
                self.assertGreater(item["free"],0)
                self.assertRegex(item["source_version"],r"^[0-9a-f]{64}$")
                self.assertEqual(item["transfer_bytes"],item["bytes"])
                self.assertEqual(item["reusable_bytes"],0)
                self.assertEqual(item["reserve"],15*gib)
            for bad in [dict(estimated_bytes=gib,files=3),dict(estimate,estimated_bytes=0),dict(estimate,files=-1)]:
                with patch.object(mod,method,return_value=bad), self.assertRaises(Fault) as err:
                    self.app.estimate(self.key,kind)
                self.assertEqual(err.exception.code,"source_invalid")
        self.assertFalse(self.web.calls)
        self.assertEqual(self.app.state()["jobs"]["total"],0)
        self.assertEqual(list(self.root.rglob("*")),initial)
        with self.assertRaises(Fault):
            self.app.estimate(self.key,"archive")

    def seed_ecotox(self):
        name="ecotox_ascii_01_01_2025.zip"
        values=dict(species_number="2",ecotox_group="Fish",latin_name="Species Test",chemical_name="Fixture",
                    test_id="42",test_cas="101",cas_number="101",result_id="23",reference_number="3")
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,"w") as z:
            for table,filename,key in eco.TABLES:
                columns=[key,*sorted(eco.REQUIRED[table])]
                if table=="chemical":
                    columns.append("dtxsid")
                body="|".join(columns)+"\n"+"|".join(values.get(col,"test") for col in columns)+"\n"
                z.writestr(name[:-4]+"/"+filename,body)
        self.web.data[eco.INDEX+name]=payload.getvalue()
        plan=dict(name=name,date="2025-01-01",url=eco.INDEX+name,estimated_bytes=len(payload.getvalue()),
                  etag='"sample"',validator='"sample"',last_modified="")
        self.build("ecotox",eco,plan)
        return name,payload,values

    def test_ecotox(self):
        name,payload,values=self.seed_ecotox()
        before=self.web.calls
        original=self.top/name
        original.write_bytes(payload.getvalue())
        bad=dict(path=str(original),sha256="0"*64)
        self.wait(self.app.enqueue(self.key,"ecotox_local",bad,uid()),"failed")
        self.assertEqual(self.query("ecotox","Fixture")[0]["species"],values["latin_name"])
        self.wait(self.app.enqueue(self.key,"ecotox_local",dict(path=str(original),sha256=sha(payload.getvalue())),uid()))
        self.assertEqual(self.web.calls,before)
        self.assertEqual(original.read_bytes(),payload.getvalue())
        self.assertEqual(self.query("ecotox","Fixture")[0]["species"],values["latin_name"])
        self.fresh_profile()
        self.assertEqual(self.query("ecotox","Fixture")[0]["species"],values["latin_name"])
        self.export_and_restore()
        self.assertEqual(self.query("ecotox","Fixture")[0]["species"],values["latin_name"])

    def seed_pubchem(self):
        body=gz("4539\nFixture\nM  END\n> <PUBCHEM_COMPOUND_CID>\n4539\n\n"
                "> <PUBCHEM_IUPAC_NAME>\nTest name\n\n> <PUBCHEM_MOLECULAR_FORMULA>\nC2H4\n\n$$$$\n")
        name="Compound_000000001_000500000.sdf.gz"
        self.web.data[sdf.BASE+name]=body
        entries=[dict(name=name,md5=hashlib.md5(body).hexdigest())]
        self.build("pubchem",sdf,dict(entries=entries,snapshot_id=sdf._identity(entries),
                                     listing_id=sdf._identity({name:len(body)})))
        return body

    def test_pubchem_projections_and_seek(self):
        body=self.seed_pubchem()
        self.assertEqual(self.query("pubchem","4539")[0]["formula"],"C2H4")
        key=self.app.store.current(self.key,"pubchem")["id"]
        rec=self.reader.sdf(self.key,dict(term="4539",generation=key))
        self.assertEqual(rec,gzip.decompress(body))
        self.fresh_profile()
        self.assertEqual(self.query("pubchem","4539")[0]["formula"],"C2H4")
        self.export_and_restore()
        self.assertEqual(self.query("pubchem","4539")[0]["formula"],"C2H4")
        k=self.app.store.current(self.key,"pubchem")["id"]
        self.assertEqual(self.reader.sdf(self.key,dict(term="4539",generation=k)),rec)

    def test_malformed_shard_does_not_publish_or_hide_worker_message(self):
        filename="Compound_000000001_000000050.sdf.gz"
        body=gz("12\nFixture\nM  END\n> <PUBCHEM_COMPOUND_CID>\n12\n\n"+"$"*2+"\n")
        self.web.data[sdf.BASE+filename]=body
        entries=[dict(name=filename,md5=hashlib.md5(body).hexdigest())]
        with patch.object(sdf,"inspect",return_value=dict(entries=entries,snapshot_id=sdf._identity(entries))):
            job=self.wait(self.app.enqueue(self.key,"pubchem",{},uid()),"failed")
        self.assertIn("SDF 原始记录结尾",json.loads(job["error"])["detail"])
        self.assertIsNone(self.app.store.current(self.key,"pubchem"))
        self.assertEqual(next(self.root.rglob("*.sdf.gz")).read_bytes(),body)

    def test_incremental_snapshot_only_fetches_changed_shards_and_rolls_back(self):
        def update(label):
            entries=[]
            for cid,name in [(12,"constant"),(62,label)]:
                first,last=((1,50) if cid==12 else (51,100))
                filename=f"Compound_{first:09}_{last:09}.sdf.gz"
                raw=gz(f"{cid}\nFixture\nM  END\n> <PUBCHEM_COMPOUND_CID>\n{cid}\n\n"
                       f"> <PUBCHEM_IUPAC_NAME>\n{name}\n\n"+"$"*4+"\n")
                self.web.data[sdf.BASE+filename]=raw
                entries.append(dict(name=filename,md5=hashlib.md5(raw).hexdigest()))
            plan=dict(entries=entries,snapshot_id=sdf._identity(entries),listing_id=sdf._identity({"demo":label}))
            self.build("pubchem",sdf,plan)
            return self.app.store.current(self.key,"pubchem")
        a=update("old")
        initial=self.web.calls
        self.assertEqual(initial,2)
        self.assertEqual(self.query("pubchem","62")[0]["name"],"old")
        b=update("new")
        requests=self.web.calls
        physical=len(list(self.root.rglob("*.sdf.gz")))
        versions=len({a["id"],b["id"]})
        self.assertEqual(requests,3)
        self.assertEqual(physical,3)
        self.assertEqual(versions,2)
        self.assertEqual(len(b["receipt"]["origins"]),1)
        self.assertEqual(self.query("pubchem","62")[0]["name"],"new")
        first=self.query("pubchem","12")[0]
        self.assertEqual(first["name"],"constant")
        self.assertNotEqual(first["snapshot"],first["stored_snapshot"])
        for old,new in ((a,b),(b,a)):
            self.wait(self.app.enqueue(self.key,"rollback",dict(generation=old["id"],expected=new["id"]),uid()))
            self.assertEqual(self.query("pubchem","62")[0]["name"],"old" if old==a else "new")
        self.fresh_profile()
        self.assertEqual(self.query("pubchem","12")[0]["name"],"constant")
        self.assertEqual(self.query("pubchem","62")[0]["name"],"new")
        self.export_and_restore()
        self.assertEqual(self.query("pubchem","12")[0]["name"],"constant")
        self.assertEqual(self.query("pubchem","62")[0]["name"],"new")
        MEASUREMENTS["shards"]=dict(initial=initial,changed=requests-initial,requests=requests,
                                     physical_files=physical,versions=versions)
        print("SHARD_METRICS",json.dumps(MEASUREMENTS["shards"]))

    def seed_bioassay(self):
        def table(header,values):
            return gz("\t".join(header)+"\n"+"\t".join(values.get(x,"sample") for x in header)+"\n")
        values={"CID":"4539","AID":"8","BioAssay Types":"In vitro"}
        entries=[]
        for name,data in zip(sdf.BIO_NAMES,[table(bio.ACTIVITY_FIELDS,values),table(bio.ASSAY_FIELDS,values),
                                           gz("BioAssay AID\n12\n")]):
            self.web.data[sdf.BIO_BASE+name]=data
            entries.append(dict(name=name,md5=hashlib.md5(data).hexdigest(),bytes=len(data)))
        self.build("bioassay",bio,dict(entries=entries,bytes=sum(r["bytes"] for r in entries),
                                      snapshot_id=sdf._identity(entries)))

    def test_bioassay(self):
        self.seed_bioassay()
        self.assertEqual(self.query("cid","4539")[0]["AID"],"8")
        self.assertEqual(self.query("aid","8")[0]["CID"],"4539")
        self.fresh_profile()
        self.assertEqual(self.query("cid","4539")[0]["AID"],"8")
        self.export_and_restore()
        self.assertEqual(self.query("cid","4539")[0]["AID"],"8")
        self.assertEqual(self.query("aid","8")[0]["CID"],"4539")

    def seed_pathways(self):
        ann="\t".join(["X","T","ABC","enables","GO:0000001","X:1","IEA","","F","Example","","protein",
                       "taxon:7955","20250101","X","",""])
        data={"directory":("ReactomePathways.txt",b"R-DRE-1\tOne\tDanio rerio\nR-DRE-2\tTwo\tDanio rerio\n"),
              "hierarchy":("ReactomePathwaysRelation.txt",b"R-DRE-1\tR-DRE-2\n"),
              "goa":("",gz("!gaf-version: 2.2\n"+ann+"\n"))}
        inputs={}
        for key,(name,body) in data.items():
            url=pathways.GO_URL if key=="goa" else "https://download.reactome.org/97/"+name
            self.web.data[url]=body
            inputs[key]=dict(url=url,bytes=len(body),etag='"sample"',modified=None)
        plan=dict(release="97",inputs=inputs,snapshot_id=assets.signature(inputs),
                  estimated_bytes=sum(v["bytes"] for v in inputs.values()),files=len(inputs))
        self.build("pathways",pathways,plan)

    def test_pathways_and_goa(self):
        self.seed_pathways()
        self.assertEqual(self.query("reactome","One")[0]["pathway_id"],"R-DRE-1")
        self.assertEqual(self.query("hierarchy","R-DRE-1")[0]["child_id"],"R-DRE-2")
        self.assertEqual(self.query("goa","ABC")[0]["go_id"],"GO:0000001")
        self.fresh_profile()
        self.assertEqual(self.query("goa","ABC")[0]["go_id"],"GO:0000001")
        self.export_and_restore()
        self.assertEqual(self.query("reactome","One")[0]["pathway_id"],"R-DRE-1")
        self.assertEqual(self.query("goa","ABC")[0]["go_id"],"GO:0000001")

    def seed_names(self,extra=0):
        # One synthetic row per bucket and a known key for a read-back query.
        by_bucket={}
        n=0
        while len(by_bucket)<256:
            value="fixture"+str(n)
            by_bucket[hashlib.md5(value.encode()).hexdigest()[:2]]=value
            n+=1
        body=gz("4539\tNorfloxacin\n"+"".join("1\t"+v+"\n" for v in by_bucket.values())
                +"".join(f"{i+10000}\tgenerated-{i:07d}\n" for i in range(extra)))
        self.web.data[sdf.SYNONYM_URL]=body
        self.build("names_online",syn,dict(bytes=len(body),md5=hashlib.md5(body).hexdigest()))

    def test_public_names(self):
        self.seed_names()
        self.assertEqual(self.query("names","Norfloxacin")[0]["cid"],4539)
        self.fresh_profile()
        self.assertEqual(self.query("names","Norfloxacin")[0]["cid"],4539)
        self.export_and_restore()
        self.assertEqual(self.query("names","Norfloxacin")[0]["cid"],4539)

    def test_generated_names_cache_readback_and_scale(self):
        # Generated rows only. This is a bounded baseline for future changes.
        size=250000
        source=self.top/"generated.gz"
        with gzip.open(source,"wt",encoding="utf8",compresslevel=1) as f:
            for n in range(1,size+1):
                f.write(f"{n}\tItem{n}\n")
        start=time.perf_counter()
        self.wait(self.app.enqueue(self.key,"names_local",dict(path=str(source)),uid()))
        built=round(time.perf_counter()-start,3)
        args=dict(kind="names",term="ITEM213467")
        before=self.reader.query(self.key,args)
        after=self.reader.query(self.key,args)
        self.assertEqual(before["rows"][0]["cid"],213467)
        self.assertEqual(before["rows"],after["rows"])
        self.assertFalse(before["cached"])
        self.assertTrue(after["cached"])
        self.reader.reset()
        self.assertFalse(self.reader.query(self.key,args)["cached"])
        MEASUREMENTS["names"]=dict(rows=size,build_seconds=built,first_ms=before["elapsed_ms"],
                                    repeat_ms=after["elapsed_ms"])
        print("NAMES_METRICS",json.dumps(MEASUREMENTS["names"]),flush=True)

    def test_private_checklists_without_private_inputs(self):
        owner=self.top/"legacy"
        kit=owner/"software/app"
        (kit/"sources").mkdir(parents=True)
        (kit/"recipient-materials").mkdir()
        docs=[]
        for i in range(66):
            name="test-"+str(i)
            data=b"%PDF-1.7\n"+name.encode()
            (kit/"recipient-materials"/name).write_bytes(data)
            docs.append(dict(kind="pdf",id=name,filename=name+".pdf",sha256=sha(data),bytes=len(data),paths=[]))
        cat=pack(dict(objects=docs)).encode()
        (kit/"sources/material_catalog.json").write_bytes(cat)
        base=self.root/"base-data/data"
        base.mkdir(parents=True)
        db=base/"fish.sqlite3"
        with contextlib.closing(sqlite3.connect(db)) as con:
            con.execute("CREATE TABLE taxa(taxon_id,ncbi_taxid,scientific_name,common_name)")
            con.execute("INSERT INTO taxa VALUES(512,1,?,?)",("Fixture species","fixture"))
            con.commit()
        entries=[]
        for i in range(400):
            p=db if not i else base/("obj-"+str(i))
            if i:
                p.write_bytes(str(i).encode())
            entries.append([None,"data/"+p.name,None,["base"],p.stat().st_size,sha(p.read_bytes())])
        manifest=gz(pack(entries))
        (kit/"reader-files.json.gz").write_bytes(manifest)
        with patch.multiple(assets,BASE_SIZE=db.stat().st_size,BASE_SHA=sha(db.read_bytes()),
                            BASE_LIST=sha(manifest),DOC_LIST=sha(cat)):
            stored=self.root/".fish-v2/catalog/sources"
            stored.mkdir(parents=True,exist_ok=True)
            (stored/"material_catalog.json").write_bytes(cat)
            materials=self.root/"materials"
            materials.mkdir()
            (materials/"test-0").write_bytes((kit/"recipient-materials/test-0").read_bytes())
            self.wait(self.app.enqueue(self.key,"audit",{},uid()))
            self.assertIsNone(self.app.store.current(self.key,"documents"),"a checklist is not approval")
            result=self.app.connect("attach",str(self.root),str(owner))
            self.wait(result["job"])
            self.assertEqual(self.app.store.current(self.key,"base")["receipt"]["count"],400)
            self.assertEqual(self.query("species","Fixture species")[0]["taxon_id"],512)
            self.assertIsNone(self.app.store.current(self.key,"documents"))
            self.wait(self.app.enqueue(self.key,"documents",{},uid()))
            self.assertEqual(self.reader.document(self.key,"test-3"),b"%PDF-1.7\ntest-3")
            self.assertEqual(len(self.app.state()["documents"]),66)
            self.assertFalse(self.web.calls)
            self.assertNotIn("test-",str(self.app.summary()))
            self.assertTrue((kit/"recipient-materials/test-3").is_file())
            owner.rename(self.top/"previous-unavailable")
            self.fresh_profile()
            self.assertEqual(self.app.store.current(self.key,"base")["receipt"]["count"],400)
            self.assertEqual(self.reader.document(self.key,"test-3"),b"%PDF-1.7\ntest-3")
            self.export_and_restore()
            self.assertEqual(self.query("species","Fixture species")[0]["taxon_id"],512)
            self.assertEqual(self.reader.document(self.key,"test-3"),b"%PDF-1.7\ntest-3")


if __name__=="__main__":
    result=unittest.main(verbosity=2,exit=False).result
    if not result.wasSuccessful() or result.skipped or result.expectedFailures or set(MEASUREMENTS)!={"names","shards"}:
        raise SystemExit("Incomplete component checks")
    with (Path(os.environ["RUNNER_TEMP"])/"component-results.json").open("x",encoding="utf8") as output:
        json.dump(dict(tests=result.testsRun,**MEASUREMENTS),output,allow_nan=False)
