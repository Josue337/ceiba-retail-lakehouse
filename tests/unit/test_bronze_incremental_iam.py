"""Offline checks of Terraform policy patterns and Glue configuration."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from pipelines.bronze.incremental_job import parse_args
from pipelines.bronze.incremental_manifest import (
    EXPECTED_FILES,
    expected_manifest_key,
    expected_source_key,
)
from pipelines.bronze.incremental_writer import output_prefix

INFRA = Path(__file__).resolve().parents[2] / "infrastructure"
ACCOUNT = "123456789012"
BUCKET = "arn:aws:s3:::ceiba-test-lakehouse"
LANDING = f"arn:aws:dynamodb:us-east-2:{ACCOUNT}:table/test-batches"
ETL = f"arn:aws:dynamodb:us-east-2:{ACCOUNT}:table/test-etl-batches"
SCRIPT = "artifacts/bronze-incremental/reviewed/job.py"
ZIP = "artifacts/bronze-incremental/reviewed/dependencies.zip"
TEMP = "artifacts/temp/bronze-incremental/"
RUN_ID = "ab12" * 8
RUN = f"bronze/incremental/lote=01/runs/{RUN_ID}/"
TABLE = RUN + "fuente=cliente/"
BATCHES = ["lote_01", "lote_02"]
TABLES = ["cliente", "factura", "detalle_factura", "pago_factura"]
MANIFEST = "_published.json"
RUN_ARGUMENTS = {
    "--batch-id": "lote_01",
    "--manifest-key": expected_manifest_key("01"),
    "--manifest-version-id": "test-version",
    "--manifest-sha256": "a" * 64,
}


def formatted_blocks(source, header):
    """Extract blocks delimited by terraform fmt indentation."""
    return list(
        re.finditer(
            rf"^([ ]*){re.escape(header)} \{{\n(.*?)^\1\}}$",
            source,
            flags=re.MULTILINE | re.DOTALL,
        )
    )


def block_body(source, header):
    (block,) = formatted_blocks(source, header)
    return block[2]


def terraform_console(directory, config, expression, *, plan=False):
    """Evaluate copied HCL expressions in an empty, provider-free directory."""
    terraform = shutil.which("terraform")
    if terraform is None:
        pytest.skip("Terraform CLI is required for offline HCL evaluation")

    if plan:
        config += f'\noutput "evaluation" {{ value = {expression} }}\n'
    (directory / "main.tf").write_text(config)
    command = ["plan", "-refresh=false", "-input=false"] if plan else ["console"]
    return subprocess.run(
        [terraform, f"-chdir={directory}", *command, "-no-color"],
        input=None if plan else f"jsonencode({expression})\n",
        text=True,
        capture_output=True,
        env={"TF_CLI_CONFIG_FILE": "/dev/null", "CHECKPOINT_DISABLE": "1"},
        timeout=20,
        check=False,
    )


def terraform_expression(directory, config, expression):
    result = terraform_console(directory, config, expression)
    assert result.returncode == 0, result.stderr
    return json.loads(json.loads(result.stdout))


def glob_matches(value, pattern):
    # IAM globs only support * and ?. Match literal keys, including slashes.
    regex = re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".")
    return re.fullmatch(regex, value, flags=re.DOTALL) is not None


@pytest.fixture(scope="module")
def policy(tmp_path_factory):
    source = (INFRA / "modules/security/bronze-incremental.tf").read_text()
    root = (INFRA / "locals.tf").read_text()
    document = block_body(source, 'data "aws_iam_policy_document" "bronze_incremental"')

    # Turn AWS provider blocks into HCL objects, preserving their expressions.
    # Terraform resolves the actual resource/condition values with fake ARNs.
    statements = []
    for statement in formatted_blocks(document, "statement"):
        attributes = statement[2]
        conditions = formatted_blocks(attributes, "condition")
        for condition in reversed(conditions):
            attributes = attributes[: condition.start()] + attributes[condition.end() :]
        values = ", ".join("{" + condition[2] + "}" for condition in conditions)
        statements.append("{" + attributes + f"\n conditions = [{values}]\n}}")

    config = (
        f"locals {{\n{block_body(source, 'locals')}\n"
        f"statements = [{','.join(statements)}]\n}}\n"
        f"locals {{\n{block_body(root, 'locals')}\n}}\n"
        "locals { silver_release_jobs = {} }\n"
        "locals { gold_release_jobs = {} }\n"
        'variable "project_name" { default = "synthetic" }\n'
        'variable "environment" { default = "test" }\n'
        'variable "phase2_glue_jobs" { default = {} }\n'
        f'variable "bucket_arn" {{ default = "{BUCKET}" }}\n'
        f"""variable "bronze_incremental" {{
          default = {{
            artifact_keys = {json.dumps([SCRIPT, ZIP])}
            log_group_arns = [
              "arn:aws:logs:us-east-2:{ACCOUNT}:log-group:/aws-glue/jobs/test/error",
              "arn:aws:logs:us-east-2:{ACCOUNT}:log-group:/aws-glue/jobs/test/output",
            ]
          }}
        }}
        """
    )
    # Use the security module input expressions wired by the root module.
    main = (INFRA / "main.tf").read_text()
    security = block_body(main, 'module "security"')
    for field in ("output_prefixes", "temp_prefix", "etl_control_table_arn"):
        (value,) = re.findall(rf"^\s*{field}\s*= (.+)$", security, re.MULTILINE)
        config = config.replace(f"var.bronze_incremental.{field}", value)
    (landing_arn,) = re.findall(
        r"^\s*batch_control_table_arn\s*= (.+)$", security, re.MULTILINE
    )
    config = config.replace("var.batch_control_table_arn", landing_arn)
    config = config.replace("aws_dynamodb_table.batch_control.arn", json.dumps(LANDING))
    config = config.replace("aws_dynamodb_table.etl_batches.arn", json.dumps(ETL))

    return terraform_expression(
        tmp_path_factory.mktemp("bronze-policy"), config, "local.statements"
    )


def condition_matches(condition, context):
    test, variable, expected = (
        condition["test"],
        condition["variable"],
        condition["values"],
    )
    actual = context.get(variable)
    if test == "Null":
        return str(not actual).lower() in expected
    if test == "ForAllValues:StringEquals":
        return all(value in expected for value in actual or [])
    if test == "StringEquals":
        return actual is not None and actual in expected
    if test == "NumericEquals":
        try:
            return actual is not None and float(actual) in [
                float(value) for value in expected
            ]
        except (TypeError, ValueError):
            return False
    if test == "StringLike":
        return actual is not None and any(glob_matches(actual, p) for p in expected)
    raise AssertionError(f"Unsupported condition {test}")


def decision(policy, action, resource, **context):
    """Check this policy's literal globs and conditions, locally."""
    effects = set()
    for statement in policy:
        assert set(statement) <= {"sid", "actions", "resources", "conditions", "effect"}
        if (
            any(glob_matches(action.lower(), a.lower()) for a in statement["actions"])
            and any(glob_matches(resource, p) for p in statement["resources"])
            and all(condition_matches(c, context) for c in statement["conditions"])
        ):
            effects.add(statement.get("effect", "Allow"))
    if "Deny" in effects:
        return "explicitDeny"
    return "allowed" if "Allow" in effects else "implicitDeny"


