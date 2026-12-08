"""Build reproducible Silver and Gold Glue scripts and a shared dependency ZIP."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_bronze_incremental_glue_bundle import ROOT, sha256

DEPENDENCY_ROOTS = ("bronze", "common", "gold", "silver")


def build(destination):
    destination = Path(destination).expanduser().resolve()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Build destination must be outside the repository")
    destination.mkdir(parents=True, exist_ok=False)

    package = ROOT / "pipelines"
    paths = {package / "__init__.py", package / "ingestion" / "__init__.py"}
    paths.update((package / "ingestion" / "schemas").glob("*.json"))
    paths.update(
        package / "ingestion" / name
        for name in ("incremental_source.py", "september_contract.py")
    )
    for name in DEPENDENCY_ROOTS:
        paths.update((package / name).glob("*.py"))
        paths.update((package / name).glob("*.json"))

    library = destination / "ceiba_phase2_lib.zip"
    with ZipFile(library, "w") as archive:
        for source in sorted(paths):
            item = ZipInfo(source.relative_to(ROOT).as_posix(), (1980, 1, 1, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, source.read_bytes().replace(b"\r\n", b"\n"))

    with ZipFile(library) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != {
            path.relative_to(ROOT).as_posix() for path in paths
        }:
            raise ValueError("Invalid ZIP archive")

    artifacts = [library]
    for stage in ("silver", "gold"):
        entry = destination / f"ceiba_{stage}_job.py"
        entry.write_text(
            f"from pipelines.{stage}.glue_job import main\n"
            '\nif __name__ == "__main__":\n    main()\n',
            encoding="utf-8",
            newline="\n",
        )
        artifacts.append(entry)

    for artifact in sorted(artifacts):
        print(f"{sha256(artifact)}  {artifact.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True)
    build(parser.parse_args().output_dir)
