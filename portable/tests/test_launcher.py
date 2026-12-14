"""Start the actual compiled launcher against a disposable local protocol fixture."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get("GITHUB_ACTIONS")=="true"
                     and os.environ.get("FISH_ISOLATED_LIBRARY_QA")=="1", "hosted Windows only")
class Launcher(unittest.TestCase):
    def setUp(self):
        runner=Path(os.environ['RUNNER_TEMP'])
        work=tempfile.TemporaryDirectory(dir=runner)
        self.addCleanup(work.cleanup)
        self.home=Path(work.name)/"资料 迁移"/"FishToxicology"
        self.app=self.home/"software"/"app"
        self.app.mkdir(parents=True)
        self.exe=self.home/"FishToxicology.exe"
        shutil.copyfile(runner/self.exe.name,self.exe)
        self.state=self.home/'runtime/session.json'

    def stage(self):
        # A venv redirector has a different PID than the process answering HTTP.
        # Run the actual Python executable with an embedded-style search path.
        python=self.app/"software/runtime/python"
        python.mkdir(parents=True)
        base=Path(sys.base_prefix)
        stem="python%d%d"%sys.version_info[:2]
        for path in (base/'python.exe',base/(stem+'.dll'),*base.glob('vcruntime*.dll')):
            shutil.copyfile(path,python/path.name)
        (python/(stem+'._pth')).write_text('\n'.join(str(base/s) for s in ('Lib','DLLs','Lib/site-packages'))+'\n',
                                         encoding='utf8')
        shutil.copyfile(Path(__file__).with_name('fixture_service.py'),self.app/'portable_boot.py')

    def command(self,*args):
        return subprocess.run([str(self.exe),'--headless',*args],cwd=self.home,
                              capture_output=True,timeout=30)

    def test_incomplete_install_returns_failure_without_launching(self):
        self.assertEqual(self.command().returncode,2)
        status=json.loads(self.state.read_bytes())
        self.assertEqual(status['cleanup'],'complete')
        self.assertEqual(status['status'],'failed')
        self.assertFalse(status['ready'])
        self.assertFalse(status['token'])
        self.assertEqual(status['backend_pid'],0)

    def test_duplicate_launch_occupied_port_quit_and_restart(self):
        self.stage()
        self.assertEqual(self.command('--quit').returncode,3)
        runs=set()
        with socket.socket() as busy:
            busy.bind(('127.0.0.1',0))
            busy.listen()
            port=busy.getsockname()[1]
            for _ in range(2):
                owner=subprocess.Popen([str(self.exe),'--headless','--port',str(port)],cwd=self.home)
                try:
                    deadline=time.monotonic()+35
                    while time.monotonic()<deadline:
                        if owner.poll() is not None:
                            logs=self.home/'runtime/logs'
                            details=[f.read_text('utf8',errors='replace')[-900:] for f in logs.glob('backend-*.log')]
                            self.fail('launcher exited before ready '+str(owner.returncode)+' '+str(details))
                        try:
                            active=json.loads(self.state.read_bytes())
                        except (OSError,ValueError):
                            active={}
                        if active.get('ready') and active['launcher_pid']==owner.pid:
                            break
                        time.sleep(.1)
                    else:
                        self.fail('launcher did not report ready')
                    self.assertNotIn(active['run_id'],runs)
                    runs.add(active['run_id'])
                    self.assertNotEqual(active['port'],port)
                    self.assertEqual(self.command().returncode,0)
                    self.assertEqual(active['backend_pid'],json.loads(self.state.read_bytes())['backend_pid'])
                    self.assertEqual(self.command('--quit').returncode,0)
                    self.assertEqual(owner.wait(timeout=6),0)
                    final=json.loads(self.state.read_bytes())
                    self.assertEqual(final['status'],'stopped')
                    self.assertEqual(final['cleanup'],'complete')
                    self.assertFalse(final['ready'])
                    self.assertFalse(final['token'])
                    self.assertFalse(list((self.home/'runtime').glob('discovery-*.progress')))
                    for path in (self.home/'runtime/logs').glob('*'):
                        self.assertNotIn(active['token'].encode(),path.read_bytes())
                finally:
                    if owner.poll() is None:
                        owner.kill()
                        owner.wait(timeout=10)
        self.assertEqual(len(runs),2)