@pytest.mark.parametrize("batch_id", BATCHES)
@pytest.mark.parametrize("table", TABLES)
def test_writer_paths(policy, batch_id, table):
    prefix = output_prefix(batch_id, RUN_ID, table)
    for suffix in (
        "part-00000.parquet",
        "_SUCCESS",
        "_temporary/0/task/part.parquet",
        "",
    ):
        for action in ("GetObject", "PutObject", "AbortMultipartUpload"):
            assert decision(policy, f"s3:{action}", f"{BUCKET}/{prefix}{suffix}") == (
                "allowed"
            )
        assert decision(
            policy, "s3:ListBucket", BUCKET, **{"s3:prefix": prefix + suffix}
        ) == ("allowed")
    assert (
        decision(policy, "s3:GetObject", f"{BUCKET}/{prefix.rstrip('/')}") == "allowed"
    )
    assert (
        decision(policy, "s3:PutObject", f"{BUCKET}/{prefix.rstrip('/')}")
        == "implicitDeny"
    )


@pytest.mark.parametrize("batch_id", BATCHES)
@pytest.mark.parametrize("table", TABLES)
def test_list_table_without_trailing_slash(policy, batch_id, table):
    prefix = output_prefix(batch_id, RUN_ID, table).removesuffix("/")
    context = {"s3:prefix": prefix}
    assert decision(policy, "s3:ListBucket", BUCKET, **context) == "allowed"
    assert (
        decision(policy, "s3:ListBucket", BUCKET + "-other", **context)
        == "implicitDeny"
    )


