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

TAG = "v2.0.0-rc.9"
COMMIT = "050c5c2d2ea6a3cf11e55912e49316f9a56a3207"
RUN = "49943797772"
ROOT = "https://github.com/Accsy7/fish-toxicology-research/releases/"
FILES = {
    "FishToxicology-Guide-2.0.0-rc.9.pdf": "ccb4c136ae59e72e6a196f97a9c61c6cebfbb564e067f0ee4499f7c00365bc0f",
    "FishToxicology-Setup-2.0.0-rc.9-x64.exe": "c66f346b8929b42ea2307361025a617e446c9c2e588cf6740223b57d7f92b253",
    "FishToxicology-Verification-2.0.0-rc.9.zip": "5ecccd6a676533a1e80e8d54b27ebafecd1b1b699421bd4c9b401220b45146b4",
    "SHA256SUMS-2.0.0-rc.9.txt": "65f56c0e19efe85ac4dbb88461fb5a987fe66eff02f75e9663cc8cdbec2b47cf"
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


def verify_followup_reports(release):
    """Read the reports through the public, commit-pinned link in the release notes."""
    repo = "Accsy7/fish-toxicology-research"
    docs = "49892fee2736556974a71d270835547814643ec4"
    source = "463a347bb5e28d730f293017ca1886dd4e581e98"
    directory = "docs/verification/" + TAG
    base_url = f"https://raw.githubusercontent.com/{repo}/{docs}/{directory}/"
    assert f"https://github.com/{repo}/tree/{docs}/{directory}" in release["body"]
    assert "https://github.com/Accsy7/fish-toxicology-research/attestations/82689377" in release["body"]
    checks = ["--repo", repo, "--source-digest", source, "--source-ref", "refs/heads/fix/portable-v2",
              "--signer-workflow", repo + "/.github/workflows/published.yml", "--deny-self-hosted-runners"]
    with tempfile.TemporaryDirectory(dir=TEMP) as work:
        folder = Path(work)
        subjects = ["structures.json", "public-desktop-release.json", "SHA256SUMS.txt"]
        for name in [*subjects, "provenance.jsonl", "attestation-url.txt", "trusted-root.jsonl"]:
            (folder / name).write_bytes(download(base_url + name, 2**20))
        assert (folder / "attestation-url.txt").read_text().strip() == "https://github.com/Accsy7/fish-toxicology-research/attestations/82689377"
        bundle = ["--bundle", str(folder / "provenance.jsonl"),
                  "--custom-trusted-root", str(folder / "trusted-root.jsonl")]
        for name in subjects:
            verify = ["gh", "attestation", "verify", str(folder / name), *checks]
            subprocess.run(verify, check=True, timeout=90)
            subprocess.run([*verify, *bundle], check=True, timeout=90)
        s = json.loads((folder / subjects[0]).read_bytes())
        p = json.loads((folder / subjects[1]).read_bytes())
        assert s["version"] == TAG[1:] and p["tag"] == TAG and p["source_run"] == RUN
        assert s["release_commit"] == p["commit"] == p["tag_commit"] == COMMIT
        assert s["commit"] == source and s["run"] == p["run"] == "49983369370"
        assert p["anonymous"] and {f["name"]: f["sha256"] for f in p["files"]} == FILES
        assert s["ok"] and s["all_structures_verified"] and s["sdf_catalogue"]["directory_stable"]
        assert not s["whole_pubchem_downloaded"] and not s["private_library_accepted"]
        assert s["publisher_checksums"] == s["sdf_catalogue"]["available"] == 359
        assert s["verified_bytes"] == 117036139821 and not s["raw_bytes_retained"]
        print("PUBLIC_FOLLOWUP_VERIFIED", s["publisher_checksums"], s["verified_bytes"], "compressed SDF bytes")
        return dict(run=s["run"], source=source, archive_commit=docs, online=True, offline=True,
                    publisher_checksums=s["publisher_checksums"], verified_bytes=s["verified_bytes"])


def verify_public_instructions(details, archive):
    # File names, subject digests, archive contents and all record hashes have
    # already been checked against the pinned release. Do not execute the EXE.
    with tempfile.TemporaryDirectory(prefix="public delivery ", dir=TEMP) as work:
        base = Path(work)
        for name, payload in details.items():
            if name.endswith((".exe", ".pdf")):
                (base / name).write_bytes(payload)
        (base / "records").mkdir()
        for name in archive.namelist():
            if not name.endswith("/"):
                (base / name).write_bytes(archive.read(name))
        subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(Path(__file__).with_name("verify_evidence.ps1")),
             "-Folder", work, "-Version", TAG[1:], "-Commit", COMMIT, "-RunId", RUN, "-Public"],
            check=True, timeout=240,
        )
        print("PUBLIC_EVIDENCE_INSTRUCTIONS_VERIFIED", TAG, RUN)


