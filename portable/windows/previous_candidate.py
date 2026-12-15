"""Obtain the exact rc.4 installer previously checked on hosted Windows, never a floating latest build."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import subprocess
import zipfile

if (os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true"
        or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"):
    raise SystemExit("Only for a hosted Windows runner")

REPO="Accsy7/fish-toxicology-research"
ARTIFACT="16849816294"
ZIP_SHA="2d8d028d4a5ad87c0c37385b7919fb26127ddb329f0530b83a3eaced3517d232"
FILE_SHA="d011884997d28874fd675fe7290e67a6df6763facbd66f97740df97bd271ae6e"
NAME="FishToxicology-Setup-2.0.0-rc.4-x64.exe"


def obtain():
    if os.environ["GITHUB_REPOSITORY"].casefold()!=REPO.casefold():
        return False
    try:
        result=subprocess.run(["gh","api","repos/"+REPO+"/actions/artifacts/"+ARTIFACT+"/zip"],
                              capture_output=True,timeout=75)
    except (OSError,subprocess.TimeoutExpired):
        return False
    if result.returncode:
        return False
    if hashlib.sha256(result.stdout).hexdigest()!=ZIP_SHA:
        raise SystemExit("Previous artifact digest changed")
    with zipfile.ZipFile(BytesIO(result.stdout)) as z:
        if z.namelist()!=[NAME]:
            raise SystemExit("Unexpected prior artifact contents")
        data=z.read(NAME)
    if hashlib.sha256(data).hexdigest()!=FILE_SHA:
        raise SystemExit("Previous installer digest changed")
    directory=Path(os.environ["RUNNER_TEMP"])/"previous/dist"
    directory.mkdir(parents=True)
    with (directory/NAME).open("xb") as out:
        out.write(data)
    print("PRIOR_VERIFIED_INSTALLER",NAME,FILE_SHA)
    return True


if __name__=="__main__" and not obtain():
    # A retained Actions artifact expires. The immutable source checkout is used afterwards.
    print("Original candidate unavailable, using pinned rc.4 source instead.")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf8") as output:
        print("rebuild=true",file=output)