@pytest.mark.parametrize(
    "prefix",
    [
        "bronze/",
        "bronze/incremental/",
        "bronze/incremental/lote=01/",
        "bronze/incremental/lote=02/",
        "bronze/incremental/lote=01/runs/",
        "bronze/incremental/lote=02/runs/",
        RUN,
        "bronze/incremental/lote=02/runs/" + RUN_ID + "/",
    ],
)
def test_authorized_ancestor_probes_require_exact_context(policy, prefix):
    context = {"s3:prefix": prefix, "s3:delimiter": "/", "s3:max-keys": "1"}
    assert decision(policy, "s3:ListBucket", BUCKET, **context) == "allowed"
    for bad in (
        {**context, "s3:delimiter": "-"},
        {key: value for key, value in context.items() if key != "s3:delimiter"},
        {**context, "s3:max-keys": "2"},
        {key: value for key, value in context.items() if key != "s3:max-keys"},
    ):
        assert decision(policy, "s3:ListBucket", BUCKET, **bad) == "implicitDeny"
    assert (
        decision(policy, "s3:ListBucket", BUCKET + "-other", **context)
        == "implicitDeny"
    )


@pytest.mark.parametrize(
    "prefix",
    [
        "",
        "bronze/other/",
        "bronze/incremental/lote=03/",
        "bronze/incremental/lote=03/runs/" + RUN_ID + "/",
    ],
)
def test_ancestor_probes_reject_unapproved_prefixes(policy, prefix):
    context = {"s3:prefix": prefix, "s3:delimiter": "/", "s3:max-keys": "1"}
    assert decision(policy, "s3:ListBucket", BUCKET, **context) == "implicitDeny"
    for action in ("PutObject", "AbortMultipartUpload", "DeleteObject"):
        assert decision(policy, f"s3:{action}", f"{BUCKET}/{prefix}") == "implicitDeny"


@pytest.mark.parametrize(
    "prefix",
    [
        "",
        "/",
        "bronze",
        "bronze/",
        "bronze/incremental",
        "bronze/incremental/",
        "bronze/incremental/lote=01",
        "bronze/incremental/lote=01/",
        "bronze/incremental/lote=01/runs",
        "bronze/incremental/lote=01/runs/",
        RUN.rstrip("/"),
        RUN,
        RUN + "_temporary/0/",
        RUN + f".staging-{RUN_ID}/",
        RUN + "fuente=client",
        RUN + "fuente=cliente-copy/",
        RUN + "fuente=cliente-copy",
        RUN + "fuente=other/",
        RUN + "fuente=other",
        RUN + "fuente=Cliente/",
        RUN + "fuente=Cliente",
        TABLE.rstrip("/") + "_$folder$",
        "artifacts/temp",
        "artifacts/temp/",
        TEMP.replace("incremental/", "incremental-extra/"),
        "artifacts/temp/silver/",
        "bronze/incremental/lote=01-alt/runs/" + RUN_ID + "/fuente=cliente/",
        "bronze/incremental/lote=01-alt/runs/" + RUN_ID + "/fuente=cliente",
        "bronze/incremental/lote=03/runs/" + RUN_ID + "/fuente=cliente/",
        "bronze/incremental/lote=03/runs/" + RUN_ID + "/fuente=cliente",
        f"bronze/fuente=cliente/lote=01/.staging-{RUN_ID}/",
    ],
)
def test_outside_output_prefixes(policy, prefix):
    assert (
        decision(policy, "s3:ListBucket", BUCKET, **{"s3:prefix": prefix})
        == "implicitDeny"
    )
    key = f"{prefix.rstrip('/')}/part.parquet" if prefix else "part.parquet"
    assert decision(policy, "s3:PutObject", f"{BUCKET}/{key}") == "implicitDeny"


