"""Obtain the exact rc.8 installer previously checked on hosted Windows, never a floating latest build."""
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
FILE_SHA="ca2c8a06cac386f579fe8a2a8d86c15ab559a4b79f16593d37c64af2e48fe3c6"
FILE_SIZE=27840068
NAME="FishToxicology-Setup-2.0.0-rc.8-x64.exe"


def obtain():
    if os.environ["GITHUB_REPOSITORY"].casefold()!=REPO.casefold():
        return False
    url=f"https://github.com/{REPO}/releases/download/v2.0.0-rc.8/{NAME}"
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
        raise SystemExit("The published rc.8 installer is required for full qualification")
    print("Original candidate unavailable, using pinned rc.8 source instead.")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf8") as output:
        print("rebuild=true",file=output)
