"""Build Gold code and an offline Glue 5.0 wheel bundle from an exact commit."""

import argparse
import hashlib
import json
import tomllib
from io import BytesIO
from pathlib import Path
from tarfile import open as open_tar
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from build_bronze_incremental_glue_bundle import ROOT
from build_silver_release import SEPTEMBER_FILES, git

WHEEL_TAGS = {
    "psycopg": "py3-none-any.whl",
    "psycopg-binary": "cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
    "typing-extensions": "py3-none-any.whl",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def wheel_entries(lockfile):
    packages = {
        package["name"]: package for package in tomllib.loads(lockfile)["package"]
    }
    entries = {}
    for name, suffix in WHEEL_TAGS.items():
        (entry,) = [
            wheel for wheel in packages[name]["wheels"] if wheel["url"].endswith(suffix)
        ]
        entries[entry["url"].rsplit("/", 1)[1]] = entry
    return entries


def add(archive, name, data, compression):
    info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    info.compress_type = compression
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data)


def build(revision, wheelhouse, destination):
    revision = git(
        "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"
    )
    revision = revision.decode("ascii").strip()
    root = Path(destination).resolve()
    if root == ROOT or ROOT in root.parents:
        raise ValueError("Build destination must be outside the repository")
    root.mkdir(parents=True, exist_ok=False)
    entries = wheel_entries(git("show", f"{revision}:uv.lock").decode())
    wheels = root / "ceiba_gold.gluewheels.zip"
    with ZipFile(wheels, "w") as archive:
        for name, entry in sorted(entries.items()):
            data = (Path(wheelhouse) / name).read_bytes()
            if len(data) != entry["size"] or f"sha256:{digest(data)}" != entry["hash"]:
                raise ValueError(f"Wheel differs from uv.lock: {name}")
            add(archive, name, data, ZIP_STORED)

    library = root / "ceiba_gold_lib.zip"
    september_parser = git("ls-tree", "--name-only", revision, "--", SEPTEMBER_FILES[0])
    payload = git(
        "archive",
        "--format=tar",
        revision,
        "pipelines/__init__.py",
        "pipelines/gold",
        "pipelines/common",
        "pipelines/silver",
        "pipelines/bronze",
        "pipelines/ingestion/__init__.py",
        "pipelines/ingestion/incremental_source.py",
        "pipelines/ingestion/schemas",
        *september_parser.decode("ascii").splitlines(),
    )
    with open_tar(fileobj=BytesIO(payload)) as tar, ZipFile(library, "w") as archive:
        for entry in sorted(tar, key=lambda item: item.name):
            if entry.isfile() and entry.name.endswith((".py", ".json")):
                add(archive, entry.name, tar.extractfile(entry).read(), ZIP_DEFLATED)
    with ZipFile(library) as archive:
        if b"from pipelines.common.s3_create_only import" in archive.read(
            "pipelines/gold/glue_job.py"
        ):
            archive.getinfo("pipelines/common/s3_create_only.py")
    script = root / "ceiba_gold_job.py"
    script.write_text(
        "from pipelines.gold.glue_job import main\n\n"
        f'if __name__ == "__main__":\n    main(release_revision="{revision}")\n',
        encoding="utf-8",
        newline="\n",
    )
    for path in (wheels, library):
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"Invalid ZIP: {path.name}")
    report = {
        "artifact_revision": revision,
        "artifacts": {
            path.name: {
                "size_bytes": path.stat().st_size,
                "sha256": digest(path.read_bytes()),
            }
            for path in (script, library, wheels)
        },
        "wheels": {
            name: {
                "sha256": entry["hash"].removeprefix("sha256:"),
                "size_bytes": entry["size"],
            }
            for name, entry in sorted(entries.items())
        },
    }
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    (root / "release.json").write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--wheelhouse", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(args.revision, args.wheelhouse, args.output_dir)