def test_temporary_and_literal_prefixes(policy):
    for prefix in (TEMP, TEMP + "attempt/0/", TABLE + "../fuente=other/"):
        assert (
            decision(policy, "s3:ListBucket", BUCKET, **{"s3:prefix": prefix})
            == "allowed"
        )
        assert (
            decision(policy, "s3:PutObject", f"{BUCKET}/{prefix}part.parquet")
            == "allowed"
        )
    temp_root = TEMP.removesuffix("/")
    assert (
        decision(policy, "s3:ListBucket", BUCKET, **{"s3:prefix": temp_root})
        == "implicitDeny"
    )
    assert decision(policy, "s3:PutObject", f"{BUCKET}/{temp_root}") == "implicitDeny"
    assert decision(policy, "s3:ListBucket", BUCKET) == "implicitDeny"
    assert (
        decision(policy, "s3:ListBucket", BUCKET + "-other", **{"s3:prefix": TABLE})
        == "implicitDeny"
    )
    assert (
        decision(policy, "s3:PutObject", f"{BUCKET}-other/{TABLE}part.parquet")
        == "implicitDeny"
    )
    assert (
        decision(policy, "s3:PutObject", f"{BUCKET}/{RUN}fuente=other/part.parquet")
        == "implicitDeny"
    )
    for parent in (RUN.rstrip("/"), TEMP.rstrip("/")):
        assert decision(policy, "s3:GetObject", f"{BUCKET}/{parent}") == "implicitDeny"


@pytest.mark.parametrize(
    ("run_id", "table_access", "manifest_access"),
    [
        (RUN_ID, "allowed", "allowed"),
        ("g" * 32, "allowed", "allowed"),
        ("a" * 15 + "/" + "b" * 16, "allowed", "explicitDeny"),
        ("/" + "a" * 31, "allowed", "explicitDeny"),
        ("a" * 31 + "/", "allowed", "explicitDeny"),
        ("a" * 31, "implicitDeny", "implicitDeny"),
        ("a" * 33, "implicitDeny", "implicitDeny"),
    ],
)
def test_run_id_glob_and_writer_validation(
    policy, run_id, table_access, manifest_access
):
    prefix = f"bronze/incremental/lote=01/runs/{run_id}/"
    for suffix in ("fuente=cliente", "fuente=cliente/"):
        assert (
            decision(policy, "s3:ListBucket", BUCKET, **{"s3:prefix": prefix + suffix})
            == table_access
        )
    assert (
        decision(policy, "s3:PutObject", f"{BUCKET}/{prefix}fuente=cliente/_SUCCESS")
        == table_access
    )
    for action in ("PutObject", "GetObjectVersion"):
        assert (
            decision(policy, f"s3:{action}", f"{BUCKET}/{prefix}{MANIFEST}")
            == manifest_access
        )
    if run_id == RUN_ID:
        assert output_prefix("lote_01", run_id, "cliente").startswith(prefix)
    else:
        with pytest.raises(ValueError, match="Invalid execution identifier"):
            output_prefix("lote_01", run_id, "cliente")


