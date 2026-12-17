"""Stage the small standalone source distribution in a new directory."""
import argparse
from hashlib import sha256
from pathlib import Path


ROOT=Path(__file__).resolve().parent
FILES=(
    "synonyms.py", "requirements.txt",
    "app/current_synonyms.py", "app/base_release_tools.py", "app/synonym_materials.py",
    "app/components/current_pubchem_sdf.py", "app/sources/library_download.py",
    "app/addons/synonym-source/synonym_reader.py", "app/addons/synonym-source/synonym_worker.py",
    "tests/test_public.py",
)


def package(destination):
    # Only explicitly listed, first-party code and the synthetic test. No vendor,
    # private parent, build output, document map, credentials or recipient files.
    entries={"LICENSE":ROOT.parent/"LICENSE","README.md":ROOT/"SYNONYMS.md"}
    entries.update({"portable/"+name:ROOT/name for name in FILES})
    destination.mkdir(exist_ok=False,parents=True)
    sums=[]
    for name,path in sorted(entries.items()):
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT.parent):
            raise ValueError("Unexpected file in source distribution")
        data=path.read_bytes()
        target=destination/name
        target.parent.mkdir(exist_ok=True,parents=True)
        with target.open("xb") as out:
            out.write(data)
        sums.append(sha256(data).hexdigest()+"  "+name+"\n")
    (destination/"SHA256SUMS.txt").write_text("".join(sums),"utf-8",newline="\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    package(parser.parse_args().destination)
