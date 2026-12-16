"""End-to-end source, graph, export and isolation checks in hosted synthetic libraries."""
import csv
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import sqlite3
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
from exports_v2 import workbook,read_excel
from library_v2 import LibraryService
from network_v2 import network,atlas
from store_v2 import uid


class Workspace(unittest.TestCase):
    @classmethod
    def wait(cls, job, expect="complete"):
        limit=time.monotonic()+60
        while time.monotonic()<limit:
            row=cls.app.store.get("job",job)
            if row["status"] not in ("running","queued","cancelling"):
                if row["status"]!=expect:
                    raise AssertionError(row)
                return json.loads(row["receipt"]) if row["receipt"] else None
            time.sleep(.04)
        raise AssertionError(row)

    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        cls.addClassCleanup(tmp.cleanup)
        cls.folder=Path(tmp.name)
        cls.app=LibraryService(cls.folder/"home")
        cls.addClassCleanup(cls.app.close)
        record=cls.app.connect("example")
        cls.wait(record["job"])
        cls.key=record["library"]
        cls.snap=Snapshot(cls.app,cls.key)
        cls.info=cls.snap.info()
        cls.tables={t["name"]:t["id"] for t in cls.info["tables"] if not t.get("derived")}

    def export(self,fmt,scope="all",query=None,tables=None):
        args=dict(format=fmt,scope=scope,query=query or {},tables=tables or [],token=self.info["token"])
        receipt=self.wait(self.app.enqueue(self.key,"export_library",args,uid()))
        path=self.snap.root/".fish-v2"/"exports"/receipt["file"]
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),receipt["sha256"])
        return path,receipt

    def test_comparison(self):
        from profiles_v2 import profile,attachment
        t=self.tables["chemicals"]
        self.assertEqual(next(x for x in self.info["tables"] if x["id"]==t)["compare"],"chemical_id")
        first=profile(self.snap,dict(table=t,key="D01"))
        self.assertEqual(first["record"]["name"],"示例物质 A")
        self.assertEqual(first["families"],["Family A"])
        self.assertTrue(first["more"])
        last=profile(self.snap,dict(table=t,key="D01",offset=6))
        self.assertEqual(len(last["observations"]),2)
        self.assertFalse(last["more"])
        self.assertTrue(all(r["chemical_id"]=="D01" for r in first["observations"]+last["observations"]))
        criteria=dict(filters=[dict(field="domain",op="eq",value="properties"),dict(field="value",op="ge",value="30")])
        subset=profile(self.snap,dict(table=t,key="D01",criteria=criteria))
        self.assertEqual([r["record_id"] for r in subset["observations"]],["EX-038"])
        self.assertFalse(subset["more"])
        self.assertEqual(subset["revision"],subset["source_revision"])
        for bad in [None,dict(sql="1=1"),dict(filters=[dict(field="missing",op="eq",value="x")])]:
            with self.assertRaises(Fault):
                profile(self.snap,dict(table=t,key="D01",criteria=bad))
        self.assertFalse(profile(self.snap,dict(table=t,key="D07"))["observations"])
        with self.assertRaises(Fault):
            profile(self.snap,dict(table=t,key="D03' OR 1=1 --"))
        with self.assertRaises(Fault):
            profile(self.snap,dict(table=self.tables["taxa"],key="1"))
        with self.assertRaises(Fault):
            attachment(self.snap,dict(table=self.tables["proteins"],key="PR01"))

    def test_catalog_overview(self):
        from catalog_graph_v2 import catalog_graph
        from collections import Counter
        result=catalog_graph(self.snap,dict(op="overview"))
        self.assertEqual(result["catalogVersion"],self.snap.token)
        self.assertEqual(len(result["modules"]),12)
        self.assertTrue(result["indexed"] and result["example"])
        nodes={n["id"]:n for n in result["nodes"]}
        self.assertEqual(len(nodes),len(result["nodes"]))
        kinds=Counter(n["kind"] for n in nodes.values())
        self.assertEqual(kinds["observation"],3400)
        self.assertEqual(kinds["chemical"],1845)
        self.assertEqual(kinds["pathway"],12)
        self.assertEqual(kinds["taxa"],175)
        self.assertEqual(kinds["endpoint"],753)
        self.assertEqual(kinds["species"],185)
        self.assertGreater(len(result["edges"]),15000)
        self.assertTrue(all(e["source"] in nodes and e["target"] in nodes for e in result["edges"]))
        self.assertEqual(sum(e["relation"]=="exact-species" for e in result["edges"]),175)
        for e in result["edges"]:
            if e["relation"]=="protein-gene":
                self.assertEqual(nodes[e["source"]]["detail"]["taxon_id"],nodes[e["target"]]["detail"]["taxon_id"])
        record=nodes["observation:EX-001"]
        self.assertEqual(record["detail"]["chemical_id"],"D01")
        self.assertEqual(record["detail"]["value"],.25)
        self.assertFalse(any("prediction" in e["relation"] for e in result["edges"]))

    def test_observation_workbench(self):
        from catalog_graph_v2 import observation_graph
        def read(op,**params):
            return observation_graph(self.snap,dict(op=op,**params))
        manifest=read("manifest")
        self.assertEqual(manifest["nodeCount"],6183)
        self.assertEqual(manifest["edgeCount"],10200)
        self.assertEqual(manifest["overview"]["recordsByDomain"],
                         dict(toxicity=1800,properties=1000,environment=600))
        for key,info in manifest["buffers"].items():
            self.assertEqual(len(read("buffer",name=key)[0]),info["bytes"])
        hit=read("search",q="示例物质 A")
        self.assertTrue(hit["exact"])
        node=hit["nodes"][0]["node_id"]
        self.assertEqual(node,0)
        linked=read("neighbors",node=node)
        self.assertEqual(linked["total"],8)
        objects=read("nodes",ids=[0,linked["neighbors"][0]["node"]])["nodes"]
        self.assertEqual([r["label"] for r in objects],["示例物质 A","演示指标 1"])
        self.assertEqual(read("record",index=0)["record"]["record_id"],"EX-001")
        for op,args in [("buffer",dict(name="../graph.sqlite3")),("record",dict(index=-1)),
                        ("neighbors",dict(node=2783)),("nodes",dict(ids=[6183]))]:
            with self.assertRaises(Fault):
                read(op,**args)

    def test_catalog_search_and_expand(self):
        from catalog_graph_v2 import catalog_graph
        def get(op,**args):
            return catalog_graph(self.snap,dict(op=op,**args))
        match=get("search",kind="chemical",q="示例物质 A")
        self.assertEqual([n["key"] for n in match["matches"]],["D01"])
        self.assertEqual(get("record",id="chemical:D01")["scope"],"index")
        self.assertEqual(get("record",id="observation:EX-001")["fields"]["record_id"],"EX-001")
        self.assertEqual(get("record",id="identity:D01")["fields"]["category_id"],"Family A")
        self.assertEqual(get("record",id="observation:EX-unknown")["scope"],"node")
        relation=get("expand",id=match["matches"][0]["id"])
        self.assertEqual(len([n for n in relation["nodes"] if n["kind"]=="observation"]),8)
        self.assertFalse(relation["hasMore"])
        identity=get("expand",id="identity:D01")
        observations=[n for n in identity["nodes"] if n["kind"]=="observation"]
        self.assertEqual(len(observations),8)
        self.assertTrue(all("recordIndex" in r for r in observations))
        self.assertEqual(sum(e["target"]=="identity:D01" for e in identity["edges"]),8)
        by_source=get("expand",id="source:S01")
        self.assertTrue(any(n["kind"]=="observation" and n["key"]=="EX-001" for n in by_source["nodes"]))
        self.assertNotIn("observation:EX-004",{n["id"] for n in by_source["nodes"]})
        taxon=get("search",kind="taxa",q="Oryzias melastigma")["matches"][0]["id"]
        first=get("expand",id=taxon)
        self.assertTrue(first["hasMore"])
        second=get("expand",id=taxon,offset=first["nextOffset"])
        self.assertFalse(second["hasMore"])
        self.assertTrue(any(n["kind"]=="protein" for n in second["nodes"]))
        self.assertEqual(get("search",kind="gene",q="DEMO1")["matches"][0]["key"],"G01")
        self.assertTrue(any(e["relation"]=="pathway-gene" for e in get("expand",id="pathway:P01")["edges"]))
        self.assertEqual(get("search",kind="observation",q="EX-001")["matches"][0]["detail"]["value"],.25)
        self.assertFalse(get("search",kind="observation",q="' OR 1=1 --")["matches"])
        for args in [dict(id="unknown:1"),dict(id="taxa:"),dict(id=taxon,offset=-1)]:
            with self.assertRaises(Fault):
                get("expand",**args)

    def test_real_graph(self):
        self.assertIn("synonyms",self.tables)
        params=dict(table=self.tables["observations"],limit=2)
        graph=network(self.snap,params)
        self.assertEqual(graph["next"],2)
        self.assertGreater(len(graph["edges"]),4)
        chemical=next(n for n in graph["nodes"] if n["kind"]=="chemical")
        self.assertEqual(chemical["label"],"示例物质 A")
        self.assertTrue(any(n["label"]=="Oryzias melastigma" for n in graph["nodes"]))
        moved=network(self.snap,dict(params,limit=1,offset=1))
        filtered=network(self.snap,dict(params,filters=[dict(field="record_id",value="EX-002")]))
        self.assertEqual(moved["nodes"][0]["id"],filtered["nodes"][0]["id"])
        links=network(self.snap,dict(params,limit=30,focus=chemical["focus"]))
        self.assertTrue(any(n.get("row",{}).get("name")=="示例物质 A" for n in links["nodes"]))
        self.assertTrue(all(e["target"] in {n["id"] for n in links["nodes"]} for e in links["edges"]))
        self.assertEqual(network(self.snap,dict(params,term="not a match"))["nodes"],[])
        names=network(self.snap,dict(table=self.tables["synonyms"],term="Norfloxacin"))
        self.assertEqual(len([n for n in names["nodes"] if n["kind"]=="cid"]),1)

    def test_observation_index(self):
        import struct
        t=next(t for t in self.info["tables"] if t.get("indexed"))
        self.assertTrue(t["complete"])
        from network_v2 import atlas_labels,layout
        self.assertEqual(atlas_labels(self.snap,dict(table=t["id"],indices=[0,6]))["labels"],
                         {"0":"示例物质 A","6":"Oryzias melastigma"})
        for indices in ([0,0],[4000],[-1],None):
            with self.assertRaises(Fault):
                atlas_labels(self.snap,dict(table=t["id"],indices=indices))
        key=dict(table=t["id"],token=self.snap.token,atlas=True,focus=None)
        camera=dict(key,schema="atlas-1",k=1.25,x=.1,y=-.2,all=True,nodeSize=.8,edgeWeight=1.2,showLabels=True)
        self.assertTrue(layout(self.snap,dict(key,layout=camera))["saved"])
        self.assertAlmostEqual(layout(self.snap,key)["layout"]["k"],1.25)
        self.assertIsNone(layout(self.snap,dict(key,focus=0))["layout"])
        for invalid in (dict(camera,k=0),dict(camera,token="old"),dict(camera,x=1e10),dict(camera,all="yes")):
            with self.assertRaises(Fault):
                layout(self.snap,dict(key,layout=invalid))
        data=atlas(self.snap,dict(table=t["id"]))
        self.assertEqual(struct.unpack("<4sIII",data[:16]),(b"FTG1",2783,3400,10200))
        self.assertEqual(len(data),16+4*(2784+10200)+2783+3400)
        matches=network(self.snap,dict(table=t["id"],term="melastigma"))
        first=matches["nodes"][0]
        self.assertEqual(first["kind"],"species")
        q=dict(table=t["id"],focus=first["focus"],limit=8)
        graph=network(self.snap,q)
        self.assertEqual(graph["next"],8)
        self.assertEqual(len(graph["edges"]),24)
        self.assertEqual(len(network(self.snap,dict(q,offset=16))["edges"]),9)
        obs=network(self.snap,dict(table=t["id"],record=28))
        self.assertEqual(next(n for n in obs["nodes"] if n["kind"]=="record")["row"]["value"],28.25)
        with self.assertRaises(Fault):
            atlas(self.snap,dict(table=self.tables["taxa"]))

    def test_domain_sample_preserves_original_ranks(self):
        from catalog_graph_v2 import CatalogGraph
        domain=bytes((i*i+3*i+i//4)%4 for i in range(76921))
        counts=[domain.count(i) for i in range(4)]
        totals=[min(a,b) for a,b in zip(counts,(1800,1000,600,600))]
        seen=[0]*4
        expected=[]
        for i,d in enumerate(domain):
            seen[d]+=1
            if seen[d]*totals[d]//counts[d]!=(seen[d]-1)*totals[d]//counts[d]:
                expected.append(i)
        graph=CatalogGraph(self.snap)
        path=self.folder/"domains.u8"
        path.write_bytes(domain)
        def sql(table,query):
            return [] if "GROUP BY" in query else [{"n":len(domain)}]
        with patch.object(graph,"binary",return_value=path),patch.object(graph,"sql",side_effect=sql):
            self.assertEqual(graph.overview_ids(),expected)
            path.write_bytes(domain+b"\x04")
            with self.assertRaises(Fault):
                graph.overview_ids()

    def test_explicit_stop_is_not_a_validation_error(self):
        import portable_boot as boot
        from types import SimpleNamespace
        from threading import Event
        server=SimpleNamespace(closing=Event())
        key=dict(library=self.key,read_id="a"*32)
        def cancel_running(server,action,data,cancel):
            self.assertTrue(boot.read_request(server,"stop-read",key)["stopped"])
            cancel()
        with patch.object(boot,"api",side_effect=cancel_running):
            self.assertIs(boot.read_request(server,"browse",key),boot.STOPPED_READ)
        self.assertFalse(boot.read_request(server,"stop-read",key)["stopped"])
        for code in ("invalid_request","cancelled","version_conflict"):
            with patch.object(boot,"api",side_effect=Fault(code)),self.assertRaises(Fault) as fault:
                boot.read_request(server,"browse",key)
            self.assertEqual(fault.exception.code,code)

    def test_research_reader(self):
        from research_v2 import menus
        t=self.tables["chemicals"]
        menu=menus(self.snap,dict(table=t))
        species=next(r for r in menu["options"]["species"] if r["label"]=="Oryzias melastigma")
        self.assertEqual(species["id"],"1")
        self.assertIn("Family A",{r["label"] for r in menu["options"]["class"]})
        q=dict(table=t,with_total=True,limit=1,facets={"class":["Family A"],"species":["1"],
               "support":["pending_verification"]})
        answer=self.snap.query(q)
        self.assertEqual(answer["total"],3)
        self.assertEqual(answer["rows"][0]["chemical_id"],"D01")
        self.assertEqual(self.snap.query(dict(q,offset=1))["rows"][0]["chemical_id"],"D03")
        page=network(self.snap,dict(q,scoped=True,limit=160))
        self.assertEqual(page["count"],3)
        self.assertIsNone(page["next"])
        path,receipt=self.export("csv","filtered",q)
        self.assertEqual(receipt["rows"],3)
        text=path.read_text(encoding="utf-8-sig")
        self.assertIn("D03",text)
        self.assertNotIn("D02",text)
        for key,value in (("species",True),("class",[]),("support",{}),("other",["unknown"])):
            with self.assertRaises(Fault):
                self.snap.query(dict(table=t,facets={key:value}))
        reverse=dict(table=self.tables["observations"],facets={"class":["Family A"],"stage":"juvenile",
                     "endpoint":["演示指标 1"],"domains":["toxicity"]})
        rows=self.snap.query(reverse)["rows"]
        self.assertTrue(rows and all(r["chemical_id"] in ("D01","D03") and r["domain"]=="toxicity" for r in rows))

    def test_filters_and_inventory(self):
        q=dict(table=self.tables["observations"],filters=[dict(field="value",op="ge",value="20")],
               sort="value",desc=True,limit=4)
        data=self.snap.query(q)
        self.assertEqual([r["value"] for r in data["rows"]],[37.25,36.25,35.25,34.25])
        with self.assertRaises(Fault):
            self.snap.query(dict(q,sort="unknown"))
        with self.assertRaises(Fault):
            Snapshot(self.app,self.key,"outdated")
        listing=self.snap.inventory(dict(sort="size",desc=True,limit=2))
        self.assertEqual(listing["items"][0]["status"],"verified")
        self.assertTrue(listing["items"][0]["size"]>=listing["items"][1]["size"])

    def test_all_and_selected_rows(self):
        counts=[]
        for fmt in ("csv","sql","xlsx"):
            path,r=self.export(fmt)
            counts.append(r["rows"])
            self.assertEqual(r["tables"],len(self.tables))
            if fmt=="xlsx":
                values=list(read_excel(path))
                from openpyxl import load_workbook
                book=load_workbook(path,read_only=True)
                try:
                    self.assertEqual(len(book.sheetnames),len(self.tables))
                    sheet=next(sh for sh in book if sh.title.endswith("实验与性质"))
                    headers,first=tuple(sheet.iter_rows(max_row=2,values_only=True))
                    self.assertIsInstance(first[headers.index("value")],float)
                    self.assertEqual(first[headers.index("record_id")],"EX-001")
                    syn=next(sh for sh in book if sh.title.endswith("同义词"))
                    records=iter(syn.rows)
                    fields=[c.value for c in next(records)]
                    formula={fields[i]:c.data_type for row in records for i,c in enumerate(row) if c.value=="=demo"}
                    self.assertEqual(formula,{"synonym":"s","lookup_key":"s"})
                finally:
                    book.close()
            elif fmt=="sql":
                with sqlite3.connect(":memory:") as db:
                    db.executescript(path.read_text("utf8"))
                    values=[j[0] for j in db.execute("SELECT record_json FROM catalog_records")]
            else:
                with path.open(encoding="utf-8-sig",newline="") as src:
                    values=[j["record_json"] for j in csv.DictReader(src)]
            self.assertEqual(len(values),r["rows"])
            parsed=[json.loads(v) for v in values]
            self.assertTrue(all(v["example"] for v in parsed))
            self.assertEqual(sum(1 for v in parsed if "record_id" in v["record"]),3400)
            self.assertTrue(any(v["record"].get("synonym")=="=demo" for v in parsed))
        self.assertEqual(len(set(counts)),1)
        p,r=self.export("sql","selection",tables=[self.tables["taxa"],self.tables["synonyms"]])
        self.assertEqual(r["rows"],178)
        q=dict(table=self.tables["observations"],filters=[dict(field="domain",op="eq",value="toxicity")],limit=3,offset=3)
        self.assertEqual(self.export("csv","filtered",q)[1]["rows"],1800)
        page,info=self.export("csv","page",q)
        self.assertEqual(info["rows"],3)
        with page.open(encoding="utf-8-sig",newline="") as src:
            self.assertEqual(json.loads(next(csv.DictReader(src))["record_json"])["selection"],
                             dict(scope="page",start=4,take=3,filters=q["filters"]))
        self.assertEqual(self.export("csv","filtered",dict(q,take=4))[1]["rows"],4)

    def test_native_columns_and_safe_range(self):
        from exports_v2 import output_name
        q=dict(table=self.tables["observations"],start=3,take=7,filename="摘录.csv",sort="value",desc=True)
        path,r=self.export("csv","filtered",q)
        self.assertEqual(r["file"],"Sample-摘录.csv")
        with path.open(encoding="utf-8-sig",newline="") as src:
            data=list(csv.DictReader(src))
        self.assertEqual(len(data),7)
        self.assertEqual(data[0]["value"],"35.25")
        self.assertEqual(json.loads(data[0]["record_json"])["selection"],
                         dict(scope="filtered",sort="value",desc=True,start=3,take=7))
        self.assertEqual(data[-1]["record_id"],"EX-030")
        path2,_=self.export("csv","filtered",q)
        self.assertNotEqual(path,path2)
        self.assertEqual(path.read_bytes(),path2.read_bytes())
        for bad in ("../file","CON","lpt1.xlsx","abc:xyz",r"bad\file","...","abc."):
            with self.assertRaises(Fault):
                output_name("xlsx",dict(filename=bad),False,"abc")

    def test_official_bioassay_headers(self):
        from catalog_graph_v2 import catalog_graph
        import duckdb
        snap=Snapshot(self.app,self.key)
        snap._catalogued=True
        with tempfile.TemporaryDirectory(dir=self.folder) as td:
            samples={
                "assays":(["AID","BioAssay Name"],[("11","Sample assay"),("110","Other assay")]),
                "activities":(["AID","CID","Activity Outcome"],[("11","72","Recorded"),("11","","No CID"),("110","73","Other")]),
                "revoked":(["AID"],[("11",)]),
            }
            with duckdb.connect() as db:
                for name,(columns,rows) in samples.items():
                    db.execute("CREATE TABLE "+name+"("+",".join('"'+k+'" VARCHAR' for k in columns)+")")
                    db.executemany("INSERT INTO "+name+" VALUES ("+",".join("?" for _ in columns)+")",rows)
                    path=Path(td)/(name+".parquet")
                    db.table(name).write_parquet(str(path))
                    snap.add("bioassay",[str(path)],name,"parquet",columns,["VARCHAR"]*len(columns),[])
            with patch.object(snap,"verified_parts",side_effect=lambda table,parts:parts):
                found=catalog_graph(snap,dict(op="search",kind="assay",q="11"))["matches"]
                self.assertEqual([x["label"] for x in found],["Sample assay"])
                self.assertTrue(found[0]["detail"]["revoked"])
                self.assertEqual(catalog_graph(snap,dict(op="search",kind="assay",q="Other"))["matches"][0]["key"],"110")
                graph=catalog_graph(snap,dict(op="expand",id="assay:11"))
                self.assertIn("撤销",graph["scopeNotice"])
                self.assertEqual([n["label"] for n in graph["nodes"] if n["kind"]=="activity"],["Recorded","No CID"])
                self.assertEqual([n["key"] for n in graph["nodes"] if n["kind"]=="identity"],["PubChemCID:72"])
                self.assertEqual(len(graph["edges"]),3)

    def test_tied_sort_order_and_native_paging_match_streamed_export(self):
        from types import SimpleNamespace
        from catalogue_v2 import parquet
        from exports_v2 import records_export
        snap=Snapshot(self.app,self.key)
        snap._catalogued=True
        with tempfile.TemporaryDirectory(dir=snap.root) as scratch:
            folder=Path(scratch)
            parts=[]
            with parquet() as db:
                for shard in range(17):
                    path=folder/f"test-{shard:02}.parquet"
                    start=shard*57
                    db.sql(f"SELECT i AS serial, i % 4 AS band FROM range({start},{start+57}) t(i)").write_parquet(str(path))
                    rel=path.relative_to(snap.root).as_posix()
                    snap.pins["names"].data["files"][rel]=hashlib.sha256(path.read_bytes()).hexdigest()
                    parts.append(rel)
            snap.add("names",parts,"synthetic","parquet",["serial","band"],["BIGINT","BIGINT"],[])
            key,=snap.tables
            for label,opts in [("natural",{}),("ascending",dict(sort="band")),("descending",dict(sort="band",desc=True))]:
                expected=list(range(17*57))
                if opts:
                    expected.sort(key=lambda i:i%4,reverse=bool(opts.get("desc")))
                params=dict(table=key,**opts)
                paged=[]
                while True:
                    page=snap.query(dict(params,limit=83,offset=len(paged)))
                    paged.extend(row["serial"] for row in page["rows"])
                    if not page["more"]:
                        break
                    self.assertLess(len(paged),len(expected))
                self.assertEqual(paged,expected)
                args=dict(scope="filtered",query=params)
                ctx=SimpleNamespace(args=args,report=lambda *a,**kw:None)
                path=folder/(label+".csv")
                self.assertEqual(records_export(ctx,snap,"csv",path)["rows"],len(paged))
                with path.open(encoding="utf-8-sig",newline="") as src:
                    self.assertEqual([int(row["serial"]) for row in csv.DictReader(src)],paged)
            snap.ensure()

    def test_partition_paging(self):
        snap=Snapshot(self.app,self.key)
        original=snap.table(self.tables["synonyms"])
        first=original["paths"][0]
        with snap.stream(dict(original,paths=[first]),{},None) as rows:
            known=list(rows)
        # Each shard is a separate physical file. Other synonym buckets can
        # contain a different number of records and must not enter this count.
        from assets_v2 import relative
        pin=snap.pins[original["component"]]
        material=(snap.root/first).read_bytes()
        path=snap.root/".fish-v2"/"qa-parts"
        path.mkdir()
        copies=[]
        for i in range(70):
            p=path/f"part-{i:02d}.parquet"
            p.write_bytes(material)
            copies.append(relative(snap.root,p))
            pin.data["files"][copies[-1]]=pin.data["files"][first]
        t=dict(original,paths=copies)
        with patch.object(snap,"verified_parts",wraps=snap.verified_parts) as verify:
            with snap.stream(t,{},1) as rows:
                self.assertEqual(list(rows),known[:1])
            self.assertEqual(verify.call_count,1)
            self.assertEqual(len(verify.call_args.args[1]),1)
        with snap.stream(t,{},4,len(known)*63+1) as rows:
            self.assertEqual(list(rows),(known*70)[len(known)*63+1:len(known)*63+5])
        with snap.stream(t,dict(sort="cid",desc=True),5,2) as rows:
            self.assertEqual([r["cid"] for r in rows],[max(r["cid"] for r in known)]*5)
        with snap.stream(t,dict(filters=[dict(field="cid",op="eq",value="9000")]),5) as rows:
            self.assertEqual(list(rows),[])
        snap.ensure()

    def test_original_link_tables_and_curated_note_scope(self):
        from contextlib import closing
        from reader_links_v2 import links
        with tempfile.TemporaryDirectory(dir=self.folder) as td:
            path=Path(td)/"fixture.sqlite3"
            snap=Snapshot(self.app,self.key)
            snap._catalogued=True
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript("""
                    CREATE TABLE pathways(pathway_id TEXT PRIMARY KEY,name TEXT);
                    INSERT INTO pathways VALUES('A','Path A'),('B','Path B');
                    CREATE TABLE pathway_source_members(pathway_id TEXT,external_member_id TEXT,gene_id TEXT);
                    INSERT INTO pathway_source_members VALUES('A','1','G'),('B','1','G2'),('A','2',NULL);
                    CREATE TABLE pathway_member_links(pathway_id TEXT,external_member_id TEXT,entity_type TEXT,entity_id TEXT);
                    INSERT INTO pathway_member_links VALUES('A','1','protein','P'),('B','1','protein','Q'),('B','1','gene','P');
                    CREATE TABLE genes(gene_id TEXT PRIMARY KEY,symbol TEXT,taxon_id INTEGER);
                    INSERT INTO genes VALUES('G','Example',10);
                    CREATE TABLE proteins(protein_id TEXT PRIMARY KEY);
                    INSERT INTO proteins VALUES('P');
                    CREATE TABLE taxa(taxon_id INTEGER PRIMARY KEY,ncbi_taxid INTEGER);
                    INSERT INTO taxa VALUES(10,27);
                    CREATE TABLE assertions(entity_type TEXT,entity_id TEXT,taxon_id INTEGER,property_id TEXT);
                    INSERT INTO assertions VALUES('gene','G',27,'right'),('gene','G',10,'wrong'),('protein','G',27,'wrong');
                    CREATE TABLE chemicals(chemical_id TEXT PRIMARY KEY,name TEXT);
                    INSERT INTO chemicals VALUES('C','Sample'),('Other','Sample');
                    CREATE TABLE sample_components(sample_id TEXT,chemical_id TEXT);
                    INSERT INTO sample_components VALUES('test','C');
                    CREATE TABLE experimental_groups(sample_id TEXT,study_id TEXT);
                    INSERT INTO experimental_groups VALUES('test','linked');
                    CREATE TABLE studies(study_id TEXT,source_id TEXT);
                    INSERT INTO studies VALUES('linked','S'),('other','S');
                    CREATE TABLE evidence_notes(note_id TEXT,study_id TEXT,source_id TEXT);
                    INSERT INTO evidence_notes VALUES('N1','linked','S'),('N2','other','S'),('N3',NULL,'S'),('N4',NULL,'X');
                    CREATE TABLE mechanism_evidence(mechanism_id TEXT,chemical_id TEXT);
                    INSERT INTO mechanism_evidence VALUES('M1','C'),('M2','Other');
                    CREATE TABLE evidence_gaps(gap_id TEXT,entity_type TEXT,entity_id TEXT);
                    INSERT INTO evidence_gaps VALUES('F1','chemical','C'),('F2','gene','C');
                """)
                for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"):
                    columns=db.execute("PRAGMA table_info("+name+")").fetchall()
                    snap.add("base",[path.name],name,"sqlite",[v[1] for v in columns],[v[2] for v in columns],
                             [v[1] for v in columns if v[5]])
            ids={t["name"]:t["id"] for t in snap.tables.values()}
            def read(table,key,section,**kwargs):
                return links(snap,dict(table=ids[table],key=key,section=section,**kwargs))["rows"]
            with patch.object(snap,"path",return_value=path):
                members=read("pathways","A","members")
                self.assertEqual(members[0]["member_proteins"],["P"])
                self.assertEqual(members[0]["member_symbol"],"Example")
                self.assertEqual(members[1]["member_proteins"],[])
                self.assertEqual(read("pathways","A","members",limit=1,sort="external_member_id",desc=True),members[1:])
                for table,key in (("genes","G"),("proteins","P")):
                    self.assertEqual([x["pathway_id"] for x in read(table,key,"pathways")],["A"])
                self.assertEqual([v["property_id"] for v in read("genes","G","functions")],["right"])
                self.assertEqual({v["note_id"] for v in read("chemicals","C","notes")},{"N1","N3"})
                self.assertFalse(read("chemicals","Other","notes"))
                self.assertEqual([v["mechanism_id"] for v in read("chemicals","C","mechanisms")],["M1"])
                self.assertEqual([v["gap_id"] for v in read("chemicals","C","gaps")],["F1"])
                with self.assertRaises(Fault):
                    read("genes","G","notes")
                with self.assertRaises(Fault):
                    read("pathways","A","members",sort="unregistered")

    def test_original_split_databases_and_assets(self):
        import zlib
        from contextlib import closing
        from profiles_v2 import profile,attachment
        # The original release has separate SQLite databases for substances
        # and observations. A bare identifier can be reused across namespaces.
        with tempfile.TemporaryDirectory(dir=self.folder) as td:
            root=Path(td)
            with closing(sqlite3.connect(root/"source.sqlite3")) as db,db:
                db.executescript("""
                    CREATE TABLE chemicals(chemical_id TEXT PRIMARY KEY,preferred_name TEXT);
                    INSERT INTO chemicals VALUES('test-key','demo');
                    CREATE TABLE chemical_identifiers(chemical_id TEXT,namespace TEXT,identifier TEXT);
                    INSERT INTO chemical_identifiers VALUES('test-key','CAS','X'),('test-key','DTXSID','Z');
                    CREATE TABLE proteins(protein_id TEXT PRIMARY KEY);
                    INSERT INTO proteins VALUES('UniProt:EX');
                    CREATE TABLE bulk_headers(provider TEXT PRIMARY KEY,columns_json TEXT);
                    INSERT INTO bulk_headers VALUES ('fixture','["Sequence","Length","Organism"]');
                    CREATE TABLE molecular_records(entity_type TEXT,entity_id TEXT,external_id TEXT,row_zlib BLOB,provider TEXT);
                    CREATE TABLE pathways(pathway_id TEXT PRIMARY KEY);
                    INSERT INTO pathways VALUES('ex');
                    CREATE TABLE pathway_annotations(pathway_id TEXT,provider TEXT,reference_id TEXT);
                    INSERT INTO pathway_annotations VALUES('ex','KEGG','ex00001');
                    CREATE TABLE pathway_graphs(reference_id TEXT,xml TEXT);
                    INSERT INTO pathway_graphs VALUES('ko00001','<pathway/>');
                """)
                db.execute("INSERT INTO molecular_records VALUES ('protein','UniProt:EX','EX',?,'fixture')",
                           (zlib.compress(b"XXXXX\t5\tFixture"),))
            with closing(sqlite3.connect(root/"obs.sqlite3")) as db,db:
                db.executescript("""
                    CREATE TABLE observations(record_id TEXT PRIMARY KEY,domain TEXT,species TEXT,support_type TEXT);
                    CREATE TABLE identifiers(record_id TEXT,namespace TEXT,identifier TEXT);
                    INSERT INTO observations VALUES('R1','toxicity','S1','experimental'),('R2','environment','S2','predicted');
                    INSERT INTO identifiers VALUES('R1','CAS','X'),('R1','DTXSID','Z'),('R2','other','X');
                    ALTER TABLE observations ADD COLUMN asset_path TEXT;
                    ALTER TABLE observations ADD COLUMN provider TEXT;
                    UPDATE observations SET provider='demo';
                    UPDATE observations SET asset_path='part-a.tsv' WHERE record_id='R1';
                """)
            snap=Snapshot(self.app,self.key)
            snap._catalogued=True
            with patch.object(snap,"path",side_effect=lambda component,rel:root/rel):
                for filename in ("source.sqlite3","obs.sqlite3"):
                    with closing(sqlite3.connect(root/filename)) as db:
                        for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"):
                            fields=db.execute("PRAGMA table_info("+name+")").fetchall()
                            snap.add("base",[filename],name,"sqlite",[f[1] for f in fields],
                                     [f[2] for f in fields],[f[1] for f in fields if f[5]])
                ids={t["name"]:t["id"] for t in snap.tables.values()}
                self.assertEqual(len(snap.query(dict(table=ids["chemicals"],term="X"))["rows"]),1)
                self.assertEqual(len(snap.query(dict(table=ids["observations"],term="Z"))["rows"]),1)
                for species,count in [("S1",1),("S2",0)]:
                    q=dict(table=ids["chemicals"],facets={"species":[species]},with_total=True)
                    self.assertEqual(snap.query(q)["total"],count)
                p=profile(snap,dict(table=ids["chemicals"],key="test-key"))
                self.assertEqual([r["record_id"] for r in p["observations"]],["R1"])
                from catalog_graph_v2 import catalog_graph
                for uid,expected in (("identity:test-key","R1"),("source:file:part-a.tsv","R1"),("source:file:demo","R2")):
                    answer=catalog_graph(snap,dict(op="expand",id=uid))
                    self.assertEqual([v["key"] for v in answer["nodes"] if v["kind"]=="observation"],[expected])
                    self.assertEqual(sum(e["source"]=="observation:"+expected and e["target"]==uid
                                         for e in answer["edges"]),1)
                for domain,expected in [("toxicity",["R1"]),("environment",[])]:
                    criteria=dict(filters=[dict(field="domain",op="eq",value=domain)])
                    matched=profile(snap,dict(table=ids["chemicals"],key="test-key",criteria=criteria))
                    self.assertEqual([r["record_id"] for r in matched["observations"]],expected)
                g=network(snap,dict(table=ids["chemicals"]))
                x=next(n for n in g["nodes"] if n["label"]=="CAS X")
                more=network(snap,dict(table=ids["chemicals"],focus=x["focus"]))
                self.assertFalse(any(n.get("row",{}).get("record_id")=="R2" for n in more["nodes"]))
                self.assertEqual(attachment(snap,dict(table=ids["proteins"],key="UniProt:EX"))[0],b">EX Fixture\nXXXXX\n")
                self.assertEqual(attachment(snap,dict(table=ids["pathways"],key="ex"))[0],b"<pathway/>")

    def test_files(self):
        for fmt in ("dictionary","manifest","schema"):
            p,_=self.export(fmt)
            self.assertGreater(p.stat().st_size,110)
            if fmt=="schema":
                with sqlite3.connect(":memory:") as db:
                    db.executescript(p.read_text("utf8"))
        dbp=self.snap.pins["base"].data["database"]
        db,_=self.export("sqlite3",query=dict(path=dbp))
        self.assertEqual(db.read_bytes(),(self.snap.root/dbp).read_bytes())
        archive,_=self.export("zip")
        with zipfile.ZipFile(archive) as z:
            meta=json.loads(z.read("library-manifest.json"))
            self.assertEqual(len(meta["files"]),len(list(self.snap.files())))
            for item in meta["files"]:
                self.assertEqual(hashlib.sha256(z.read("library/"+item["path"])).hexdigest(),item["sha256"])

    def test_excel_unicode_long_rows_split_sheets(self):
        from openpyxl import load_workbook
        path=self.folder/"long.xlsx"
        line=json.dumps(dict(text="长文字𠮷\n"*15000),ensure_ascii=False)
        expected=[line,"{}",line,'{"zero":0}']
        with patch("exports_v2.MAX_EXCEL",2):
            workbook(path,[([str(i)]*9,entry) for i,entry in enumerate(expected)])
        self.assertEqual(list(read_excel(path)),expected)
        book=load_workbook(path)
        try:
            main=[s for s in book if not s.title.startswith("长记录 ")]
            detail=[s for s in book if s.title.startswith("长记录 ")]
            self.assertEqual(len(main),2)
            self.assertGreater(len(detail),1)
            self.assertEqual([s.max_row for s in main],[3,3])
            rows=[row for sheet in main for row in sheet.iter_rows(min_row=2,values_only=True)]
            self.assertEqual([r[0] for r in rows],["0","1","2","3"])
            self.assertEqual([r[-3] for r in rows],["R1","R2","R3","R4"])
            self.assertEqual({r[0] for sh in detail for r in sh.iter_rows(min_row=2,values_only=True)},{"R1","R3"})
            self.assertEqual({s.freeze_panes for s in book},{"B2"})
            self.assertTrue(main[0].column_dimensions["L"].hidden)
            self.assertFalse(detail[0].column_dimensions["D"].hidden)
            damaged=self.folder/"damaged.xlsx"
            detail[0]["A2"]="other"
            book.save(damaged)
        finally:
            book.close()
        with self.assertRaises(Fault):
            list(read_excel(damaged))

    def test_excel_old_continuations_and_visible_long_values(self):
        from openpyxl import Workbook, load_workbook
        path=self.folder/"previous.xlsx"
        book=Workbook()
        book.active.append(["id","part","record_json"])
        book.active.append(["zero","1",'{"zero":'])
        book.active.append([None,"2","0}"])
        book.active.append(["next","1","{}"])
        book.save(path)
        book.close()
        self.assertEqual(list(read_excel(path)),['{"zero":0}',"{}"])
        t={"id":"synthetic","title":"观测","columns":["record_id","明细编号","text","value"]}
        rows=[dict(record_id="same",text="🧪"*20001,value=0),dict(record_id="same",text="short",value="0")]
        original=[json.dumps(r,ensure_ascii=False) for r in rows]
        fresh=self.folder/"source.xlsx"
        workbook(fresh,[(["a","same"]+[""]*7,value,t,r) for value,r in zip(original,rows)],[t])
        self.assertEqual(list(read_excel(fresh)),original)
        book=load_workbook(fresh)
        try:
            sheet=book.worksheets[0]
            header,first,last=sheet.values
            self.assertEqual(header.count("明细编号"),1)
            self.assertIn("source_明细编号",header)
            self.assertTrue(first[2].startswith("[长记录 R1] "))
            self.assertTrue(first[2].endswith("…"))
            self.assertTrue(sheet["C2"].alignment.wrap_text)
            self.assertEqual(sheet["C2"].alignment.vertical,"bottom")
            self.assertEqual(sheet.row_dimensions[2].height,34)
            self.assertGreaterEqual(sheet.column_dimensions["C"].width,40)
            self.assertTrue(book.worksheets[1]["D2"].alignment.wrap_text)
            self.assertGreater(book.worksheets[1].row_dimensions[2].height,30)
            self.assertEqual((first[3],last[3]),(0,"0"))
            self.assertEqual((first[-3],last[-3]),("R1","R2"))
            self.assertEqual(sheet.auto_filter.ref,"A1:J3")
        finally:
            book.close()

    def test_wrong_snapshot(self):
        with self.assertRaises(Fault):
            self.app.enqueue(self.key,"export_library",dict(format="sql",scope="all",
                             query={},tables=[],token="wrong"),uid())