@pytest.mark.parametrize("batch_id", BATCHES)
def test_manifest_contract(policy, batch_id):
    prefix = output_prefix(batch_id, RUN_ID, "cliente").removesuffix("fuente=cliente/")
    manifest = f"{BUCKET}/{prefix}{MANIFEST}"
    assert decision(policy, "s3:PutObject", manifest) == "allowed"
    assert decision(policy, "s3:GetObjectVersion", manifest) == "allowed"
    assert decision(policy, "s3:GetObject", manifest) == "implicitDeny"
    assert decision(policy, "s3:PutObject", manifest + ".bak") == "implicitDeny"
    assert (
        decision(policy, "s3:PutObject", f"{BUCKET}/{prefix}fuente=cliente/{MANIFEST}")
        == "explicitDeny"
    )
    reserved = manifest.replace(f"lote={batch_id[-2:]}", "lote=03")
    assert decision(policy, "s3:PutObject", reserved) == "implicitDeny"
    assert decision(policy, "s3:GetObjectVersion", reserved) == "implicitDeny"


@pytest.mark.parametrize("batch_id", BATCHES)
def test_landing_is_read_only_and_versioned(policy, batch_id):
    number = batch_id[-2:]
    keys = [expected_source_key(batch_id, name) for name in EXPECTED_FILES[number]]
    for key in [*keys, expected_manifest_key(number)]:
        resource = f"{BUCKET}/{key}"
        assert decision(policy, "s3:GetObjectVersion", resource) == "allowed"
        for action in ("GetObject", "PutObject", "DeleteObject", "DeleteObjectVersion"):
            assert decision(policy, f"s3:{action}", resource) == "implicitDeny"
        assert (
            decision(policy, "s3:GetObjectVersion", resource + ".bak") == "implicitDeny"
        )
        assert (
            decision(
                policy,
                "s3:GetObjectVersion",
                resource.replace(f"lote={number}", "lote=03"),
            )
            == "implicitDeny"
        )


def test_artifact_and_output_access(policy):
    for key in (SCRIPT, ZIP):
        assert decision(policy, "s3:GetObject", f"{BUCKET}/{key}") == "allowed"
        for action in ("PutObject", "GetObjectVersion"):
            assert decision(policy, f"s3:{action}", f"{BUCKET}/{key}") == "implicitDeny"
        assert (
            decision(
                policy, "s3:GetObject", f"{BUCKET}/{key.replace('reviewed', 'other')}"
            )
            == "implicitDeny"
        )
    for key in (
        TABLE + "part.parquet",
        TABLE + "_temporary/0/task/part.parquet",
        RUN + MANIFEST,
        TEMP + "_temporary/part",
    ):
        for action in (
            "DeleteObject",
            "DeleteObjectVersion",
            "ListMultipartUploadParts",
        ):
            assert decision(policy, f"s3:{action}", f"{BUCKET}/{key}") == "implicitDeny"
    assert decision(policy, "s3:ListBucketMultipartUploads", BUCKET) == "implicitDeny"
    assert (
        decision(policy, "s3:GetObjectVersion", f"{BUCKET}/{TABLE}part.parquet")
        == "implicitDeny"
    )
    assert (
        decision(policy, "s3:ListBucket", BUCKET, **{"s3:prefix": SCRIPT})
        == "implicitDeny"
    )
    for action in ("GetBucketLocation", "GetBucketVersioning"):
        assert decision(policy, f"s3:{action}", BUCKET) == "allowed"
        assert decision(policy, f"s3:{action}", BUCKET + "-other") == "implicitDeny"


@pytest.mark.parametrize("keys", [["lote_01"], ["lote_02"], BATCHES])
def test_dynamodb_resources_and_leading_keys(policy, keys):
    context = {"dynamodb:LeadingKeys": keys}
    assert decision(policy, "dynamodb:GetItem", LANDING, **context) == "allowed"
    assert decision(policy, "dynamodb:GetItem", ETL, **context) == "allowed"
    assert decision(policy, "dynamodb:PutItem", ETL, **context) == "allowed"
    assert decision(policy, "dynamodb:PutItem", LANDING, **context) == "implicitDeny"
    assert (
        decision(policy, "dynamodb:PutItem", ETL + "-other", **context)
        == "implicitDeny"
    )
    for action in ("DeleteItem", "UpdateItem", "Scan", "BatchWriteItem"):
        assert decision(policy, f"dynamodb:{action}", ETL, **context) == "implicitDeny"


