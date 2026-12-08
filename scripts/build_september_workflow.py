"""Build the reproducible Python 3.11 ZIP for the two September Lambdas."""

import argparse
import json
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.build_lambda_bundle import (
    BuildError,
    download_wheel,
    git,
    runtime_packages,
    select_wheel,
    sha256,
    unpack_wheel,
    write_zip,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ("scripts/catalog_silver_gold_athena.py", "scripts/catalog_bronze_athena.py")


def sdk_wheels(lockfile):
    packages = runtime_packages(
        tomllib.loads(lockfile.read_text()), {"boto3": (), "python-dotenv": ()}
    )
    return [select_wheel(package) for package in packages]


def build(destination, wheelhouse=None):
    lockfile = ROOT / "uv.lock"
    wheels = sdk_wheels(lockfile)
    tracked = git(ROOT, "ls-files", "-z", "--", "orchestration", "pipelines")
    sources = sorted(
        set(CATALOG)
        | {
            name
            for name in tracked.decode().split("\0")
            if Path(name).suffix in {".json", ".py"}
        }
    )
    with TemporaryDirectory(prefix="ceiba-september-") as temporary:
        scratch = Path(temporary)
        stage = scratch / "stage"
        source_hashes = {}
        for name in sources:
            path = ROOT / name
            if path.resolve() != path or not path.is_file():
                raise BuildError(f"Workflow source must be a regular file: {name}")
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
            source_hashes[name] = sha256(target)
        for wheel in wheels:
            if wheelhouse is None:
                source = scratch / wheel.filename
                download_wheel(wheel, source)
            else:
                source = wheelhouse / wheel.filename
            unpack_wheel(wheel, source, stage)
        archive = write_zip(stage, destination)
    return {
        **archive,
        "size_bytes": archive["compressed_size_bytes"],
        "git_head": git(ROOT, "rev-parse", "HEAD").decode().strip(),
        "lock_sha256": sha256(lockfile),
        "source_sha256": source_hashes,
        "dependencies": {
            wheel.name: {"version": wheel.version, "wheel_sha256": wheel.sha256}
            for wheel in wheels
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--wheelhouse", type=Path, help="Directory with locked wheels")
    args = parser.parse_args()
    print(
        json.dumps(build(args.destination, args.wheelhouse), indent=2, sort_keys=True)
    )


if __name__ == "__main__":
    main()
