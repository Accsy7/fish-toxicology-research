"""Black-box acceptance for the data-free source distribution."""
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1]/'synonyms.py'


class SourceDistribution(unittest.TestCase):
    def cli(self,*args,ok=True):
        result=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(SCRIPT),*map(str,args)],
                              capture_output=True,encoding='utf8',timeout=60)
        if not ok:
            self.assertNotEqual(result.returncode,0)
            return result.stderr
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def test_build_query_export_and_tamper(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP')) as d:
            source=Path(d)/'names.gz'
            index=Path(d)/'query'
            export=Path(d)/'page.csv'
            source.write_bytes(gzip.compress('123\tExample name\n555\tExample name\n1\t=TEST\n'.encode()))
            sha=hashlib.sha256(source.read_bytes()).hexdigest()
            self.cli('build',source,index,'--sha256','0'*64,ok=False)
            self.assertFalse(index.exists())
            result=self.cli('build',source,index,'--sha256',sha)
            self.assertEqual(result['rows'],3)
            self.assertEqual(result['source_sha256'],sha)
            self.cli('build',source,index,ok=False)
            results=self.cli('query',index,'EXAMPLE NAME','--limit','1','--csv',export)
            self.assertEqual(results['total_matching_derived_rows'],2)
            self.assertTrue(results['has_more'])
            missing=self.cli('query',index,'No such name')
            self.assertEqual(missing['total_matching_derived_rows'],0)
            self.assertEqual(missing['matches'],[])
            self.assertFalse(missing['has_more'])
            self.cli('query',index,'Example name','--limit','0',ok=False)
            before=export.read_bytes()
            self.cli('query',index,'Example name','--csv',export,ok=False)
            self.assertEqual(export.read_bytes(),before)
            safe=Path(d)/'formula.csv'
            self.cli('query',index,'=TEST','--csv',safe)
            with safe.open(encoding='utf-8-sig',newline='') as f:
                self.assertEqual(next(csv.DictReader(f))['synonym'],"'=TEST")
            for file in (index/'index').rglob('*.parquet'):
                file.write_bytes(b'damaged')
            self.cli('query',index,'Example name',ok=False)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),sha)
