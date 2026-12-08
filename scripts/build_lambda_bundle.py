"""Build a local Lambda ZIP from an explicit Git revision and its uv.lock."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import tarfile
import tomllib
import zlib
from dataclasses import asdict, dataclass
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

from packaging.markers import Marker
from packaging.specifiers import SpecifierSet
from packaging.tags import compatible_tags, cpython_tags, parse_tag
from packaging.utils import canonicalize_name, parse_wheel_filename

REPO = Path(__file__).resolve().parents[1]
BACKEND_FILES = (
    "backend/__init__.py",
    "backend/database.py",
    "backend/handler.py",
    "backend/responses.py",
    "backend/sales.py",
)
ROOT_REQUIREMENTS = {"boto3": (), "psycopg": ("binary",)}
HANDLER = "backend.handler.lambda_handler"
CA_FILE = "botocore/cacert.pem"
ISRG_ROOT_X1 = "96bcec06264976f37460779acf28c5a7cfe8a3c0aae11a8ffcee05c0bddf08c6"
TARGET = {
    "runtime": "python3.11",
    "operating_system": "Amazon Linux 2",
    "architecture": "x86_64",
    "glibc": "2.26",
}
MIN_PYTHON = "3.11.0"
PLATFORMS = (
    *(f"manylinux_2_{minor}_x86_64" for minor in range(26, 4, -1)),
    "manylinux2014_x86_64",
    "manylinux2010_x86_64",
    "manylinux1_x86_64",
)
TARGET_TAGS = tuple(cpython_tags((3, 11), ["cp311"], PLATFORMS)) + tuple(
    compatible_tags((3, 11), "cp311", PLATFORMS)
)
MARKER_ENV = {
    "implementation_name": "cpython",
    "implementation_version": MIN_PYTHON,
    "os_name": "posix",
    "platform_machine": "x86_64",
    "platform_release": "",
    "platform_system": "Linux",
    "platform_version": "",
    "platform_python_implementation": "CPython",
    "python_full_version": MIN_PYTHON,
    "python_version": "3.11",
    "sys_platform": "linux",
}
LOCK_REGISTRY = {"registry": "https://pypi.org/simple"}
ZIP_NAME = "backend-lambda.zip"
MAX_UNPACKED_BYTES = 250 * 1024**2


class BuildError(ValueError):
    """The selected revision cannot produce a verified Lambda bundle."""


@dataclass(frozen=True)
class Wheel:
    name: str
    version: str
    filename: str
    url: str
    sha256: str
    size: int
    lambda_tag: str


def git(repo, *args):
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env={**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"},
        capture_output=True,
        check=True,
    ).stdout


def resolve_commit(repo, revision):
    if not revision or revision.startswith("-") or "\x00" in revision:
        raise BuildError("An explicit Git commit or ref is required")
    try:
        commit = (
            git(
                repo,
                "rev-parse",
                "--verify",
                "--end-of-options",
                f"{revision}^{{commit}}",
            )
            .decode()
            .strip()
        )
    except subprocess.CalledProcessError as error:
        raise BuildError(
            f"Git revision does not resolve to a commit: {revision!r}"
        ) from error
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise BuildError("Git did not return a full commit ID")
    return commit


def archive_source(repo, commit, destination):
    paths = (*BACKEND_FILES, "uv.lock")
    try:
        tree = git(repo, "ls-tree", "-rz", commit, "--", *paths)
        tar = git(repo, "archive", "--format=tar", commit, "--", *paths)
    except subprocess.CalledProcessError as error:
        raise BuildError(
            "The commit must contain the Lambda backend and uv.lock"
        ) from error

    blobs = {}
    for entry in tree.decode().split("\0"):
        if entry:
            metadata, name = entry.split("\t", 1)
            mode, kind, oid = metadata.split()
            if kind == "blob" and mode in {"100644", "100755"}:
                blobs[name] = oid
    if blobs.keys() != set(paths):
        raise BuildError("The Lambda backend and uv.lock must be regular Git blobs")

    algorithm = "sha1" if len(commit) == 40 else "sha256"
    with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as archive:
        members = [item for item in archive.getmembers() if not item.isdir()]
        if len(members) != len(paths) or {item.name for item in members} != set(paths):
            raise BuildError(
                "Git archive is missing required paths or has extra entries"
            )
        for item in members:
            if not item.isfile():
                raise BuildError("Git archive may only contain regular files")
            with archive.extractfile(item) as source:
                payload = source.read()
            header = f"blob {len(payload)}\0".encode()
            if hashlib.new(algorithm, header + payload).hexdigest() != blobs[item.name]:
                raise BuildError(f"Git archive transformed {item.name}")
            target = destination / item.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)


def matches_marker(expression, extra):
    if not expression:
        return True
    if re.search(
        r"\b(python_full_version|implementation_version|platform_release|platform_version)\b",
        expression,
    ):
        raise BuildError(f"Lock marker needs an exact managed runtime: {expression}")
    return Marker(expression).evaluate({**MARKER_ENV, "extra": extra})


def runtime_packages(lock, requirements=ROOT_REQUIREMENTS):
    if lock["version"] != 1:
        raise BuildError(f"Unsupported uv.lock version: {lock['version']}")
    if MIN_PYTHON not in SpecifierSet(lock["requires-python"]):
        raise BuildError("uv.lock does not support Python 3.11")
    groups = {}
    for package in lock["package"]:
        groups.setdefault(package["name"], []).append(package)

    def single_package(name):
        packages = groups.get(name, [])
        if len(packages) != 1 or "resolution-markers" in packages[0]:
            raise BuildError(f"Expected a single unconditional lock entry for {name}")
        return packages[0]

    root = single_package("ceiba-retail-lakehouse")
    declared = {dep["name"]: dep.get("extra", []) for dep in root["dependencies"]}
    pending = []
    for name, extras in requirements.items():
        if name not in declared or not set(extras).issubset(declared[name]):
            raise BuildError(f"Lambda dependency is not declared in the lock: {name}")
        pending.append((name, ""))
        pending.extend((name, extra) for extra in extras)

    visited, selected = set(), {}
    while pending:
        name, extra = pending.pop()
        if (name, extra) in visited:
            continue
        visited.add((name, extra))
        package = single_package(name)
        if package["source"] != LOCK_REGISTRY:
            raise BuildError(
                f"Runtime dependency must be locked to official PyPI: {name}"
            )
        selected[name] = package
        if extra:
            optional = package.get("optional-dependencies", {})
            if extra not in optional:
                raise BuildError(f"Missing locked extra: {name}[{extra}]")
            edges = optional[extra]
        else:
            edges = package.get("dependencies", [])
        for edge in edges:
            if matches_marker(edge.get("marker"), extra):
                pending.append((edge["name"], ""))
                pending.extend((edge["name"], opt) for opt in edge.get("extra", []))

    if "psycopg" in requirements and "psycopg-binary" not in selected:
        raise BuildError("The psycopg binary implementation is required on Lambda")
    return [selected[name] for name in sorted(selected)]


def select_wheel(package):
    name, version = package["name"], package["version"]
    candidates = []
    for item in package.get("wheels", []):
        url = urlsplit(item["url"])
        filename = url.path.rsplit("/", 1)[-1]
        wheel_name, wheel_version, _, tags = parse_wheel_filename(filename)
        if wheel_name != canonicalize_name(name) or str(wheel_version) != version:
            raise BuildError(f"Wheel identity differs from its lock entry: {filename}")
        for rank, tag in enumerate(TARGET_TAGS):
            if tag in tags and (name != "psycopg-binary" or tag.platform != "any"):
                candidates.append((rank, filename, str(tag), item))
                break

    if not candidates:
        raise BuildError(
            f"No compatible wheel for {name}=={version} on Python 3.11 / "
            "Amazon Linux 2 / x86_64 (glibc 2.26). Review alternatives "
            "in docs/architecture/lambda-packaging.md."
        )
    _, filename, tag, item = min(candidates, key=lambda row: row[:2])
    url = urlsplit(item["url"])
    if (
        url.scheme != "https"
        or url.netloc != "files.pythonhosted.org"
        or not url.path.startswith("/packages/")
        or url.query
        or url.fragment
    ):
        raise BuildError(f"Wheel URL is outside official PyPI: {filename}")
    digest = item["hash"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest) or item["size"] <= 0:
        raise BuildError(f"Wheel size or SHA-256 is missing or invalid: {filename}")
    return Wheel(name, version, filename, item["url"], digest[7:], item["size"], tag)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download_wheel(wheel, path):
    opener = build_opener(NoRedirect())
    with opener.open(wheel.url, timeout=60) as response:
        payload = response.read(wheel.size + 1)
    if (
        len(payload) != wheel.size
        or hashlib.sha256(payload).hexdigest() != wheel.sha256
    ):
        raise BuildError(f"Downloaded wheel differs from uv.lock: {wheel.filename}")
    path.write_bytes(payload)


def validate_wheel_metadata(archive, wheel):
    dist_info = "-".join(wheel.filename.split("-")[:2]) + ".dist-info"
    parser = BytesParser()
    metadata = parser.parsebytes(archive.read(f"{dist_info}/METADATA"))
    tags = parser.parsebytes(archive.read(f"{dist_info}/WHEEL")).get_all("Tag", [])
    (selected_tag,) = parse_tag(wheel.lambda_tag)
    if (
        canonicalize_name(metadata.get("Name", "")) != canonicalize_name(wheel.name)
        or metadata.get("Version") != wheel.version
        or not any(selected_tag in parse_tag(tag) for tag in tags)
    ):
        raise BuildError(
            f"Wheel metadata disagrees with the selected wheel: {wheel.filename}"
        )
    if MIN_PYTHON not in SpecifierSet(metadata.get("Requires-Python", "")):
        raise BuildError(f"Wheel requires a different Python version: {wheel.filename}")


def unpack_wheel(wheel, path, destination):
    # Verify the same bytes that will be unpacked, including for offline builds.
    with path.open("rb") as stream:
        payload = stream.read(wheel.size + 1)
    if (
        len(payload) != wheel.size
        or hashlib.sha256(payload).hexdigest() != wheel.sha256
    ):
        raise BuildError(f"Wheel differs from uv.lock: {wheel.filename}")

    with ZipFile(io.BytesIO(payload)) as archive:
        validate_wheel_metadata(archive, wheel)
        for item in archive.infolist():
            if item.is_dir():
                continue
            name = PurePosixPath(item.filename)
            file_type = stat.S_IFMT(item.external_attr >> 16)
            if (
                not name.parts
                or name.is_absolute()
                or ".." in name.parts
                or ":" in item.orig_filename
                or "\\" in item.orig_filename
                or item.orig_filename != name.as_posix()
                or file_type not in (0, stat.S_IFREG)
            ):
                raise BuildError(f"Unsafe wheel member in {wheel.filename}")

            parts = name.parts
            if parts[0].endswith(".data"):
                if len(parts) > 2 and parts[1] == "scripts":
                    continue
                if len(parts) <= 2 or parts[1] not in {"purelib", "platlib"}:
                    raise BuildError(
                        f"Unsupported wheel install scheme in {wheel.filename}"
                    )
                parts = parts[2:]
            if parts[0] == "backend":
                raise BuildError(
                    f"Wheel overlaps with backend sources: {wheel.filename}"
                )
            target = destination.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)


def ca_manifest(stage, wheels):
    path = stage / CA_FILE
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=path)
    fingerprints = {
        hashlib.sha256(der).hexdigest()
        for der in context.get_ca_certs(binary_form=True)
    }
    if ISRG_ROOT_X1 not in fingerprints:
        raise BuildError(
            "Botocore CA bundle does not contain the expected ISRG Root X1"
        )
    botocore = next(wheel for wheel in wheels if wheel.name == "botocore")
    return {
        "environment_variable": "NEON_CA_PATH",
        "lambda_path": f"/var/task/{CA_FILE}",
        "wheel": botocore.filename,
        "bundle_sha256": sha256(path),
        "verified_root_der_sha256": ISRG_ROOT_X1,
    }


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_zip(stage, destination):
    files = sorted(
        (path.relative_to(stage).as_posix(), path)
        for path in stage.rglob("*")
        if path.is_file()
    )
    size = sum(path.stat().st_size for _, path in files)
    if size > MAX_UNPACKED_BYTES:
        raise BuildError("Lambda ZIP exceeds the 250 MiB uncompressed limit")
    with ZipFile(destination, "w") as archive:
        for name, path in files:
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, path.read_bytes(), ZIP_DEFLATED, compresslevel=9)
    with ZipFile(destination) as archive:
        if archive.testzip() is not None:
            raise BuildError("ZIP failed its CRC check")
    return {
        "filename": destination.name,
        "compressed_size_bytes": destination.stat().st_size,
        "uncompressed_size_bytes": size,
        "sha256": sha256(destination),
    }


def build(repo, revision, output, wheelhouse=None):
    commit = resolve_commit(repo, revision)
    output = output.expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise BuildError(f"Output directory already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".lambda-build-", dir=output.parent) as temporary:
        work = Path(temporary)
        stage = work / "stage"
        archive_source(repo, commit, stage)
        lock_path = stage / "uv.lock"
        lock_digest = sha256(lock_path)
        lock = tomllib.loads(lock_path.read_text(encoding="utf-8"))
        lock_path.unlink()
        wheels = [select_wheel(package) for package in runtime_packages(lock)]
        for wheel in wheels:
            if wheelhouse is None:
                path = work / wheel.filename
                download_wheel(wheel, path)
            else:
                path = wheelhouse / wheel.filename
            unpack_wheel(wheel, path, stage)

        ca = ca_manifest(stage, wheels)
        product = work / "artifact"
        product.mkdir()
        manifest = {
            "git_revision": commit,
            "uv_lock_sha256": lock_digest,
            "target": TARGET,
            "handler": HANDLER,
            "dependencies": [asdict(wheel) for wheel in wheels],
            "ca": ca,
            "zip": write_zip(stage, product / ZIP_NAME),
            "zip_compression": {
                "method": "deflate",
                "level": 9,
                "zlib": zlib.ZLIB_RUNTIME_VERSION,
            },
        }
        (product / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        product.rename(output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True, help="Git ref or commit SHA")
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory")
    parser.add_argument(
        "--wheelhouse", type=Path, help="Read locked wheels from this directory offline"
    )
    args = parser.parse_args()
    try:
        manifest = build(REPO, args.revision, args.output_dir, args.wheelhouse)
    except (KeyError, OSError, ValueError, BadZipFile, tarfile.TarError) as error:
        parser.exit(1, f"BLOCKED: {error}\n")
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
