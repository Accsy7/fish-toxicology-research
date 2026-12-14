"""Check all nested manifests against a tiny synthetic parent, never a real distribution."""
import gzip
import io
import json
import os
import tempfile
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import build


def parent(documents=None):
    front = ('<style>dialog.wl-dialog{}</style></head><script>'
             'function libraryDependencyMessage(errors) {}'
             'function LTPCreateClient(options={}) {}</script>')
    app = {build.SERVER:b'class Handler:\n    def xlsx(self,a): pass\n    def sql(self,a): pass\n',
           build.FRONT:front.encode(),'public-base-network.json':b'{"templates":[]}',
           'preserved.py':b'# retained\n'}
    if documents is not None:
        app['sources/material_catalog.json']=build.encoded({'objects':documents})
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
        self.assertIn(b"jobs.create(a,'xlsx',direct=True)",app[build.SERVER])
        self.assertEqual(app[build.FRONT].count(b'function fishReadback('),1)
        self.assertEqual(app[build.FRONT].count(b'function FishReadbackPanel('),1)
        self.assertFalse(any(k.startswith('recipient-materials/') for k in app))

    def test_private_build_is_complete_and_rejects_same_size_substitution(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP')) as d:
            base=Path(d)
            files={}
            objects=[]
            with ZipFile(base/'source.zip','w') as source:
                for i in range(66):
                    name=f'example-{i:02d}'
                    body=name.encode()
                    row=dict(id=name,kind='pdf' if i<47 else 'html' if i<64 else 'xml',**build.stamp(body))
                    if i<58:
                        (base/name).write_bytes(body)
                        files[row['sha256']]=(base/name,None)
                    else:
                        source.writestr(name,body)
                        files[row['sha256']]=(base/'source.zip',name)
                    objects.append(row)
            with ZipFile(parent(objects)) as archive:
                changes=build.assemble(archive,b'MZexample',files)
                release=json.loads(changes[build.RELEASE])
                self.assertTrue(release['personal_data_included'])
                self.assertFalse(release['publication_authorized'])
                self.assertEqual(release['personal_document_count'],66)
                rows=[r for r in release['software_files'] if 'recipient-materials/' in r['path']]
                self.assertEqual(len(rows),66)
                self.assertEqual({r['sha256'] for r in rows},set(files))
                self.assertNotIn(str(base).encode(),changes[build.RELEASE])
                (base/'example-00').write_bytes(b'example-01')
                with self.assertRaisesRegex(ValueError,'does not match'):
                    build.assemble(archive,b'MZexample',files)

    def test_private_input_is_explicit_and_pinned(self):
        with self.assertRaises(ValueError):
            build.document_payload({'objects':[]},{})
        with self.assertRaises(ValueError):
            build.frontend('incompatible shell')
        for name in ('../payload','A:/absolute','a//b','a/../b','\\unc','a/./payload'):
            with self.assertRaises(ValueError):
                build.member_name(name)
