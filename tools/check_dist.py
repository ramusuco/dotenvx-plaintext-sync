"""Allow only application modules and packaging metadata in release archives."""

import runpy
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "dotenvx_plaintext_sync"


def check_files(names: list[str], expected: set[str]) -> None:
    if len(names) != len(expected) or set(names) != expected:
        raise SystemExit("Unexpected distribution contents. Do not publish.")


def main() -> None:
    version = runpy.run_path(str(ROOT / PACKAGE / "__init__.py"))["__version__"]
    package = f"{PACKAGE}-{version}"
    dist = ROOT / "dist"
    sdist = dist / f"{package}.tar.gz"
    wheel = dist / f"{package}-py3-none-any.whl"
    modules = {f"{PACKAGE}/{path.name}" for path in (ROOT / PACKAGE).glob("*.py")}
    check_files([p.name for p in dist.iterdir() if p.is_file()], {sdist.name, wheel.name})

    source = modules | {".gitignore", "README.md", "LICENSE", "pyproject.toml", "PKG-INFO"}
    with tarfile.open(sdist) as archive:
        if any(not item.isfile() for item in archive.getmembers()):
            raise SystemExit("Unexpected link or special file in sdist.")
        check_files(archive.getnames(), {f"{package}/{name}" for name in source})
        for name in source - {"PKG-INFO"}:
            entry = archive.extractfile(f"{package}/{name}")
            if entry is None or entry.read() != (ROOT / name).read_bytes():
                raise SystemExit("Source archive does not match the working tree.")

    metadata = {"METADATA", "WHEEL", "RECORD", "entry_points.txt", "licenses/LICENSE"}
    with zipfile.ZipFile(wheel) as archive:
        check_files(archive.namelist(), modules | {f"{package}.dist-info/{n}" for n in metadata})
        for name in modules:
            if archive.read(name) != (ROOT / name).read_bytes():
                raise SystemExit("Wheel code does not match the working tree.")
    print(f"Verified {sdist.name} and {wheel.name}")


if __name__ == "__main__":
    main()
