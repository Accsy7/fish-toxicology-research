"""Operate only interactive candidates on disposable hosted Windows workers."""
import os
from pathlib import Path
import subprocess

HERE=Path(__file__).resolve().parent


def wizard(mode,*arguments):
    if (os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true"
            or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"):
        raise SystemExit("Only for a hosted Windows runner")
    runner=Path(os.environ["RUNNER_TEMP"])
    harness=runner/"DialogChecks.exe"
    if not harness.is_file():
        csc=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([csc,"/nologo","/platform:anycpu","/codepage:65001","/reference:System.Drawing.dll",
                        "/out:"+str(harness),HERE/"DialogChecks.cs"],check=True)
    process=subprocess.Popen(list(arguments))
    try:
        subprocess.run([harness,mode,str(process.pid)],check=True,timeout=170)
        assert process.wait(timeout=25)==0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
