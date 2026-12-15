"""Obtain the exact rc.5 installer previously checked on hosted Windows, never a floating latest build."""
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
ARTIFACT="16912346930"
ZIP_SHA="d4eb3d38bb6013cb129cf8db6dfeed7dc8c3d11f80a8267334fa2b818024c823"
FILE_SHA="e0548043314482b428a178153b5d76257ee430eb43cc3695ce091e26bb75f9aa"
NAME="FishToxicology-Setup-2.0.0-rc.5-x64.exe"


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
    print("Original candidate unavailable, using pinned rc.5 source instead.")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf8") as output:
        print("rebuild=true",file=output)