@pytest.mark.parametrize(
    "keys", [None, [], [""], ["lote_03"], ["lote_01", "lote_03"], ["lote_01-extra"]]
)
def test_dynamodb_rejects_missing_and_unapproved_keys(policy, keys):
    context = {} if keys is None else {"dynamodb:LeadingKeys": keys}
    assert decision(policy, "dynamodb:GetItem", LANDING, **context) == "implicitDeny"
    assert decision(policy, "dynamodb:GetItem", ETL, **context) == "implicitDeny"
    assert decision(policy, "dynamodb:PutItem", ETL, **context) == "implicitDeny"


def glue_config():
    main = (INFRA / "main.tf").read_text()
    locals_source = (INFRA / "locals.tf").read_text()
    variables = (INFRA / "variables.tf").read_text()
    glue = block_body(main, 'module "glue"')
    job = block_body(
        (INFRA / "modules/glue/phase2.tf").read_text(),
        'resource "aws_glue_job" "phase2"',
    )
    (module_inputs,) = re.findall(
        r"^  (phase2_jobs = .*?^  })\n\n  depends_on", glue, re.MULTILINE | re.DOTALL
    )
    (arguments,) = re.findall(
        r"^  (non_overridable_arguments = merge\(.*?^  \))$",
        job,
        re.MULTILINE | re.DOTALL,
    )
    (for_each,) = re.findall(r"^  for_each = (.+)$", job, re.MULTILINE)
    (location,) = re.findall(
        r"^    script_location = (.+)$", block_body(job, "command"), re.MULTILINE
    )
    config = f"""
    locals {{
      {block_body(locals_source, "locals")}
      {module_inputs}
      instances = {for_each}
      effective_jobs = {{
        for name, configuration in local.instances : name => {{
          {arguments}
          script_location = {location}
        }}
      }}
    }}
    """
    config += "\n".join(
        block[0]
        for name in (
            "project_name",
            "environment",
            "phase2_glue_jobs",
        )
        for block in formatted_blocks(variables, f'variable "{name}"')
    )
    # Stub resource references, leaving defaults, validations and wiring intact.
    references = {
        "data.aws_caller_identity.current.account_id": json.dumps(ACCOUNT),
        "module.security.glue_role_name": '"historical-role"',
        "module.security.bronze_incremental_role_arn": '"incremental-role"',
        "aws_iam_role.silver_gold[name].arn": '"managed-publication-role"',
        "local.silver_gold_jobs": "{}",
        "local.silver_release_jobs": "{}",
        "local.gold_release_jobs": "{}",
        "local.silver_gold_temp": "{}",
        "var.silver_gold_arguments": "{}",
        "var.silver_gold_control_enabled": "false",
        "module.storage.bucket_name": json.dumps(BUCKET.split(":::")[1]),
        "aws_dynamodb_table.batch_control.name": '"test-batches"',
        "aws_dynamodb_table.etl_batches.name": '"test-etl-batches"',
        "var.bucket_name": json.dumps(BUCKET.split(":::")[1]),
        "var.phase2_jobs": "local.phase2_jobs",
        "var.bronze_incremental_arguments": "local.bronze_incremental_arguments",
        "each.key": "name",
        "each.value": "configuration",
    }
    for ref, value in references.items():
        config = config.replace(ref, value)
    return config


@pytest.mark.parametrize("use_example", [False, True])
def test_glue_jobs_disabled(tmp_path, use_example):
    if use_example:
        sample = (INFRA / "terraform.tfvars.example").read_text()
        (settings,) = re.findall(
            r"^phase2_glue_jobs = \{.*?^}", sample, re.MULTILINE | re.DOTALL
        )
        (tmp_path / "example.auto.tfvars").write_text(settings)

    assert terraform_expression(
        tmp_path,
        glue_config(),
        "{jobs = local.effective_jobs, role = local.bronze_incremental_enabled}",
    ) == {"jobs": {}, "role": False}


