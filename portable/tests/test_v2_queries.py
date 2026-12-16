"""End-to-end checks of the versioned query layer, cache and actual output bytes."""
import json
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"desktop"),str(ROOT/"app")]
from diagnostics import Fault
from library_v2 import LibraryService
from queries_v2 import Queries, readback
from store_v2 import uid


class QueryAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP"))
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.app=LibraryService(cls.root/"profile")
        cls.addClassCleanup(cls.app.close)
        sample=cls.app.connect("example")
        cls.key=sample["library"]
        limit=time.monotonic()+45
        while time.monotonic()<limit:
            row=cls.app.store.get("job",sample["job"])
            if row["status"]=="complete":
                break
            if row["error"]:
                raise AssertionError(row)
            time.sleep(.05)
        cls.reader=Queries(cls.app)

    def test_acceptance(self):
        result=self.reader.acceptance(self.key)
        self.assertTrue(result["passed"],result)
        self.assertTrue(result["example"])
        self.assertFalse(result["full_library_accepted"])

    def test_page_exports_and_no_formula_execution(self):
        page=dict(kind="names",term="=demo")
        r=self.reader.query(self.key,page)
        self.assertEqual(r["rows"][0]["synonym"],"=demo")
        page["generation"]=r["generation"]
        for fmt in ("csv","sql","xlsx"):
            exported=readback(self.reader.export(self.key,page,fmt),fmt)
            self.assertEqual(exported[0]["synonym"],"'=demo" if fmt=="csv" else "=demo")
        self.assertFalse(list(self.app.home.glob(".export-*")))

    def test_cached_pages_cannot_cross_versions(self):
        args=dict(kind="species",term="Oryzias",limit=1)
        self.reader.reset()
        first=self.reader.query(self.key,args)
        second=self.reader.query(self.key,args)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(first["rows"],second["rows"])
        self.assertNotEqual(first["rows"],self.reader.query(self.key,dict(args,offset=1))["rows"])
        self.assertTrue(first["has_more"])
        with self.assertRaises(Fault):
            self.reader.export(self.key,dict(args,generation=uid()),"xlsx")
        t0=time.perf_counter()
        for _ in range(30):
            self.reader.query(self.key,args)
        print("QUERY_METRICS",json.dumps(dict(cached_reads=30,elapsed_ms=round((time.perf_counter()-t0)*1000,2))))

    def test_hit_is_independent_and_does_not_read_a_second_full_receipt(self):
        from unittest.mock import patch
        self.reader.reset()
        args=dict(kind="species",term="Oryzias",limit=1)
        first=self.reader.query(self.key,args)
        fields=list(first["rows"][0])
        name=first["rows"][0]["scientific_name"]
        first["rows"][0]["scientific_name"]="modified after the query"
        store=self.app.store
        with patch.object(store,"connection",wraps=store.connection) as opened, \
             patch.object(store,"selected_binding",wraps=store.selected_binding) as checked:
            cached=self.reader.query(self.key,args)
            self.assertTrue(cached["cached"])
            self.assertEqual(cached["rows"][0]["scientific_name"],name)
            self.assertEqual(list(cached["rows"][0]),fields)
            self.assertEqual(opened.call_count,2)
            self.assertEqual([c.kwargs.get("metadata",True) for c in checked.call_args_list],[True,False])
            cached["rows"].clear()
        self.assertTrue(self.reader.query(self.key,args)["rows"])

    def test_recheck_volume_identity_after_rendering_an_export(self):
        from unittest.mock import patch
        from queries_v2 import PageWriter
        args=dict(kind="species",term="Oryzias",limit=1)
        page=self.reader.query(self.key,args)
        tag=self.root/"profile/sample/FishToxicology-Library/.fish-v2/library.json"
        original=tag.read_bytes()
        render=PageWriter.render
        def replace_after_render(writer,fmt):
            content=render(writer,fmt)
            tag.write_text(json.dumps(dict(format=1,id=uid())),"utf8")
            return content
        try:
            with patch.object(PageWriter,"render",replace_after_render),self.assertRaises(Fault) as conflict:
                self.reader.export(self.key,dict(args,generation=page["generation"]),"csv")
            self.assertEqual(conflict.exception.code,"version_conflict")
            self.assertFalse(list(self.app.home.glob(".export-*")))
        finally:
            tag.write_bytes(original)
        self.assertEqual(page["rows"],self.reader.query(self.key,args)["rows"])

    def test_workbook_shows_original_columns_and_no_active_formulas(self):
        from openpyxl import load_workbook
        for kind,term,expected in [("species","Oryzias",["taxon_id","scientific_name"]),
                                   ("names","=demo",["cid","synonym"])]:
            args=dict(kind=kind,term=term)
            result=self.reader.query(self.key,args)
            data=self.reader.export(self.key,dict(args,generation=result["generation"]),"xlsx")
            book=load_workbook(io.BytesIO(data),read_only=True)
            try:
                cols,row,*_=list(book.active.rows)
                header=[col.value for col in cols]
                for field in expected:
                    cell=row[header.index(field)]
                    self.assertEqual(cell.value,result["rows"][0][field])
                    self.assertNotEqual(cell.data_type,"f")
                self.assertTrue(row[header.index("_example")].value)
            finally:
                book.close()

    def test_tamper_invalidates_cache(self):
        args=dict(kind="species",term="Oryzias")
        self.reader.query(self.key,args)
        current=self.app.store.current(self.key,"base")
        db=self.root/"profile/sample/FishToxicology-Library"/current["receipt"]["database"]
        raw=db.read_bytes()
        try:
            db.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
            with self.assertRaises(Fault):
                self.reader.query(self.key,args)
            with self.assertRaises(Fault):
                self.reader.query(self.key,args)
        finally:
            db.write_bytes(raw)
