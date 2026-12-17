"""Run the software suite and original workpack cases in separate hosted processes.

Only version-controlled software, digest-pinned wheels and a synthetic SQLite
fixture are used. No project directory, database or generated workbook leaves
the runner. This is compatibility coverage, not evidence about a user's data.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
SUITES = ROOT / "maintenance"
SOURCE = ROOT / "legacy-source"
REVISION = "64892bfcd96ffd08fbd37c184ac72ad27b346117"
LEGACY = "test_bundle.py"


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", str(SOURCE), *args])


def run_cases(paths, min_cases):
    suite = unittest.TestSuite()
    for f in paths:
        spec = importlib.util.spec_from_file_location(f.stem, f)
        module = importlib.util.module_from_spec(spec)
        sys.modules[f.stem] = module
        spec.loader.exec_module(module)
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
    count = suite.countTestCases()
    require(count >= min_cases, "Incomplete test discovery")
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    require(outcome.wasSuccessful() and outcome.testsRun == count and not outcome.skipped
            and not outcome.expectedFailures, "Incomplete or skipped toolkit coverage")
    return count


def synthetic_database(path):
    # Only fields accessed by the legacy query contracts. The 102 rows are
    # simulated to exercise the original v1.5.0 pagination/count assertion.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE taxa(taxon_id INTEGER PRIMARY KEY, scientific_name TEXT, common_name TEXT, ncbi_taxid INTEGER);
            CREATE TABLE proteins(protein_id TEXT PRIMARY KEY, taxon_id INTEGER REFERENCES taxa, gene_label TEXT, name TEXT);
            CREATE TABLE chemicals(chemical_id TEXT PRIMARY KEY);
            CREATE TABLE measurements(id INTEGER PRIMARY KEY);
            CREATE TABLE sources(id INTEGER PRIMARY KEY);
            CREATE TABLE genes(id INTEGER PRIMARY KEY);
            CREATE TABLE analyses(analysis_id TEXT PRIMARY KEY, version TEXT, status TEXT, scope TEXT);
            INSERT INTO taxa VALUES(1,'Oryzias melastigma','fixture-1',30732);
            INSERT INTO taxa VALUES(2,'Synthetic negative control','fixture-2',-1);
        """)
        db.executemany("INSERT INTO proteins VALUES(?,?,?,?)",
                       [(f"TEST-{i}", 1, f"test-label-{i}", f"Synthetic entry {i}") for i in range(102)])
        db.execute("INSERT INTO proteins VALUES('control',2,'other','Excluded by the species filter')")
        db.commit()
    return digest(path.read_bytes())


def wheel_contents(work):
    # v1.5.0 registered vendor files without committing the vendor directory.
    # Verify both the downloaded wheels and each individual registered file.
    inputs = (ROOT / "portable/windows/runtime-lock.txt").read_text("utf8").splitlines()
    deps = [s for s in inputs if s.startswith(("openpyxl==", "et-xmlfile=="))]
    require(len(deps) == 2, "Excel dependency lock missing")
    lock = work / "excel-lock.txt"
    lock.write_text("\n".join(deps) + "\n", "ascii")
    subprocess.run([sys.executable, "-I", "-m", "pip", "download", "--disable-pip-version-check",
                    "--only-binary=:all:", "--no-deps", "--require-hashes",
                    "-d", str(work), "-r", str(lock)], check=True, timeout=120)
    content = {}
    for wheel in work.glob("*.whl"):
        package = wheel.name.split("-")[0]
        require(package in ("et_xmlfile", "openpyxl"), "Unknown wheel")
        with zipfile.ZipFile(wheel) as z:
            for item in z.namelist():
                if item.startswith(package + "/") and item.endswith(".py"):
                    content["vendor/python/" + item] = z.read(item)
                elif item.endswith(".dist-info/METADATA"):
                    content[f"vendor/licenses/{package}/METADATA"] = z.read(item)
    return content