def test_glue_protected_arguments(tmp_path):
    example = {
        "bronze-incremental": {"enabled": True, "script_key": SCRIPT, "zip_key": ZIP}
    }
    # Terraform accepts JSON input variables. This only renders a synthetic map.
    (tmp_path / "test.auto.tfvars.json").write_text(
        json.dumps({"phase2_glue_jobs": example})
    )
    jobs = terraform_expression(tmp_path, glue_config(), "local.effective_jobs")
    assert set(jobs) == {"bronze-incremental"}
    job = jobs["bronze-incremental"]
    protected = job["non_overridable_arguments"]
    bucket = BUCKET.split(":::")[1]
    assert protected == {
        "--bucket": bucket,
        "--control-table": "test-batches",
        "--etl-control-table": "test-etl-batches",
        "--custom-logGroup-prefix": (
            "/aws-glue/jobs/ceiba-retail-lakehouse-dev-bronze-incremental"
        ),
        "--scriptLocation": f"s3://{bucket}/{SCRIPT}",
        "--job-language": "python",
        "--job-bookmark-option": "job-bookmark-disable",
        "--enable-spark-ui": "false",
        "--extra-py-files": f"s3://{bucket}/{ZIP}",
        "--TempDir": f"s3://{bucket}/{TEMP}",
    }
    assert job["script_location"] == protected["--scriptLocation"]
    assert protected.keys().isdisjoint(RUN_ARGUMENTS)

    application_args = RUN_ARGUMENTS | {
        name: protected[name]
        for name in ("--bucket", "--control-table", "--etl-control-table")
    }
    args = [value for item in application_args.items() for value in item]
    assert vars(parse_args(args)) == {
        name[2:].replace("-", "_"): value for name, value in application_args.items()
    } | {"september_approval_sha256": None}
    with pytest.raises(SystemExit):
        parse_args([*args, "--september-approval-sha256", "b" * 64])
    for name in application_args:
        remaining = [
            value
            for item in application_args.items()
            if name != item[0]
            for value in item
        ]
        with pytest.raises(SystemExit):
            parse_args(remaining)


@pytest.mark.parametrize(
    ("job_name", "overrides", "message"),
    [
        ("bronze-incremental", {"arguments": {"--TempDir": "other"}}, "allowlist"),
        ("bronze-incremental", {"arguments": {"--conf": "other"}}, "allowlist"),
        (
            "bronze-incremental",
            {"output_prefixes": ["bronze/incremental/lote=03/runs"]},
            "two approved Bronze incremental run prefixes",
        ),
        ("bronze-incremental", {"script_key": SCRIPT + "*"}, "needs a .py script"),
        (
            "bronze-incremental",
            {"zip_key": ZIP.replace("reviewed", "other")},
            "needs a .py script",
        ),
        (
            "silver",
            {"role_arn": f"arn:aws:iam::{ACCOUNT}:role/test-silver"},
            "Omit role_arn",
        ),
        (
            "gold",
            {"role_arn": f"arn:aws:iam::{ACCOUNT}:role/test-gold"},
            "Omit role_arn",
        ),
    ],
)
def test_terraform_rejects_unapproved_glue_options(
    tmp_path, job_name, overrides, message
):
    job = {
        "enabled": True,
        "script_key": SCRIPT.replace("bronze-incremental", job_name),
        "zip_key": ZIP.replace("bronze-incremental", job_name),
    } | overrides
    (tmp_path / "test.auto.tfvars.json").write_text(
        json.dumps({"phase2_glue_jobs": {job_name: job}})
    )
    # Terraform console can report variable validation as a warning and exit 0.
    result = terraform_console(
        tmp_path, glue_config(), "local.effective_jobs", plan=True
    )
    assert result.returncode != 0
    assert message in " ".join(result.stderr.split()), result.stderr