def main():
    release = json.loads((TEMP / "published.json").read_bytes())
    assert release["tag_name"] == TAG and not release["draft"] and release["prerelease"]
    assert release["target_commitish"] == COMMIT
    assert release["id"] == 485868279 and release["published_at"]
    assert len(release["assets"]) == len(FILES)
    tag_ref = subprocess.check_output(["gh", "api", "repos/Accsy7/fish-toxicology-research/commits/" + TAG, "--jq", ".sha"],
                                      timeout=90, text=True).strip()
    assert tag_ref == COMMIT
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
    sums = details["SHA256SUMS-2.0.0-rc.9.txt"].decode("utf-8").splitlines()
    assert sorted(sums) == sorted(h + "  " + n for n, h in FILES.items() if not n.endswith(".txt"))
    with zipfile.ZipFile(io.BytesIO(details["FishToxicology-Verification-2.0.0-rc.9.zip"])) as z:
        provenance = verify_provenance(details, z)
        manifest = json.loads(z.read("candidate.json"))
        assert manifest["source"] == COMMIT and manifest["run"] == RUN
        assert manifest["version"] == TAG[1:] and manifest["publisher_streams_checked"]
        attestation = z.read("attestation-url.txt").decode().strip()
        assert attestation == "https://github.com/Accsy7/fish-toxicology-research/attestations/82597407" and attestation in release["body"]
        assert manifest["repository"] == "Accsy7/fish-toxicology-research"
        assert manifest["ref"] == "refs/heads/fix/portable-v2" and not manifest["private_library_accepted"]
        assert not manifest["windows_authenticode"] and not manifest["public_release"]
        expected_records = {"desktop", "endurance", "guide", "interruption", "performance", "public-desktop-release",
                            "public-source-check", "publishers", "regression", "restart", "restored", "sender",
                            "signing", "transfer", "verification"}
        assert set(manifest["records"]) == {key + ".json" for key in expected_records}
        assert set(z.namelist()) - {"records/"} == {"records/" + name for name in manifest["records"]} | {
            "attestation-url.txt", "candidate.json", "provenance.jsonl", "SHA256SUMS.txt", "trusted-root.jsonl"}
        assert len(z.infolist()) == len(set(z.namelist()))
        for name, value in manifest["records"].items():
            assert hashlib.sha256(z.read("records/" + name)).hexdigest() == value
        for name in FILES:
            if name.endswith((".pdf", ".exe")):
                assert FILES[name] == manifest["sha256"][name]
        desktop = json.loads(z.read("records/desktop.json"))
        assert desktop["setup_sha256"] == FILES["FishToxicology-Setup-2.0.0-rc.9-x64.exe"]
        assert desktop["commit"] == COMMIT and desktop["run"] == RUN
        for local, source in [("network", "network"), ("search", "catalog-search")]:
            image = Path("docs/assets/desktop-" + local + ".png").read_bytes()
            assert hashlib.sha256(image).hexdigest() == desktop["screenshots"][source + ".png"]
        verify_public_instructions(details, z)
    audit = verify_followup_reports(release)
    receipt = dict(tag=TAG, commit=COMMIT, source_run=RUN, page=page, anonymous=True,
                   followup=audit, public_instructions_verified=True,
                   page_http=200, tag_commit=tag_ref, attestation=attestation, files=records, screenshots_bound=True,
                   provenance=provenance, records_verified=len(manifest["records"]),
                   run=os.environ["GITHUB_RUN_ID"], utc=datetime.now(timezone.utc).isoformat())
    print("PUBLIC_DESKTOP_RELEASE", json.dumps(receipt), flush=True)
    (TEMP / "public-desktop-release.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
