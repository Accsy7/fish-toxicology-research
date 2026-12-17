"""Anonymous visitor readback on a disposable Actions runner. Never run a downloaded file."""
import hashlib
import io
import json
import os
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path

if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
    raise SystemExit("Requires GitHub-hosted Actions")

TAG = "v2.0.0-rc.8"
COMMIT = "6f51bbb0f43a34464f60073f692ea0699c76376e"
RUN = "49843507442"
ROOT = "https://github.com/Accsy7/fish-toxicology-research/releases/"
FILES = {
    "FishToxicology-Guide-2.0.0-rc.8.pdf": "a00f759bc7e7218af97bcfe158d4a99fdabfdc64682025c0193b3ed5e9ae87fb",
    "FishToxicology-Setup-2.0.0-rc.8-x64.exe": "ca2c8a06cac386f579fe8a2a8d86c15ab559a4b79f16593d37c64af2e48fe3c6",
    "FishToxicology-Verification-2.0.0-rc.8.zip": "b54adf1f179667d33faa887e8bb8419107bac81f78a80b1ac6f9f283661cf990",
    "SHA256SUMS-2.0.0-rc.8.txt": "242e8c1e91eacc5e97b41dd6bc81129f01c1fe8a84758e7b0792a363dfd5b00d"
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


def verify_provenance(details, archive):
    """Check the actual public bytes, independently of the release metadata."""
    repo = "Accsy7/fish-toxicology-research"
    flags = ["--repo", repo, "--source-digest", COMMIT,
             "--source-ref", "refs/heads/fix/portable-v2",
             "--signer-workflow", repo + "/.github/workflows/portable.yml",
             "--deny-self-hosted-runners"]
    subjects = [name for name in details if name.endswith((".exe", ".pdf"))]
    subjects.extend(["candidate.json", "SHA256SUMS.txt"])
    with tempfile.TemporaryDirectory(dir=TEMP) as work:
        base = Path(work)
        for name in ("trusted-root.jsonl", "provenance.jsonl"):
            (base / name).write_bytes(archive.read(name))
        offline = ["--bundle", str(base / "provenance.jsonl"),
                   "--custom-trusted-root", str(base / "trusted-root.jsonl")]
        for name in subjects:
            target = base / name
            target.write_bytes(details[name] if name in details else archive.read(name))
            command = ["gh", "attestation", "verify", str(target), *flags]
            subprocess.run(command + offline, check=True, timeout=90)
            for delay in (0, 3, 9):
                time.sleep(delay)
                if subprocess.run(command, timeout=90).returncode == 0:
                    break
            else:
                raise RuntimeError("Cannot verify published build provenance for " + name)
    return dict(online=subjects, offline=subjects, source=COMMIT, hosted=True)


def main():
    release = json.loads((TEMP / "published.json").read_bytes())
    assert release["tag_name"] == TAG and not release["draft"] and release["prerelease"]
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
        details[name] = body
        if name.endswith(".exe"):
            assert expected in release["body"]
        records.append(dict(name=name, size=a["size"], sha256=expected, url=url, http=200))
        print("PUBLIC_DOWNLOAD_OK", name, a["size"], expected, flush=True)
    sums = details["SHA256SUMS-2.0.0-rc.8.txt"].decode("utf-8").splitlines()
    assert sorted(sums) == sorted(h + "  " + n for n, h in FILES.items() if not n.endswith(".txt"))
    with zipfile.ZipFile(io.BytesIO(details["FishToxicology-Verification-2.0.0-rc.8.zip"])) as z:
        provenance = verify_provenance(details, z)
        manifest = json.loads(z.read("candidate.json"))
        assert manifest["source"] == COMMIT and manifest["run"] == RUN
        assert manifest["version"] == TAG[1:] and manifest["publisher_streams_checked"]
        attestation = z.read("attestation-url.txt").decode().strip()
        assert attestation == "https://github.com/Accsy7/fish-toxicology-research/attestations/82373967" and attestation in release["body"]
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
                   provenance=provenance, records_verified=len(manifest["records"]),
                   run=os.environ["GITHUB_RUN_ID"], utc=datetime.now(timezone.utc).isoformat())
    print("PUBLIC_DESKTOP_RELEASE", json.dumps(receipt), flush=True)
    (TEMP / "public-desktop-release.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
