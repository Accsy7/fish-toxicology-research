"""Isolated worker for a single version of a downloaded public component."""
from pathlib import Path
import subprocess
import sys

from data_preparation import _safe

APP = Path(__file__).resolve().parents[1]


def execute(script, arguments, log, cancel):
    script=Path(_safe(script,False))
    if script.parent!=APP/'components' or script.name not in ("current_sdf_worker.py","current_bioassay_worker.py"):
        raise ValueError("Unknown reader worker")
    with _safe(log).open('xb') as stream:
        worker=subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(script),*map(str,arguments)],
                                stdout=stream,stderr=stream,stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            while worker.poll() is None:
                cancel()
                try:
                    worker.wait(.25)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait()
    return worker.returncode


def brief(log):
    with _safe(log,False).open('rb') as stream:
        stream.seek(max(0,log.stat().st_size-8192))
        lines=stream.read(8192).decode('utf8','replace').strip().splitlines()
        reason=next((line for line in reversed(lines) if 'Error:' in line or 'Exception:' in line),None)
        return (reason or (lines[-1] if lines else "worker exited without details"))[:650]
