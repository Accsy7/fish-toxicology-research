"""Map public versions to ordered Windows file versions without reusing a number."""
import re

STABLE = 65534
NUMBER = r"(?:0|[1-9][0-9]{0,4})"
RELEASE = re.compile(rf"({NUMBER})\.({NUMBER})\.({NUMBER})(?:-rc\.([1-9][0-9]{{0,4}}))?")


def windows_file_version(version):
    match = RELEASE.fullmatch(version)
    if not match:
        raise ValueError("Use canonical major.minor.patch or major.minor.patch-rc.N")
    major, minor, patch, rc = match.groups()
    if any(int(part) > STABLE for part in (major, minor, patch)) or (rc and int(rc) >= STABLE):
        raise ValueError("Out of range or reserved Windows file version")
    # Keep existing candidate numbers. The final build sorts after every RC
    # for this patch and before the first RC of the following patch.
    return ".".join((major, minor, patch, rc or str(STABLE)))


def write_product_attributes(path, version):
    """Give every project-owned C# program the same Windows product identity."""
    native = windows_file_version(version)
    path.write_text(
        'using System.Reflection;\n'
        '[assembly: AssemblyProduct("FishToxicology Desktop")]\n'
        f'[assembly: AssemblyFileVersion("{native}")]\n'
        f'[assembly: AssemblyInformationalVersion("{version}")]\n',
        encoding="ascii",
    )
