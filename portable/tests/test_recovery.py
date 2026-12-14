"""Exercise actual Windows file checks and workers, with no real library or network."""
import concurrent.futures
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from zipfile import ZipFile
from types import SimpleNamespace
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(APP))
os.environ['FISH_ISOLATED_LIBRARY_QA']='1'
import current_synonyms as syn
from components import current_pubchem_sdf as net
from data_preparation import Cancelled, TaskEngine, TaskError, ACTIVE
import library_repair as repair
import local_library_discovery as discovery
import public_current_base as base
import whole_library as host


def noop(*args):
    pass


def marked(path):
    path.mkdir(parents=True)
    discovery.save(path/'.fish-intake.json',{'schema':host.OWNER})
    return path


class Recovery(unittest.TestCase):
    def setUp(self):
        # Hosted Windows may expose an 8.3 alias in the default TEMP.
        folder = tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP'))
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)/'研究组 空格'
        self.home = self.top/'new'/'FishToxicology'
        (self.home/'user/config').mkdir(parents=True)
        (self.home/'runtime').mkdir()
        self.root = marked(self.top/'old'/'FishToxicology'/discovery.NAME)
        self.adapter = host.WholeLibrary(self.home,SimpleNamespace(context=lambda:{'revisions':{}}))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('unexpected network')))
        # Use the CI interpreter, with the production worker arguments and import isolation.
        self.enterContext(patch.object(syn,'python_executable',return_value=Path(sys.executable)))
        self.enterContext(patch.object(shutil,'disk_usage',return_value=SimpleNamespace(free=64*1024**3)))

    def test_nested_directory_prevention(self):
        for scope in ('base','whole','documents','synonyms-local','public','pubchem'):
            for parent in (self.root,self.root.parent):
                self.assertEqual(self.adapter.paths({'target':str(parent),'scope':scope})[0],self.root)
            with self.assertRaises(TaskError):
                self.adapter.paths({'target':str(self.root/'materials'),'scope':scope})

    def test_renamed_library_is_not_nested(self):
        moved=marked(self.top/'renamed')
        actual=self.adapter.paths({'scope':'base','target':str(moved)})[0]
        self.assertEqual(actual,moved)
        with self.assertRaises(TaskError):
            self.adapter.paths({'scope':'base','target':str(moved/'subdir'/discovery.NAME)})

    def test_discovery_and_explicit_choice(self):
        self.assertTrue(repair.inspect(self.adapter,{})['ready'])
        other=marked(self.top/'second'/'FishToxicology'/discovery.NAME)
        choice=repair.inspect(self.adapter,{})
        self.assertFalse(choice['ready'])
        self.assertEqual(set(choice['preview']['choices']),{str(self.root),str(other)})
        self.assertFalse(repair.inspect(self.adapter,{'target':str(self.home)})['ready'])
        self.assertTrue(repair.inspect(self.adapter,{'target':str(other)})['ready'])
        discovery.remember_choice(self.home,other)
        self.assertEqual(repair.inspect(self.adapter,{})['directories']['target'],str(other))
        other.rename(other.with_name('moved'))
        self.assertFalse(repair.inspect(self.adapter,{})['ready'])

    def test_malformed_history_cannot_cancel_unrelated_work(self):
        owner=self.root.parent
        folder=owner/'runtime/whole-library-reports'
        context={'public_source_plans':{'synonyms':{'md5':'a'*32}}}
        discovery.save(folder/'ok.json',{'target':str(self.root),'installation_context':context})
        discovery.save(folder/'bad.json',{'target':str(self.root),'installation_context':[]})
        (folder/'truncated.json').write_bytes(b'{')
        self.assertEqual(repair.prior_plans([owner], self.root),context['public_source_plans'])
        self.assertEqual(repair.prior_plans([owner], self.home),{})

    def test_changed_base_and_cache(self):
        data=self.root/'base-data/data/fish.sqlite3'
        data.parent.mkdir(parents=True)
        data.write_bytes(b'good')
        catalog={'files':[dict(path='data/fish.sqlite3',mode='explicit-readonly-material',
                               components=['base'],bytes=4,sha256=hashlib.sha256(b'good').hexdigest())]}
        discovery.remember_choice(self.home,self.root)
        def attach():
            return discovery.attach(self.home, {}, catalog, 'example')[0]
        self.assertEqual(attach(),{'data/fish.sqlite3':str(data)})
        self.assertTrue(attach())
        state=discovery.load(self.home/'runtime/library-discovery.json')
        self.assertEqual(state['verification']['reused'],1)
        data.write_bytes(b'bad!')
        self.assertFalse(attach())
        self.assertEqual(data.read_bytes(),b'bad!')

    def test_repair_uses_complete_media_first(self):
        with patch.object(repair,'verified_base',return_value=None), \
             patch.object(base,'preflight',side_effect=[{'ready':False,'known_files':1},
                                                       {'ready':True,'known_files':98}]), \
             patch.object(base,'restore_for_query',return_value=[{'binding_saved':True,'reason':'ok',
                                                                  'restart_required':True}]) as restore:
            self.assertEqual(repair.repair_base(self.home,self.root,[],noop,noop),('ok',True))
            self.assertEqual(restore.call_args.args[1],self.root.parent)
            self.assertEqual(restore.call_count,1)

    def test_bad_complete_media_does_not_mask_second_copy(self):
        with patch.object(repair,'verified_base',return_value=None), \
             patch.object(base,'preflight',return_value={'ready':True,'known_files':98}), \
             patch.object(base,'restore_for_query',side_effect=[
                 ValueError('digest mismatch'),
                 [{'binding_saved':True,'reason':'second','restart_required':True}]]) as restore:
            self.assertEqual(repair.repair_base(self.home,self.root,[],noop,noop),('second',True))
            self.assertEqual([call.args[1] for call in restore.call_args_list],[self.root,self.root.parent])

    def test_broken_browser_download_and_bad_manifest_are_isolated(self):
        source=self.top/'Downloads'
        source.mkdir()
        (source/'dataverse_files.zip').write_bytes(b'not a zip')
        (source/base.RELEASE).write_bytes(b'bad!')
        with ZipFile(source/'dataverse_files (1).zip','w') as archive:
            archive.writestr('nested/'+base.RELEASE,b'good')
            archive.writestr('nested/part.1',b'valid')
        with patch.object(base,'RELEASE_BYTES',4), \
             patch.object(base,'RELEASE_SHA',hashlib.sha256(b'good').hexdigest()):
            media=base.BrowserMedia(source,{'part.1':{'bytes':5}}, {})
            self.assertTrue(media.has_manifest)
            self.assertEqual(media.files[base.RELEASE][1],'nested/'+base.RELEASE)
            with base.open_input(media.files['part.1']) as data:
                self.assertEqual(data.read(),b'valid')

    def test_partial_media_are_accumulated(self):
        def preflight(p,**kw):
            return {'ready':False,'known_files':int(p in (self.root,self.root.parent))}
        with patch.object(repair,'verified_base',return_value=None), \
             patch.object(base,'preflight',side_effect=preflight), \
             patch.object(base,'restore_for_query',side_effect=[
                 [{'binding_saved':False,'reason':'partial'}],
                 [{'binding_saved':True,'reason':'ok'}]]) as restore:
            self.assertEqual(repair.repair_base(self.home,self.root,[],noop,noop),('ok',False))
            self.assertEqual(restore.call_count,2)

    def test_version_manifest_recovery(self):
        entries=[{'name':'Compound_000000001_000500000.sdf.gz','md5':'a'*32}]
        plan={'snapshot_id':net._identity(entries),'entries':entries}
        root=self.root/'current-pubchem-sdf'/plan['snapshot_id']
        root.mkdir(parents=True)
        part=root/'example.part'
        part.write_bytes(b'untouched')
        with patch.object(net,'inspect',return_value=plan):
            self.assertEqual(repair.sdf_plan(net,root,{},noop,noop),plan)
        mismatch=dict(plan,entries=[{'md5':'b'*32}])
        with patch.object(net,'inspect',return_value=mismatch),self.assertRaises(ValueError):
            repair.sdf_plan(net,root,{},noop,noop)
        self.assertEqual(part.read_bytes(),b'untouched')
        self.assertFalse((root/'snapshot.json').exists())

    def test_resume_unaligned_and_rollback_on_mismatch(self):
        data=bytes(range(251))*4000
        entry={'name':net.SYNONYM_NAME,'md5':hashlib.md5(data).hexdigest()}
        part=self.root/(entry['name']+'.part')
        prefix=data[:290017]
        calls=[]
        def piece(e,start,stop,modified,total,cancel):
            calls.append(start)
            return data[start:stop+1],'v1',len(data)
        with patch.object(net,'_request_piece',side_effect=piece), \
             concurrent.futures.ThreadPoolExecutor(2) as pool:
            part.write_bytes(prefix)
            with self.assertRaises(ValueError):
                net.download(dict(entry,md5='0'*32),self.root,pool,noop,noop)
            self.assertEqual(part.read_bytes(),prefix)
            output,sha=net.download(entry,self.root,pool,noop,noop)
        self.assertIn(len(prefix),calls)
        self.assertEqual(output.read_bytes(),data)
        self.assertEqual(sha,hashlib.sha256(data).hexdigest())

    def test_range_rejected_keeps_partial(self):
        part=self.root/(net.SYNONYM_NAME+'.part')
        part.write_bytes(b'saved')
        with patch.object(net,'_request_piece',side_effect=net.RangeUnavailable),self.assertRaises(ValueError):
            net.download({'name':net.SYNONYM_NAME,'md5':'a'*32},self.root,None,noop,noop)
        self.assertEqual(part.read_bytes(),b'saved')

    def make_raw(self):
        raw=gzip.compress(b'4539\tNorfloxacin\n1001\tSynthetic Example\n',mtime=0)
        version=hashlib.md5(raw).hexdigest()
        folder=self.root/repair.FOLDERS['synonyms']/version
        folder.mkdir(parents=True)
        (folder/net.SYNONYM_NAME).write_bytes(raw)
        return folder

    def test_index_restart_query_csv_no_rewrite_or_wrong_root(self):
        folder=self.make_raw()
        discovery.remember_choice(self.home,self.root)
        def install():
            return repair.repair_component('synonyms',self.root,self.home,{},noop,noop)
        install()
        bp=folder/'query/synonym-binding.json'
        before={p:p.stat().st_mtime_ns for p in folder.rglob('*') if p.is_file()}
        discovery.attach(self.home, {}, {'files':[]}, 'restart')
        self.assertEqual(discovery.selected_pin(self.home)['binding'],str(bp))
        self.assertIn('真实记录',install())
        result=syn.invoke(bp,'export',{'term':'Norfloxacin'})
        self.assertEqual(result['matches'][0]['cid'],4539)
        self.assertEqual(next(csv.DictReader(io.StringIO(result['csv'])))['cid'],'4539')
        self.assertEqual(before,{p:p.stat().st_mtime_ns for p in folder.rglob('*') if p.is_file()})
        other=marked(self.top/'other'/discovery.NAME)
        discovery.remember_choice(self.home,other)
        self.assertFalse(discovery.selected_pin(self.home))
        self.assertFalse(self.adapter.capabilities()['current_synonyms_installed'])

    def test_insufficient_space_before_index(self):
        folder=self.make_raw()
        with patch.object(shutil,'disk_usage',return_value=SimpleNamespace(free=16*1024**3)), \
             self.assertRaises(OSError):
            repair.repair_component('synonyms',self.root,self.home,{},noop,noop)
        self.assertFalse((folder/'query').exists())
        self.assertTrue((folder/net.SYNONYM_NAME).exists())

    def test_cancel_releases_lock(self):
        def stop():
            raise Cancelled()
        spec=repair.inspect(self.adapter,{})
        with self.assertRaises(Cancelled):
            repair.run(self.adapter,dict(spec,job_id='f'*32),stop,noop)
        with host.own_target(self.root,existing_only=True):
            pass

    def test_engine_isolates_failures_and_bounds_receipt(self):
        self.make_raw()
        missing=[{'id':str(i),'label':'example '+str(i)} for i in range(66)]
        def failures(*args):
            for item in missing:
                yield dict(item,status='blocked',reason='HTTP 403 '+'x'*900)
        with patch.object(host,'public_documents',return_value=missing), \
             patch.object(self.adapter,'sources',side_effect=failures), \
             patch.object(repair,'repair_base',side_effect=ValueError('missing media')), \
             TaskEngine(self.home,self.home/'runtime/engine',{'whole-library':self.adapter},
                        origin='http://127.0.0.1:8022') as engine:
            plan=engine.create_plan('whole-library',{'scope':'repair'})
            body={k:plan[k] for k in ('plan_digest','confirmation_token')}
            def start():
                return engine.execute(plan['plan_id'],body,'demo')
            job=start()['job']
            self.assertTrue(start()['reused'])
            end=time.monotonic()+60
            while job['status'] in ACTIVE and time.monotonic()<end:
                time.sleep(.2)
                job=engine.job(job['job_id'])
            self.assertEqual(job['status'],'blocked',str(job.get('error')))
            result=job['result']
            self.assertFalse(result['whole_library_ready'])
            self.assertFalse(result['b_machine_acceptance'])
            self.assertEqual(len(result['issues']),2)
            rows=discovery.load(Path(result['receipt']))['items']
            self.assertEqual(len(rows),68)
            self.assertEqual(rows[-1]['status'],'verified',str(rows[-1]))
            self.assertEqual(rows[-1]['id'],'synonyms')
            self.assertEqual(sum(r['status']=='blocked' for r in rows),67)

    def test_journal_rotates_only_completed_receipts(self):
        receipts=[]
        def complete(spec,cancel,emit):
            path=self.adapter.history/(spec['job_id']+'.json')
            discovery.save(path,dict(job_id=spec['job_id'],items=[],groups=[]))
            receipts.append(path)
            return dict(status='complete',receipt=str(path))
        with patch.object(self.adapter,'run',side_effect=complete), \
             TaskEngine(self.home,self.home/'runtime/history',{'whole-library':self.adapter},
                        origin='http://127.0.0.1:8022',max_jobs=2,max_plans=3) as engine:
            for i in range(5):
                plan=engine.create_plan('whole-library',{'scope':'repair'})
                body={k:plan[k] for k in ('plan_digest','confirmation_token')}
                job=engine.execute(plan['plan_id'],body,'request-'+str(i))['job']
                engine._threads[job['job_id']].join(8)
                self.assertEqual(engine.job(job['job_id'])['status'],'complete')
            self.assertEqual(engine.capabilities()['total_jobs'],2)
        self.assertEqual(len(receipts),5)
        for path in receipts:
            self.assertEqual(discovery.load(path)['job_id'],path.stem)

    def test_cross_library_components_are_not_advertised(self):
        other=marked(self.top/'other'/discovery.NAME)
        root=other/'current-ecotox'/('1'*64)
        discovery.save(root/'receipt.json',{'format':1})
        discovery.save(self.home/'user/config/ecotox-current-reader.json',dict(folder=str(root)))
        discovery.remember_choice(self.home,self.root)
        self.assertFalse(self.adapter.capabilities()['current_ecotox_installed'])
        discovery.remember_choice(self.home,other)
        self.assertTrue(self.adapter.capabilities()['current_ecotox_installed'])

    def test_two_valid_repair_runs_with_real_local_documents(self):
        from sources import material_sources
        catalog=[]
        bundled=self.top/'bundle'/'recipient-materials'
        bundled.mkdir(parents=True)
        for number in range(66):
            data=('synthetic record '+str(number)).encode()
            sha=hashlib.sha256(data).hexdigest()
            name='item-'+str(number)
            (bundled/name).write_bytes(data)
            catalog.append(dict(id=name,kind='html',required=True,optional=False,blocked_reason=None,
                                label=name,urls=[],filename=name+'.html',bytes=len(data),sha256=sha))
        self.make_raw()
        with patch.object(host,'APP',bundled.parent), \
             patch.object(material_sources,'catalog',return_value={'objects':catalog,'allowed_hosts':[]}), \
             patch.object(repair,'repair_base',return_value=('synthetic base',False)):
            before=None
            for digit in ('1','2'):
                spec=repair.inspect(self.adapter,{})
                result=repair.run(self.adapter,dict(spec,job_id=digit*32),noop,noop)
                rows=self.adapter.detail(digit*32)['items']
                self.assertEqual(len(rows),68,str(rows[:1]))
                self.assertEqual(result['status'],'complete',str(result['issues']))
                self.assertEqual(result['business_status'],'checked')
                self.assertFalse(result['whole_library_ready'])
                self.assertEqual(len([row for row in rows if row['group']=='sources']),66)
                files={p:p.stat().st_mtime_ns for p in (self.root/'materials').rglob('*.html')}
                self.assertEqual(len(files),66)
                if before is not None:
                    self.assertEqual(before,files)
                before=files
