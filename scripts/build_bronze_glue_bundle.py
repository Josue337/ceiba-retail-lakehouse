"""Build the source-only artifacts that Josue can attach to the Glue 5.0 job.

This creates local files only; it never uploads to S3 or starts Glue.
"""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).parents[1]
FILES = (
    "pipelines/__init__.py",
    "pipelines/bronze/__init__.py",
    "pipelines/bronze/historical.py",
    "pipelines/bronze/historical_schema.json",
    "pipelines/bronze/landing.py",
    "pipelines/ingestion/__init__.py",
    "pipelines/ingestion/schemas/landing_contract.json",
)
ENTRY = (
    "from pipelines.bronze.landing import main\n\n"
    "if __name__ == '__main__':\n"
    "    main()\n"
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(output):
    output = Path(output).resolve()
    if output == ROOT or ROOT in output.parents:
        raise ValueError("Build output must be outside the repository")
    if output.exists():
        raise ValueError("Build output already exists")
    output.mkdir(parents=True)
    library = output / "ceiba_bronze_lib.zip"
    with ZipFile(library, "w", ZIP_DEFLATED) as archive:
        for relative in FILES:
            item = ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            item.external_attr = 0o644 << 16
            # Git checkouts may use CRLF on Windows and LF on Linux.
            archive.writestr(
                item, (ROOT / relative).read_bytes().replace(b"\r\n", b"\n")
            )
    entry = output / "ceiba_bronze_job.py"
    entry.write_bytes(ENTRY.encode("utf-8"))
    return {
        "job_script": str(entry),
        "library_zip": str(library),
        "job_script_sha256": digest(entry),
        "library_zip_sha256": digest(library),
        "files": FILES,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output), indent=2))


if __name__ == "__main__":
    main()
