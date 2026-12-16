"""Anonymous visitor readback on a disposable Actions runner. Never run a downloaded file."""
import hashlib
import io
import json
import os
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path

if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
    raise SystemExit("Requires GitHub-hosted Actions")

TAG = "v2.0.0-rc.7"
COMMIT = "60f0a0560d2caa91b3b8ea3e0093213d392b3a3a"
RUN = "49745748224"
ROOT = "https://github.com/Accsy7/fish-toxicology-research/releases/"
FILES = {
    "FishToxicology-Guide-2.0.0-rc.7.pdf": "43ba8af032343128370db3a614f05d883974c8b2d874f8199b51902f39f9aecb",
    "FishToxicology-Setup-2.0.0-rc.7-x64.exe": "c4ef14cc9a92ad7636cda342937ba342b3dc8a32c61a85785cbb4e9598c0ba1d",
    "FishToxicology-Verification-2.0.0-rc.7.zip": "36103455daef8c795d266deef6060bd7bf94b616f14be8185ab09a1e72db8e2a",
    "SHA256SUMS-2.0.0-rc.7.txt": "4ee64c81c5be90d3e998f508fce6cd291dfae06429812d65ec62667d43fe3eda"
}
TEMP = Path(os.environ["RUNNER_TEMP"])


def download(url, limit):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=75) as response:
                payload = response.read(limit + 1)
                if response.status != 200 or not 0 < len(payload) <= limit:
                    raise ValueError("Unexpected response size or status")
                return payload
        except (OSError, HTTPException):
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def main():
    release = json.loads((TEMP / "published.json").read_bytes())
    assert release["tag_name"] == TAG and not release["draft"]
    assert release["target_commitish"] == COMMIT
    assets = {a["name"]: a for a in release["assets"]}
    assert assets.keys() == FILES.keys()
    page = ROOT + "tag/" + TAG
    assert TAG.encode() in download(page, 4 * 1024**2)
    details = {}
    records = []
    for name, expected in FILES.items():
        a = assets[name]
        url = ROOT + "download/" + TAG + "/" + name
        assert a["browser_download_url"] == url and url in release["body"]
        assert a["digest"] == "sha256:" + expected and 0 < a["size"] < 32 * 1024**2
        body = download(url, a["size"])
        assert len(body) == a["size"] and hashlib.sha256(body).hexdigest() == expected
        if not name.endswith(".exe"):
            details[name] = body
        else:
            assert expected in release["body"]
        records.append(dict(name=name, size=a["size"], sha256=expected, url=url, http=200))
        print("PUBLIC_DOWNLOAD_OK", name, a["size"], expected, flush=True)
    sums = details["SHA256SUMS-2.0.0-rc.7.txt"].decode("utf-8").splitlines()
    assert sorted(sums) == sorted(h + "  " + n for n, h in FILES.items() if not n.endswith(".txt"))
    with zipfile.ZipFile(io.BytesIO(details["FishToxicology-Verification-2.0.0-rc.7.zip"])) as z:
        manifest = json.loads(z.read("candidate.json"))
        assert manifest["source"] == COMMIT and manifest["run"] == RUN
        assert manifest["version"] == TAG[1:] and manifest["publisher_streams_checked"]
        attestation = z.read("attestation-url.txt").decode().strip()
        assert attestation == "https://github.com/Accsy7/fish-toxicology-research/attestations/82096907" and attestation in release["body"]
        for name, value in manifest["records"].items():
            assert hashlib.sha256(z.read("records/" + name)).hexdigest() == value
        for name in FILES:
            if name.endswith((".pdf", ".exe")):
                assert FILES[name] == manifest["sha256"][name]
        desktop = json.loads(z.read("records/desktop.json"))
        for local, source in [("network", "network"), ("search", "catalog-search")]:
            image = Path("docs/assets/desktop-" + local + ".png").read_bytes()
            assert hashlib.sha256(image).hexdigest() == desktop["screenshots"][source + ".png"]
    receipt = dict(tag=TAG, commit=COMMIT, source_run=RUN, page=page, anonymous=True,
                   page_http=200, attestation=attestation, files=records, screenshots_bound=True,
                   run=os.environ["GITHUB_RUN_ID"], utc=datetime.now(timezone.utc).isoformat())
    print("PUBLIC_DESKTOP_RELEASE", json.dumps(receipt), flush=True)
    (TEMP / "public-desktop-release.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
