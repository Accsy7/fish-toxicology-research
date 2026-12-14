"""Check all nested manifests against a tiny synthetic parent, never a real distribution."""
import gzip
import io
import json
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import build


def parent():
    front = ('<style>dialog.wl-dialog{}</style></head><script>'
             'function libraryDependencyMessage(errors) {}'
             'function LTPCreateClient(options={}) {}</script>')
    app = {build.SERVER:b'class Handler:\n    def xlsx(self,a): pass\n    def sql(self,a): pass\n',
           build.FRONT:front.encode(),'public-base-network.json':b'{"templates":[]}',
           'preserved.py':b'# retained\n'}
    catalog = {'files':[dict(path=p,mode='copy-software-control',**build.stamp(b)) for p,b in app.items()],
               'plan':{'software_files':len(app),'software_bytes':sum(map(len,app.values()))}}
    app[build.CATALOG] = gzip.compress(build.encoded(catalog))
    app[build.SEAL] = build.encoded(build.reseal([],app))
    app[build.PORTABLE] = build.encoded({'files':build.reseal([],app)})
    files = {build.APP+k:v for k,v in app.items()}
    files[build.RELEASE] = build.encoded({'software_files':build.reseal([],files)})
    stream = io.BytesIO()
    with ZipFile(stream,'w') as archive:
        for key,value in files.items():
            archive.writestr(build.TOP+key,value)
    return stream


class Assembly(unittest.TestCase):
    def test_overlay_seals_and_launch_inputs(self):
        result=io.BytesIO()
        with ZipFile(parent()) as archive:
            changes=build.assemble(archive,b'MZexample')
            build.write_archive(archive,result,changes)
        with ZipFile(result) as archive:
            files={p.removeprefix(build.TOP):archive.read(p) for p in archive.namelist()}
        manifest=json.loads(files.pop(build.RELEASE))
        self.assertFalse(manifest['B_acceptance'])
        self.assertFalse(manifest['publication_authorized'])
        self.assertEqual(manifest['personal_document_count'],0)

        def check(rows, data):
            self.assertEqual({r['path'] for r in rows},set(data))
            for row in rows:
                self.assertEqual(build.stamp(data[row['path']]),{k:row[k] for k in ('bytes','sha256')})
        check(manifest['software_files'],files)
        app={k.removeprefix(build.APP):v for k,v in files.items() if k.startswith(build.APP)}
        check(json.loads(app.pop(build.PORTABLE))['files'],app)
        check(json.loads(app.pop(build.SEAL)),app)
        catalog=json.loads(gzip.decompress(app.pop(build.CATALOG)))
        check(catalog['files'],app)
        self.assertEqual(catalog['plan']['software_bytes'],sum(map(len,app.values())))
        self.assertEqual(catalog['plan']['software_files'],len(app))
        self.assertEqual(app['preserved.py'],b'# retained\n')
        self.assertEqual(app[build.FRONT].decode().count('function WholeLibraryDownload()'),1)
        compile(app[build.SERVER],build.SERVER,'exec')
        self.assertIn(b'jobs.create',app[build.SERVER])
        self.assertIn(b'fishReadback()',app[build.FRONT])
        self.assertFalse(any(k.startswith('recipient-materials/') for k in app))

    def test_private_input_is_explicit_and_pinned(self):
        with self.assertRaises(ValueError):
            build.document_payload({'objects':[]},{})
        with self.assertRaises(ValueError):
            build.frontend('incompatible shell')
        for name in ('../payload','A:/absolute','a//b','a/../b','\\unc','a/./payload'):
            with self.assertRaises(ValueError):
                build.member_name(name)
