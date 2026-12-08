"""Build deterministic artifacts for incremental Bronze on AWS Glue."""

import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]

FILES = (
    "pipelines/__init__.py",
    "pipelines/bronze/__init__.py",
    "pipelines/bronze/historical.py",
    "pipelines/bronze/historical_schema.json",
    "pipelines/bronze/lote_01.py",
    "pipelines/bronze/lote_02.py",
    "pipelines/bronze/lote_03.py",
    "pipelines/bronze/incremental_manifest.py",
    "pipelines/bronze/incremental_reader.py",
    "pipelines/bronze/incremental_transform.py",
    "pipelines/bronze/incremental_distributed.py",
    "pipelines/bronze/incremental_control.py",
    "pipelines/bronze/incremental_writer.py",
    "pipelines/bronze/incremental_job.py",
    "pipelines/ingestion/__init__.py",
    "pipelines/ingestion/incremental_source.py",
    "pipelines/ingestion/september_contract.py",
    "pipelines/ingestion/schemas/incremental_landing_contract.json",
    "pipelines/ingestion/schemas/september_landing_contract.json",
)

ENTRY = (
    "from pipelines.bronze.incremental_job import main\n"
    "\n"
    'if __name__ == "__main__":\n'
    "    main()\n"
)

LIBRARY_NAME = "ceiba_bronze_incremental_lib.zip"
SCRIPT_NAME = "ceiba_bronze_incremental_job.py"


def sha256(path):
    """Calculate an artifact SHA-256 digest."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(destination):
    """Build the Glue entry point and dependency archive."""
    destination = Path(destination).expanduser().resolve()

    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Build destination must be outside the repository")

    for name in FILES:
        if not (ROOT / name).is_file():
            raise FileNotFoundError(name)

    destination.mkdir(parents=True, exist_ok=False)

    library = destination / LIBRARY_NAME
    script = destination / SCRIPT_NAME

    with ZipFile(library, "w") as archive:
        for name in sorted(FILES):
            content = (ROOT / name).read_bytes()
            content = content.replace(b"\r\n", b"\n")

            info = ZipInfo(
                filename=name,
                date_time=(1980, 1, 1, 0, 0, 0),
            )
            info.compress_type = ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16

            archive.writestr(info, content)

    script.write_text(ENTRY, encoding="utf-8", newline="\n")

    with ZipFile(library) as archive:
        if archive.testzip() is not None:
            raise ValueError("Invalid ZIP archive")

        if sorted(archive.namelist()) != sorted(FILES):
            raise ValueError("Unexpected archive inventory")

    for artifact in (library, script):
        print(
            f"{artifact.name}: "
            f"{artifact.stat().st_size} bytes "
            f"sha256={sha256(artifact)}"
        )

    return library, script


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    build(args.output_dir)


if __name__ == "__main__":
    main()
