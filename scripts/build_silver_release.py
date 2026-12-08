"""Build a reproducible Silver release from a committed Git revision."""

import argparse
import json
import subprocess
from io import BytesIO
from pathlib import Path
from tarfile import open as open_tar
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_bronze_incremental_glue_bundle import ROOT, sha256

SEPTEMBER_FILES = (
    "pipelines/ingestion/september_contract.py",
    "pipelines/ingestion/schemas/september_landing_contract.json",
)


def git(*args):
    return subprocess.check_output(("git", "-C", str(ROOT), *args))


def build(revision, destination):
    revision = git(
        "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"
    )
    revision = revision.decode("ascii").strip()
    root = Path(destination).resolve()
    if root == ROOT or ROOT in root.parents:
        raise ValueError("Build destination must be outside the repository")
    root.mkdir(parents=True, exist_ok=False)

    library = root / "ceiba_silver_lib.zip"
    september_files = git("ls-tree", "--name-only", revision, "--", *SEPTEMBER_FILES)
    archive = git(
        "archive",
        "--format=tar",
        revision,
        "pipelines/__init__.py",
        "pipelines/common",
        "pipelines/silver",
        "pipelines/bronze",
        "pipelines/ingestion/__init__.py",
        "pipelines/ingestion/incremental_source.py",
        "pipelines/ingestion/schemas/landing_contract.json",
        "pipelines/ingestion/schemas/incremental_landing_contract.json",
        *september_files.decode("ascii").splitlines(),
    )
    with open_tar(fileobj=BytesIO(archive)) as source, ZipFile(library, "w") as package:
        for member in sorted(source, key=lambda member: member.name):
            if member.isfile() and member.name.endswith((".py", ".json")):
                entry = ZipInfo(member.name, (1980, 1, 1, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                package.writestr(entry, source.extractfile(member).read())
    with ZipFile(library) as package:
        if package.testzip() is not None:
            raise ValueError("Invalid Silver ZIP")
        package.getinfo("pipelines/silver/invoker.py")
        if b"from pipelines.common.s3_create_only import" in package.read(
            "pipelines/silver/glue_job.py"
        ):
            package.getinfo("pipelines/common/s3_create_only.py")

    script = root / "ceiba_silver_job.py"
    script.write_text(
        "from pipelines.silver.glue_job import main\n\n"
        f'if __name__ == "__main__":\n    main(release_revision="{revision}")\n',
        encoding="utf-8",
        newline="\n",
    )
    files = {
        path.name: {"sha256": sha256(path), "size_bytes": path.stat().st_size}
        for path in (script, library)
    }
    manifest = {"artifact_revision": revision, "artifacts": files}
    output = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (root / "release.json").write_text(output, encoding="utf-8", newline="\n")
    print(output, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(args.revision, args.output_dir)
