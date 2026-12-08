"""Build a reproducible source-only Python 3.11 ZIP for both workflow Lambdas."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ("scripts/catalog_silver_gold_athena.py", "scripts/catalog_bronze_athena.py")


def build(destination):
    sources = [ROOT / path for path in CATALOG]
    for folder in ("orchestration", "pipelines"):
        sources.extend(
            file
            for file in (ROOT / folder).rglob("*")
            if file.is_file() and file.suffix in {".json", ".py"}
        )
    with ZipFile(
        destination, "w", compression=ZIP_DEFLATED, compresslevel=9
    ) as zip_file:
        zip_file.writestr(ZipInfo("scripts/"), b"")
        for path in sorted(sources):
            if path.is_symlink():
                raise ValueError("Workflow source must be a regular file")
            entry = ZipInfo(path.relative_to(ROOT).as_posix(), (1980, 1, 1, 0, 0, 0))
            entry.external_attr = 0o100644 << 16
            zip_file.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED)
    return {
        "size_bytes": destination.stat().st_size,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.destination), sort_keys=True))


if __name__ == "__main__":
    main()
