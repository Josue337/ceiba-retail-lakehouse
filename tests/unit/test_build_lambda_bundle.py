import hashlib
import json
import subprocess
from importlib.resources import files
from zipfile import ZipFile

import pytest

from scripts import build_lambda_bundle as bundle


def locked_wheel(filename, content):
    return {
        "url": f"https://files.pythonhosted.org/packages/test/{filename}",
        "size": len(content),
        "hash": f"sha256:{hashlib.sha256(content).hexdigest()}",
    }


def package(name, wheels=(), **fields):
    return {
        "name": name,
        "version": "1.0",
        "source": bundle.LOCK_REGISTRY,
        "wheels": list(wheels),
        **fields,
    }


def write_wheel(path, members, requires_python=">=3.11"):
    name, version, tag = path.stem.split("-", 2)
    dist_info = f"{name}-{version}.dist-info"
    with ZipFile(path, "w") as archive:
        for member, content in members.items():
            archive.writestr(member, content)
        archive.writestr(
            f"{dist_info}/METADATA",
            f"Name: {name}\nVersion: {version}\nRequires-Python: {requires_python}\n",
        )
        archive.writestr(f"{dist_info}/WHEEL", f"Tag: {tag}\n")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def candidate(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Synthetic Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    (repo / "backend").mkdir()
    for path in bundle.BACKEND_FILES:
        (repo / path).write_text("VALUE = 'committed'\n", encoding="utf-8")
    for path in (
        "backend/.env",
        "backend/client.key",
        "backend/local_server.py",
        ".env",
    ):
        (repo / path).write_text("synthetic-secret-marker\n", encoding="utf-8")
    (repo / "pipelines").mkdir()
    (repo / "pipelines" / "ignored.py").write_text("SYNTHETIC = True\n")

    wheelhouse = tmp_path / "wheels"
    wheelhouse.mkdir()
    fixture_wheels = {
        "boto3": (
            "py3-none-any",
            {"boto3/__init__.py": b"", "boto3-1.0.data/scripts/test-cli": b""},
        ),
        "botocore": (
            "py3-none-any",
            {
                "botocore/cacert.pem": files("botocore")
                .joinpath("cacert.pem")
                .read_bytes()
            },
        ),
        "psycopg": ("py3-none-any", {"psycopg/__init__.py": b""}),
        "psycopg-binary": (
            "cp311-cp311-manylinux2014_x86_64",
            {"psycopg_binary/pq.cpython-311-x86_64-linux-gnu.so": b"fixture"},
        ),
        "typing-extensions": ("py3-none-any", {"typing_extensions.py": b""}),
    }
    lock = [
        "version = 1",
        'requires-python = "==3.11.*"',
        "[[package]]",
        'name = "ceiba-retail-lakehouse"',
        'dependencies = [{name = "boto3"}, {name = "psycopg", extra = ["binary"]}, '
        '{name = "openpyxl"}, {name = "botocore", extra = ["crt"]}, '
        '{name = "python-dotenv"}]',
        '[package.dev-dependencies]\ndev = [{name = "pytest"}]',
    ]
    for name, (tag, members) in fixture_wheels.items():
        path = wheelhouse / f"{name.replace('-', '_')}-1.0-{tag}.whl"
        write_wheel(path, members)
        wheel = locked_wheel(path.name, path.read_bytes())
        lock.extend(
            [
                "[[package]]",
                f'name = "{name}"',
                'version = "1.0"',
                'source = {registry = "https://pypi.org/simple"}',
                "wheels = [ { "
                + ", ".join(
                    f"{key} = {json.dumps(value)}" for key, value in wheel.items()
                )
                + " } ]",
            ]
        )
        if name == "boto3":
            lock.append('dependencies = [{name = "botocore"}]')
        elif name == "botocore":
            lock.append('[package.optional-dependencies]\ncrt = [{name = "awscrt"}]')
        elif name == "psycopg":
            lock.extend(
                [
                    'dependencies = [{name = "typing-extensions"}, '
                    """{name = "tzdata", marker = "sys_platform == 'win32'"}]""",
                    "[package.optional-dependencies]",
                    """binary = [{name = "psycopg-binary", """
                    """marker = "implementation_name != 'pypy'"}]""",
                ]
            )
    (repo / "uv.lock").write_text("\n".join(lock) + "\n", encoding="utf-8")
    git(repo, "add", ".")
    tree = git(repo, "write-tree")
    commit = git(repo, "commit-tree", tree, "-m", "Synthetic packaging fixture")
    git(repo, "update-ref", "refs/remotes/origin/candidate", commit)
    return repo, commit, wheelhouse


def test_git_references_resolve_to_full_commit(candidate):
    repo, commit, _ = candidate
    assert bundle.resolve_commit(repo, "origin/candidate") == commit
    assert bundle.resolve_commit(repo, commit[:8]) == commit
    assert bundle.resolve_commit(repo, commit) == commit
    blob = git(repo, "rev-parse", f"{commit}:backend/handler.py")
    for bad_ref in ("", "--help", "missing-commit", blob, f"{commit}:backend"):
        with pytest.raises(bundle.BuildError, match="Git"):
            bundle.resolve_commit(repo, bad_ref)


def test_zip_contains_only_locked_runtime_files_and_is_deterministic(
    tmp_path, candidate
):
    repo, commit, wheelhouse = candidate
    (repo / "backend" / "handler.py").write_text("VALUE = 'staged'\n")
    git(repo, "add", "backend/handler.py")
    (repo / "backend" / "handler.py").write_text("VALUE = 'dirty'\n")
    (repo / "uv.lock").write_text("invalid working tree lock")
    first, second = tmp_path / "first", tmp_path / "second"
    manifest = bundle.build(repo, "origin/candidate", first, wheelhouse)
    assert bundle.build(repo, commit, second, wheelhouse) == manifest
    assert (first / "manifest.json").read_bytes() == (
        second / "manifest.json"
    ).read_bytes()
    archive = first / bundle.ZIP_NAME
    assert archive.read_bytes() == (second / bundle.ZIP_NAME).read_bytes()
    assert manifest["git_revision"] == commit
    assert manifest["zip"]["sha256"] == bundle.sha256(archive)
    assert manifest["zip"]["compressed_size_bytes"] == archive.stat().st_size
    assert manifest["ca"]["lambda_path"] == "/var/task/botocore/cacert.pem"
    assert {wheel["name"] for wheel in manifest["dependencies"]} == {
        "boto3",
        "botocore",
        "psycopg",
        "psycopg-binary",
        "typing-extensions",
    }
    with ZipFile(archive) as zip_file:
        assert zip_file.testzip() is None
        assert set(zip_file.namelist()) == {
            *bundle.BACKEND_FILES,
            "boto3/__init__.py",
            "botocore/cacert.pem",
            "psycopg/__init__.py",
            "psycopg_binary/pq.cpython-311-x86_64-linux-gnu.so",
            "typing_extensions.py",
            *(
                f"{wheel['name'].replace('-', '_')}-{wheel['version']}.dist-info/{file}"
                for wheel in manifest["dependencies"]
                for file in ["METADATA", "WHEEL"]
            ),
        }
        assert zip_file.read("backend/handler.py") == b"VALUE = 'committed'\n"
        assert all(
            b"synthetic-secret-marker" not in zip_file.read(name)
            for name in zip_file.namelist()
        )
        assert manifest["zip"]["uncompressed_size_bytes"] == sum(
            item.file_size for item in zip_file.infolist()
        )


@pytest.mark.parametrize(
    "tag",
    [
        "cp311-cp311-manylinux_2_28_x86_64",
        "cp311-cp311-linux_x86_64",
        "cp311-cp311-musllinux_1_2_x86_64",
        "cp311-cp311-manylinux2014_aarch64",
        "cp312-cp312-manylinux2014_x86_64",
        "py3-none-any",
    ],
)
def test_incompatible_psycopg_wheel_blocks(tag):
    wheel = locked_wheel(f"psycopg_binary-1.0-{tag}.whl", b"wheel")
    with pytest.raises(
        bundle.BuildError, match="No compatible wheel for psycopg-binary"
    ):
        bundle.select_wheel(package("psycopg-binary", [wheel]))


@pytest.mark.parametrize(
    "tag",
    [
        "py2.py3-none-any",
        "cp311-cp311-manylinux_2_26_x86_64",
        "cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64",
        "cp39-abi3-manylinux2014_x86_64",
    ],
)
def test_select_wheel_accepts_target_tags(tag):
    wheel = locked_wheel(f"fixture-1.0-{tag}.whl", b"wheel")
    assert bundle.select_wheel(package("fixture", [wheel])).filename.endswith(
        f"-{tag}.whl"
    )


def test_wheel_integrity_failure_leaves_no_artifact(candidate, tmp_path):
    repo, commit, wheelhouse = candidate
    wheel = next(wheelhouse.glob("psycopg_binary-*.whl"))
    payload = wheel.read_bytes()
    wheel.write_bytes(bytes([payload[0] ^ 1]) + payload[1:])
    output = tmp_path / "output"
    with pytest.raises(bundle.BuildError, match="differs from uv.lock"):
        bundle.build(repo, commit, output, wheelhouse)
    assert not output.exists()
    assert not list(tmp_path.glob(".lambda-build-*"))


def test_ca_must_contain_the_official_root(candidate, tmp_path, monkeypatch):
    repo, commit, wheelhouse = candidate
    monkeypatch.setattr(bundle, "ISRG_ROOT_X1", "0" * 64)
    with pytest.raises(bundle.BuildError, match="expected ISRG Root X1"):
        bundle.build(repo, commit, tmp_path / "output", wheelhouse)


def test_non_pypi_wheel_is_rejected():
    wheel = locked_wheel(
        "psycopg_binary-1.0-cp311-cp311-manylinux2014_x86_64.whl", b"x"
    )
    wheel["url"] = wheel["url"].replace("files.pythonhosted.org", "example.invalid")
    with pytest.raises(bundle.BuildError, match="outside official PyPI"):
        bundle.select_wheel(package("psycopg-binary", [wheel]))


def test_unsafe_wheel_member_is_rejected(tmp_path):
    filename = "psycopg_binary-1.0-cp311-cp311-manylinux2014_x86_64.whl"
    wheel_path = tmp_path / filename
    write_wheel(wheel_path, {"../outside": b"fixture"})
    entry = locked_wheel(filename, wheel_path.read_bytes())
    wheel = bundle.select_wheel(package("psycopg-binary", [entry]))
    with pytest.raises(bundle.BuildError, match="Unsafe wheel member"):
        bundle.unpack_wheel(wheel, wheel_path, tmp_path / "stage")
    assert not (tmp_path / "outside").exists()


def test_wheel_metadata_must_support_python311(tmp_path):
    wheel_path = tmp_path / "fixture-1.0-py3-none-any.whl"
    write_wheel(wheel_path, {"fixture.py": b""}, requires_python=">=3.12")
    entry = locked_wheel(wheel_path.name, wheel_path.read_bytes())
    wheel = bundle.select_wheel(package("fixture", [entry]))
    with pytest.raises(bundle.BuildError, match="Wheel requires a different Python"):
        bundle.unpack_wheel(wheel, wheel_path, tmp_path / "stage")
