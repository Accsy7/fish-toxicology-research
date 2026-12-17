"""Obtain the exact rc.10 installer previously checked on hosted Windows, never a floating latest build."""
import hashlib
from http.client import HTTPException
import os
from pathlib import Path
import time
import urllib.request

if (os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true"
        or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"):
    raise SystemExit("Only for a hosted Windows runner")

REPO="Accsy7/fish-toxicology-research"
HISTORY="2.0.0-rc.10"
PRIOR_COMMIT="6b268e257efb0a36264d9996c41d57707799ccb0"
FILE_SHA="0367ad2a2bc22f0ee46fff280fd30a7f435e0163de26efb2261b7e6656977f65"
FILE_SIZE=27852369
NAME=f"FishToxicology-Setup-{HISTORY}-x64.exe"


def obtain():
    if os.environ["GITHUB_REPOSITORY"].casefold()!=REPO.casefold():
        return False
    url=f"https://github.com/{REPO}/releases/download/v{HISTORY}/{NAME}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url,timeout=75) as response:
                data=response.read(FILE_SIZE+1)
            if len(data)!=FILE_SIZE or hashlib.sha256(data).hexdigest()!=FILE_SHA:
                raise SystemExit("Published installer digest changed")
            break
        except (OSError,HTTPException):
            if attempt==2:
                return False
            time.sleep(3*(attempt+1))
    directory=Path(os.environ["RUNNER_TEMP"])/"previous/dist"
    directory.mkdir(parents=True)
    with (directory/NAME).open("xb") as out:
        out.write(data)
    print("PRIOR_VERIFIED_INSTALLER",NAME,FILE_SHA)
    return True


if __name__=="__main__" and not obtain():
    # Ordinary checks can use a pinned rebuild when the release is unavailable.
    if os.environ.get("PRIOR_RELEASE_REQUIRED")=="1":
        raise SystemExit("The published rc.10 installer is required for full qualification")
    print("Original candidate unavailable, using pinned rc.10 source instead.")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf8") as output:
        print("rebuild=true",file=output)
