"""Inventory of the upstream distributions used to build the desktop runtime."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
PYTHON_VERSION = "3.14.11"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_SHA = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
RDKIT = {
    "name": "@rdkit/rdkit", "version": "2026.9.3",
    "url": "https://registry.npmjs.org/@rdkit/rdkit/-/rdkit-2026.9.3.tgz",
    "integrity": "sha512-95tRQOv/ouVdi132vuLJGiTFhBWkfCM3bTANHWd6l7cBroilbkNfrfpaKiSMuiELy2i98TF1gRnlBTaedbXXqw==",
}
FILENAME = "desktop.cdx.json"


def build_inventory(app: Path, version: str, commit: str | None, *, inputs: Path | None = None) -> bytes:
    """Build from checked inputs, or independently reconstruct from the installed ledger."""
    licenses = app / "licenses"
    ledger = json.loads((licenses / "versions.json").read_bytes())
    if (commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit)) or not isinstance(ledger, dict):
        raise ValueError("Expected a release commit and the installed dependency ledger")
    notices = {p.name: p for p in licenses.glob("*.txt")}
    parts, tools, consumed = [], [], set()

    def notice(name):
        if name not in notices or not notices[name].stat().st_size:
            raise ValueError("Missing installed third-party notice: " + name)
        return {"name": "fish:notice:sha256", "value": name + " " + hashlib.sha256(notices[name].read_bytes()).hexdigest()}

    def add(ecosystem, name, release, source, texts, *, expected=None, integrity=None, build_only=False):
        if source not in ledger or source in consumed or not re.fullmatch("[0-9a-f]{64}", ledger[source]):
            raise ValueError("Unknown or duplicate distribution: " + source)
        digest = ledger[source]
        consumed.add(source)
        if expected and digest != expected:
            raise ValueError("Distribution does not match its lock: " + source)
        hashes = [{"alg": "SHA-256", "content": digest}]
        if integrity:
            algo, encoded = integrity.split("-", 1)
            sha512 = base64.b64decode(encoded, validate=True).hex()
            if algo != "sha512" or len(sha512) != 128:
                raise ValueError("Missing npm SHA-512")
            hashes.append({"alg": "SHA-512", "content": sha512})
        if inputs:
            archive = (inputs / source).read_bytes()
            if any(hashlib.new(h["alg"].lower().replace("-", ""), archive).hexdigest() != h["content"] for h in hashes):
                raise ValueError("Archive changed during packaging: " + source)
        if not texts and not build_only:
            raise ValueError("Missing license for " + name)
        purl = "pkg:" + ecosystem + "/" + quote(name, safe="/") + "@" + release
        props = [{"name": "fish:input", "value": source}] + [notice(n) for n in sorted(texts)]
        value = {"type": "application" if build_only or name == "cpython" else "library",
                 "bom-ref": purl, "purl": purl, "name": name, "version": release, "hashes": hashes,
                 "properties": props}
        if "/" in name:
            value["group"], value["name"] = name.split("/", 1)
        (tools if build_only else parts).append(value)

    add("generic", "cpython", PYTHON_VERSION, "python.zip", ["CPython.txt"], expected=PYTHON_SHA)
    lock = (app / "runtime-lock.txt").read_bytes()
    if (HERE / "runtime-lock.txt").read_bytes() != lock:
        raise ValueError("Runtime lock changed")
    for line in lock.decode("ascii").splitlines():
        m = re.fullmatch(r"([a-z0-9-]+)==([0-9.]+) --hash=sha256:([a-f0-9]{64})", line)
        if not m:
            raise ValueError("Incomplete Python distribution lock")
        name, release, expected = m.groups()
        module = name.replace("-", "_")
        wheel, = [s for s in ledger if s.startswith(f"{module}-{release}-") and s.endswith(".whl")]
        root = app / ("addons/originals/vendor" if name == "indexed-gzip" else "software/runtime/python/Lib/site-packages")
        metadata = (root / f"{module}-{release}.dist-info" / "METADATA").read_text("utf8").splitlines()
        if f"Version: {release}" not in metadata:
            raise ValueError("Installed wheel version mismatch: " + name)
        add("pypi", name, release, wheel, [s for s in notices if re.fullmatch(re.escape(module)+r"[0-9]+\.txt", s)],
            expected=expected)
    catalog = json.loads((HERE / "catalog-lock.json").read_bytes())
    for dep in [RDKIT, *catalog]:
        name, release = dep["name"], dep["version"]
        only = name == "@esbuild/win32-x64"
        label = "RDKit" if name == RDKIT["name"] else name
        add("npm", name, release, dep["url"].rsplit("/", 1)[1], [] if only else [label+"-"+release+".txt"],
            integrity=dep["integrity"], build_only=only)
    if consumed != set(ledger) or len(parts) != 12 or len(tools) != 1:
        raise ValueError("Review the new set of desktop distributions")
    if len({c["purl"] for c in parts+tools}) != len(ledger):
        raise ValueError("Repeated package identity")
    doc = {
        "$schema": "https://cyclonedx.org/schema/bom-1.6.schema.json",
        "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
        "metadata": {
            "component": {"type": "application", "name": "FishToxicology Desktop", "version": version},
            "tools": {"components": tools},
            "properties": [{"name": "fish:source", "value": commit or "unversioned"},
                           {"name": "fish:scope", "value": "Direct Windows runtime archives, wheels and browser inputs"},
                           notice("Feather.txt")],
        },
        "components": parts,
    }
    return (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("utf8")