def build_fixture(work, original_installer):
    require(git("rev-parse", "HEAD").decode().strip() == REVISION, "Unexpected legacy commit")
    home = work / "bundle" / "toolkit"
    home.mkdir(parents=True)
    original = git("show", "HEAD:toolkit/bundle.json")
    manifest = json.loads(original)
    require(manifest["version"] == "1.5.0" and len(manifest["files"]) == 227, "Wrong legacy manifest")
    (home / "bundle.json").write_bytes(original)
    # install_bundle.py is outside the original 227-member payload. Exercise
    # the authentic Windows installer and the current POSIX-compatible one
    # in separate jobs, with the same unmodified payload and tests.
    require("install_bundle.py" not in manifest["files"], "Installer is a registered member")
    installer = (git("show", "HEAD:toolkit/install_bundle.py") if original_installer else
                 (ROOT / "toolkit/install_bundle.py").read_bytes())
    (home / "install_bundle.py").write_bytes(installer)
    vendor = wheel_contents(work)
    normalized = 0
    for rel, expected in manifest["files"].items():
        target = (home / rel).resolve()
        require(target.is_relative_to(home) and not target.exists(), "Bad fixture member")
        data = vendor[rel] if rel.startswith("vendor/") else git("show", "HEAD:toolkit/" + rel)
        if digest(data) != expected and b"\0" not in data:
            # Some archived text files used CRLF. Accept only exact matches
            # with the unchanged SHA-256 in the published manifest.
            lf = data.replace(b"\r\n", b"\n")
            for variant in (lf, lf.replace(b"\n", b"\r\n")):
                if digest(variant) == expected:
                    data = variant
                    normalized += 1
                    break
        require(digest(data) == expected, "Legacy digest mismatch: " + rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    db = home / "synthetic.sqlite3"
    expected_db = synthetic_database(db)
    config = {"package_version": "1.5.0", "skill_version": "1.5.0", "skill": "skill/SKILL.md",
              "query_tool": "tools/research.py", "projects_dir": "projects", "database": {
                  "file": db.name, "mode": "read_only_snapshot", "version": "synthetic-compatibility",
                  "sha256": expected_db}}
    (home / "workspace.json").write_text(json.dumps(config), "utf8")
    return home, db, expected_db, {"commit": REVISION, "version": manifest["version"],
                                    "manifest_sha256": digest(original), "verified_files": len(manifest["files"]),
                                    "line_endings_restored": normalized, "installer_sha256": digest(installer),
                                    "installer_commit": REVISION if original_installer else os.environ["GITHUB_SHA"],
                                    "platform": os.environ["RUNNER_OS"]}


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "Disposable GitHub-hosted runner required")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    original = sys.argv[1:] == ["--legacy-windows"]
    if original or sys.argv[1:] == ["--legacy"]:
        require(os.environ["RUNNER_OS"] == ("Windows" if original else "Linux"), "Incorrect legacy host")
        # Use the canonical hosted work area for the original tests too.
        # On Windows, %TEMP% may be a DOS 8.3 alias while the installer
        # records the resolved path. Both tests compare the literal strings.
        tempfile.tempdir = str(temp)
        with tempfile.TemporaryDirectory(dir=temp) as d:
            work = Path(d)
            home, db, db_hash, evidence = build_fixture(work, original)
            os.environ["FISH_TEST_BUNDLE"] = str(home.parent)
            sys.path.insert(0, str(home / "vendor/python"))
            count = run_cases([SUITES / LEGACY], 13)
            require(digest(db.read_bytes()) == db_hash, "Legacy tests changed the fixture bytes")
            evidence.update(tests=count, skipped=0, synthetic=True, database_unchanged=True,
                            private_library_accepted=False)
            if original:
                evidence.update(source=os.environ["GITHUB_SHA"], run=os.environ["GITHUB_RUN_ID"])
                print("ORIGINAL_WINDOWS_RESULT", json.dumps(evidence, sort_keys=True), flush=True)
            name = "original-toolkit.json" if original else "legacy-evidence.json"
            (temp / name).write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n", "utf8")
        return
    require(len(sys.argv) == 1 and not os.getenv("FISH_TEST_BUNDLE"), "Unexpected external bundle")
    active = sorted(f for f in SUITES.glob("test_*.py") if f.name != LEGACY)
    sys.path.insert(0, str(SUITES))
    current = run_cases(active, 37)
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", __file__, "--legacy"], check=True, timeout=240)
    legacy = json.loads((temp / "legacy-evidence.json").read_bytes())
    result = {"schema": 1, "commit": os.environ["GITHUB_SHA"], "run": os.environ["GITHUB_RUN_ID"],
              "legacy": legacy, "software": current, "tests": current + legacy["tests"],
              "synthetic": True, "skipped": 0, "private_library_accepted": False}
    print("TOOLKIT_RESULT", json.dumps(result, sort_keys=True), flush=True)
    (temp / "toolkit.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", "utf8")


if __name__ == "__main__":
    main()
