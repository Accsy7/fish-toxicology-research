"""Check public, versioned distribution names against GitHub's advisory database."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlencode


def query(ecosystem, packages, category):
    endpoint = "advisories?" + urlencode({
        "ecosystem": ecosystem, "affects": ",".join(packages), "type": category, "per_page": 100,
    })
    for attempt in range(3):
        try:
            result = subprocess.run(
                ["gh", "api", "--paginate", "--slurp", endpoint],
                capture_output=True, timeout=45, check=True)
            pages = json.loads(result.stdout)
            if not pages or not all(isinstance(page, list) for page in pages):
                raise ValueError("Expected advisory pages")
            matches = {}
            for page in pages:
                for row in page:
                    if row.get("withdrawn_at"):
                        continue
                    ghsa = row["ghsa_id"]
                    if row["type"] != category or not re.fullmatch(r"GHSA-[a-z0-9-]{14}", ghsa):
                        raise ValueError("Unexpected advisory record")
                    matches[ghsa] = row["severity"]
            return matches
        except (subprocess.SubprocessError, OSError, ValueError, KeyError) as error:
            if attempt == 2:
                raise RuntimeError(f"Incomplete GitHub advisory check for {ecosystem} {category}") from error
            time.sleep(2**attempt)


def main():
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("A GitHub-hosted validation job is required")
    root = Path(os.environ["RUNNER_TEMP"]) / "manual"
    binary = (root / "desktop.cdx.json").read_bytes()
    doc = json.loads(binary)
    packages = {"pip": [], "npm": []}
    for part in doc["components"] + doc["metadata"]["tools"]["components"]:
        if part["purl"].startswith("pkg:generic/cpython@"):
            continue
        ecosystem = {"pypi": "pip", "npm": "npm"}[part["purl"].split("/")[0][4:]]
        scope = part.get("group")
        ref = (scope + "/" if scope else "") + part["name"] + "@" + part["version"]
        if not re.fullmatch(r"(?:@[a-z0-9-]+/)?[a-z0-9-]+@[0-9]+[.][0-9]+[.][0-9]+", ref):
            raise ValueError("Expected a public, pinned package name")
        packages[ecosystem].append(ref)
    if any(len(set(group)) != 6 or len(group) != 6 for group in packages.values()):
        raise ValueError("Unexpected distribution group")
    checks = []
    for ecosystem, group in packages.items():
        for category in ("reviewed", "malware"):
            matches = query(ecosystem, sorted(group), category)
            print("GITHUB_ADVISORIES", ecosystem, category, len(group), matches, flush=True)
            checks.append({"ecosystem": ecosystem, "type": category, "matches": matches})
    receipt = dict(schema=1, commit=os.environ["GITHUB_SHA"], run=os.environ["GITHUB_RUN_ID"],
                   utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   source="https://api.github.com/advisories", packages=packages, checks=checks,
                   inventory_sha256=hashlib.sha256(binary).hexdigest(),
                   scope="Direct locked wheels and npm inputs including the builder. CPython and bundled internals excluded.")
    (root / "proof" / "advisories.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", "utf8")
    if any(item["matches"] for item in checks):
        raise SystemExit("Review matching advisories before qualifying these binaries")


if __name__ == "__main__":
    main()
