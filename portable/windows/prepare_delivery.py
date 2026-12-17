"""Create and reopen the four download files after independent hosted verification.

The input manifest has already been attested by verify_evidence.ps1. Its record
hashes bind the reports. The public ZIP contains no program or uninstall tool.
Nothing in this module publishes a release or runs a downloaded file.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import zipfile


REPO = "Accsy7/fish-toxicology-research"
BASE = {"attestation-url.txt", "candidate.json", "provenance.jsonl", "SHA256SUMS.txt", "trusted-root.jsonl"}
REPORTS = {
    "advisories", "desktop", "desktop.cdx", "endurance", "guide", "interruption", "original-toolkit",
    "performance", "public-desktop-release", "public-source-check", "publishers", "regression",
    "restart", "restored", "sender", "signing", "toolkit", "transfer", "verification",
}


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def pack(source, target, members):
    with zipfile.ZipFile(target, "x") as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, (source / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def readback(ready, checksum, bundle, originals, members, output=None):
    expected = set(originals) | {bundle}
    require({p.name for p in ready.iterdir()} == expected | {checksum}, "unexpected download")
    require(all(p.is_file() and not p.is_symlink() for p in ready.iterdir()), "unexpected file type")
    lines = (ready / checksum).read_text("ascii").splitlines()
    require(lines == [digest(ready / name) + "  " + name for name in sorted(expected)], "download checksum")
    require(all(digest(ready / name) == sha for name, sha in originals.items()), "changed download")
    with zipfile.ZipFile(ready / bundle) as archive:
        names = archive.namelist()
        require(len(names) == len(members) and set(names) == set(members), "unexpected proof member")
        for name, sha in members.items():
            info = archive.getinfo(name)
            require(info.file_size <= 8 * 1024**2 and info.external_attr >> 16 == 0o100644, "invalid member")
            data = archive.read(info)
            require(hashlib.sha256(data).hexdigest() == sha, "changed proof member")
            if output:
                # Only fixed, allowlisted paths are ever opened for writing.
                (output / name).write_bytes(data)
    if output:
        for name in originals:
            shutil.copyfile(ready / name, output / name)


def main():
    env = os.environ
    require(os.name == "nt" and env.get("GITHUB_ACTIONS") == "true"
            and env.get("RUNNER_ENVIRONMENT") == "github-hosted" and env.get("GITHUB_REPOSITORY") == REPO,
            "disposable GitHub Windows job required")
    temp = Path(env["RUNNER_TEMP"])
    source, ready, extracted = (temp / name for name in ("independent-distribution", "ready", "public-readback"))
    doc = json.loads((source / "candidate.json").read_bytes())
    version = doc["version"]
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[0-9]+)?", version), "invalid version")
    require(doc["repository"] == REPO and doc["publisher_streams_checked"] is True
            and doc["private_library_accepted"] is False and doc["public_release"] is False
            and doc["qualification"] == "hosted-synthetic", "unexpected qualification")
    require(doc["windows_authenticode"] is True or "-rc." in version, "unsigned stable version")
    reports = set(REPORTS)
    # The archived rc.10 build predates the four source-review summaries.
    if doc["source"] != "6b268e257efb0a36264d9996c41d57707799ccb0":
        reports.update({"code-actions", "code-csharp", "code-javascript-typescript", "code-python"})
    require(set(doc["records"]) == {name + ".json" for name in reports}, "incomplete qualification")
    setup, guide = f"FishToxicology-Setup-{version}-x64.exe", f"FishToxicology-Guide-{version}.pdf"
    bundle, checksum = f"FishToxicology-Verification-{version}.zip", f"SHA256SUMS-{version}.txt"
    originals = {name: doc["sha256"][name] for name in (setup, guide)}
    members = {name: digest(source / name) for name in BASE}
    members.update({"records/" + name: sha for name, sha in doc["records"].items()})
    attestation = (source / "attestation-url.txt").read_text("utf8").strip()
    require(re.fullmatch(r"https://github\.com/" + re.escape(REPO) + r"/attestations/[1-9][0-9]*", attestation),
            "unexpected proof link")
    ready.mkdir()
    (extracted / "records").mkdir(parents=True)
    for name in originals:
        shutil.copyfile(source / name, ready / name)
    pack(source, ready / bundle, members)
    repeat = temp / "repeat-verification.zip"
    pack(source, repeat, members)
    require(digest(repeat) == digest(ready / bundle), "proof packaging was not reproducible")
    files = {name: digest(ready / name) for name in sorted({setup, guide, bundle})}
    lines = "".join(sha + "  " + name + "\n" for name, sha in files.items())
    (ready / checksum).write_bytes(lines.encode("ascii"))

    def reject(reason):
        try:
            readback(ready, checksum, bundle, originals, members)
        except ValueError as problem:
            if str(problem) != reason:
                raise
            print("DELIVERY_REJECTED", reason)
            return
        raise RuntimeError(f"Expected rejection of {reason}")

    extra = ready / "unexpected.txt"
    extra.write_bytes(b"extra")
    reject("unexpected download")
    extra.unlink()
    original = (ready / bundle).read_bytes()
    with zipfile.ZipFile(ready / bundle, "a") as altered:
        altered.writestr("unlisted.txt", b"extra")
    reject("download checksum")
    forged = lines.replace(files[bundle], digest(ready / bundle))
    (ready / checksum).write_bytes(forged.encode("ascii"))
    reject("unexpected proof member")
    (ready / bundle).write_bytes(original)
    (ready / checksum).write_bytes(lines.encode("ascii"))
    readback(ready, checksum, bundle, originals, members, extracted)

    # Kept outside the download directory. The caller uploads it only after
    # the freshly extracted public set passes the independent verifier.
    files[checksum] = digest(ready / checksum)
    summary = dict(repository=REPO, version=version, source=doc["source"], ref=doc["ref"], run=doc["run"],
                   attestation=attestation, sha256=files, proof_members=len(members), records=len(doc["records"]),
                   windows_authenticode=doc["windows_authenticode"], windows_publisher=doc.get("windows_publisher"),
                   publisher_streams_checked=True, qualification="hosted-synthetic",
                   private_library_accepted=False, public_release=False)
    (temp / "delivery-review.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf8")
    print("DELIVERY_REOPENED", version, len(files), "files,", len(members), "proof members")


if __name__ == "__main__":
    main()
