"""Offline checks for the synthetic Glue writer and its separate IAM policy."""

import json
import re
import shutil
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest
import test_bronze_incremental_iam as iam_checks

from scripts.diagnostics.emrfs import emrfs_diagnostic as diagnostic

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "infrastructure/emrfs-diagnostic.tf"
LOGGING = REPO / "infrastructure/emrfs-diagnostic-logging.tf"
ACCOUNT = "123456789012"
BUCKET = "ceiba-test-emrfs-source"
BUCKET_ARN = f"arn:aws:s3:::{BUCKET}"
LOG_BUCKET_ARN = "arn:aws:s3:::ceiba-test-emrfs-logs"
REVISION = "a" * 64
RUN = f"{diagnostic.ROOT}/bronze/incremental/lote=01/runs/{'b' * 32}"
TABLE = f"{RUN}/fuente=cliente"
TEMP = f"{diagnostic.ROOT}/artifacts/temp/bronze-incremental"
STATIC_ANCESTORS = (
    "artifacts/",
    "artifacts/diagnostics/",
    "artifacts/diagnostics/emrfs/",
    "artifacts/diagnostics/emrfs/bronze/",
    "artifacts/diagnostics/emrfs/bronze/incremental/",
    "artifacts/diagnostics/emrfs/bronze/incremental/lote=01/",
    "artifacts/diagnostics/emrfs/bronze/incremental/lote=01/runs/",
)
ANCESTORS = (*STATIC_ANCESTORS, f"{RUN}/")
bronze_policy = iam_checks.policy


def test_uuid_and_synthetic_parquet_write(monkeypatch, capsys):
    session = Mock()
    spark = session.builder.appName.return_value.getOrCreate.return_value
    pyspark = ModuleType("pyspark")
    sql = ModuleType("pyspark.sql")
    sql.SparkSession = session
    monkeypatch.setitem(sys.modules, "pyspark", pyspark)
    monkeypatch.setitem(sys.modules, "pyspark.sql", sql)
    monkeypatch.setattr(sys, "argv", ["job.py", "--diagnostic-bucket", BUCKET])
    monkeypatch.setattr(diagnostic, "report_runtime", Mock())

    for _ in range(2):
        assert diagnostic.main() == 0

    data = spark.range.return_value.selectExpr.return_value
    writer = data.write.mode.return_value
    paths = [call.args[0] for call in writer.parquet.call_args_list]
    assert len(set(paths)) == 2
    assert all(
        re.fullmatch(
            rf"s3://{BUCKET}/{diagnostic.ROOT}/bronze/incremental/lote=01/runs/"
            r"[a-f0-9]{32}/fuente=cliente/",
            path,
        )
        for path in paths
    )
    spark.range.assert_called_with(0, 32, numPartitions=4)
    data.write.mode.assert_called_with("errorifexists")
    assert not spark.read.called
    assert spark.stop.call_count == 2
    events = [
        json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()
    ]
    assert (
        events
        == [
            "diagnostic_started",
            "parquet_write_started",
            "parquet_write_finalized",
            "diagnostic_finished",
        ]
        * 2
    )


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--diagnostic-bucket", "s3://unexpected-secret/path"],
        ["--diagnostic-buck", BUCKET],
        ["--diagnostic-bucket", BUCKET, "--diagnostic-path=unexpected-secret"],
        ["--diagnostic-bucket", BUCKET, "--diagnostic-bucket", BUCKET],
    ],
)
def test_invalid_arguments_hide_submitted_values(args, capsys):
    with pytest.raises(SystemExit, match="2"):
        diagnostic.parse_args(args)
    assert capsys.readouterr().err == "Invalid diagnostic arguments\n"


def test_glue_arguments_and_runtime_redaction():
    assert (
        diagnostic.parse_args(["--JOB_NAME", "name", f"--diagnostic-bucket={BUCKET}"])
        == BUCKET
    )
    with pytest.raises(ValueError, match="Invalid diagnostic destination"):
        diagnostic.output_uri(BUCKET, "../other")
    assert diagnostic.safe_setting(None) is None
    assert diagnostic.safe_setting("false") == "false"
    fs_class = "com.amazon.ws.emr.hadoop.fs.EmrFileSystem"
    assert diagnostic.safe_setting(fs_class) == fs_class
    assert diagnostic.safe_setting("eyJhbGciOi.payload.signature") == "[redacted]"
    assert diagnostic.safe_setting("https://bucket/?secret=example") == "[redacted]"


def test_runtime_reports_only_allowlisted_properties(capsys):
    spark = Mock(version="3.5.4")
    jvm = spark.sparkContext._jvm
    hadoop = spark._jsparkSession.sessionState.return_value.newHadoopConf.return_value
    sql_options = spark._jsparkSession.conf.return_value.getAll.return_value
    protocol = diagnostic.SPARK_PROPERTIES[0]
    protocol_class = (
        "org.apache.spark.sql.execution.datasources.SQLHadoopMapReduceCommitProtocol"
    )
    sql_options.contains.side_effect = lambda key: key == diagnostic.SPARK_PROPERTIES[1]
    spark.conf.get.side_effect = lambda key, *default: (
        protocol_class if key == protocol and not default else None
    )
    hadoop.getRaw.return_value = None
    hadoop.get.return_value = None
    hadoop.getInt.return_value = 2
    hadoop.getBoolean.return_value = True
    jvm.org.apache.hadoop.util.VersionInfo.getVersion.return_value = "3.4.1"
    fs = jvm.org.apache.hadoop.fs.FileSystem
    fs_class = "com.amazon.ws.emr.hadoop.fs.EmrFileSystem"
    fs.getFileSystemClass.return_value.getName.return_value = fs_class
    factory = jvm.org.apache.hadoop.mapreduce.lib.output.PathOutputCommitterFactory
    factory_class = factory.getCommitterFactory.return_value.getClass.return_value
    factory_class.getName.return_value = (
        "org.apache.hadoop.mapreduce.lib.output.FileOutputCommitterFactory"
    )

    diagnostic.report_runtime(spark, f"s3://{BUCKET}/{TABLE}/")

    runtime, resolved = map(json.loads, capsys.readouterr().out.splitlines())
    assert runtime["spark_commit_protocol"] == protocol_class
    assert runtime["spark"][protocol] == {"defined": False, "value": None}
    assert set(runtime["spark"]) == set(diagnostic.SPARK_PROPERTIES)
    assert set(runtime["hadoop"]) == set(diagnostic.HADOOP_PROPERTIES)
    assert runtime["file_committer_algorithm"] == 2
    assert runtime["file_committer_marks_success"] is True
    assert resolved == {"event": "filesystem_resolved", "implementation": fs_class}
    fs.getFileSystemClass.assert_called_once_with("s3", hadoop)
    hadoop.getClassByName.assert_not_called()


def render_policy(source, header, replacements):
    body = iam_checks.block_body(source, header)
    (expression,) = re.search(
        r"^  policy = (jsonencode\(\{.*?^  \}\))$", body, re.M | re.S
    ).groups()
    for old, new in replacements.items():
        expression = expression.replace(old, new)
    return expression


@pytest.fixture(scope="module")
def design(tmp_path_factory):
    source = SOURCE.read_text()
    logging = LOGGING.read_text()
    selectors = {}
    for resource, body in re.findall(
        r'^resource "(aws_[a-z0-9_]+)" "emrfs_diagnostic(?:_[a-z]+)?" \{\n(.*?)^\}',
        source + "\n" + logging,
        re.M | re.S,
    ):
        (kind, selector) = re.search(
            r"^  (for_each|count) += (.+)$", body, re.M
        ).groups()
        selectors[resource] = f"length({selector})" if kind == "for_each" else selector

    role_policy = render_policy(
        source,
        'resource "aws_iam_role_policy" "emrfs_diagnostic"',
        {
            "aws_cloudwatch_log_group.emrfs_diagnostic": (
                f'[{{ arn = "arn:aws:logs:us-east-2:{ACCOUNT}:'
                'log-group:probe/error" }]'
            ),
        },
    )
    source_arn = 'aws_s3_bucket.emrfs_diagnostic["source"].arn'
    delivery_policy = render_policy(
        logging,
        'resource "aws_s3_bucket_policy" "emrfs_diagnostic_logs"',
        {
            source_arn: json.dumps(BUCKET_ARN),
            'aws_s3_bucket.emrfs_diagnostic["logs"].arn': json.dumps(LOG_BUCKET_ARN),
            "data.aws_caller_identity.current.account_id": json.dumps(ACCOUNT),
        },
    )

    config = (
        'variable "aws_region" { default = "us-east-2" }\n'
        'variable "emrfs_diagnostic" {\n'
        + iam_checks.block_body(source, 'variable "emrfs_diagnostic"')
        + "\n}\nlocals {\n"
        + iam_checks.block_body(source, "locals").replace(
            source_arn, json.dumps(BUCKET_ARN)
        )
        + "\n"
        + iam_checks.block_body(logging, "locals")
        + '\nname_prefix = "ceiba-test"\n'
        + f"\nrendered_policy = {role_policy}\n"
        + f"delivery_policy = {delivery_policy}\n}}\n"
    )
    resources = (
        "{" + ",".join(f"{key} = {value}" for key, value in selectors.items()) + "}"
    )
    directory = tmp_path_factory.mktemp("emrfs-policy")
    disabled = iam_checks.terraform_expression(directory, config, resources)
    phases = {}
    for phase in ("capture", "pilot", "drain", "retain-source"):
        phased_config = config.replace(
            "default  = {}",
            f'default = {{ phase = "{phase}", artifact_release = "{REVISION}" }}',
        )
        phases[phase] = iam_checks.terraform_expression(
            directory,
            phased_config,
            f"{{ resources = {resources}, "
            "statements = jsondecode(local.rendered_policy).Statement, "
            "delivery = jsondecode(local.delivery_policy).Statement }",
        )
    return disabled, phases


def test_disabled_by_default_and_fixed_glue_settings(design):
    disabled, phases = design
    assert set(disabled.values()) == {0}
    assert {
        key: count
        for key, count in phases["pilot"]["resources"].items()
        if not key.startswith("aws_s3")
    } == {
        "aws_cloudwatch_log_group": 2,
        "aws_glue_job": 1,
        "aws_iam_role": 1,
        "aws_iam_role_policy": 1,
    }
    job = iam_checks.block_body(
        SOURCE.read_text(), 'resource "aws_glue_job" "emrfs_diagnostic"'
    )
    for key, expected in {
        "glue_version": '"5.0"',
        "worker_type": '"G.1X"',
        "number_of_workers": "2",
        "timeout": "5",
        "max_retries": "0",
        "max_concurrent_runs": "1",
    }.items():
        assert re.search(rf"^ +{key} += {expected}$", job, re.M)
    protected = iam_checks.block_body(job, "non_overridable_arguments =")
    assert 'aws_s3_bucket.emrfs_diagnostic["source"].id' in protected
    assert not {"--extra-files", "--extra-jars", "--conf"} & set(
        re.findall(r'"(--[A-Za-z-]+)"', protected)
    )


def test_logging_can_be_probed_before_glue_and_drained_before_removal(design):
    _, phases = design
    expected = {
        "capture": (12, 2, 1, 0),
        "pilot": (17, 2, 1, 1),
        "drain": (11, 2, 0, 0),
        "retain-source": (5, 1, 0, 0),
    }
    for phase, (total, buckets, logging, job) in expected.items():
        resources = phases[phase]["resources"]
        assert sum(resources.values()) == total
        assert resources["aws_s3_bucket"] == buckets
        assert resources["aws_s3_bucket_logging"] == logging
        assert resources["aws_glue_job"] == job


def test_logging_policy_and_bucket_safeguards(design):
    _, phases = design
    (delivery,) = phases["capture"]["delivery"]
    assert delivery == {
        "Sid": "DeliverDiagnosticSourceAccessLogs",
        "Effect": "Allow",
        "Principal": {"Service": "logging.s3.amazonaws.com"},
        "Action": "s3:PutObject",
        "Resource": f"{LOG_BUCKET_ARN}/server-access/*",
        "Condition": {
            "ArnEquals": {"aws:SourceArn": BUCKET_ARN},
            "StringEquals": {"aws:SourceAccount": ACCOUNT},
        },
    }
    config = LOGGING.read_text()
    logging = iam_checks.block_body(
        config, 'resource "aws_s3_bucket_logging" "emrfs_diagnostic"'
    )
    assert re.search(
        r'^  bucket += aws_s3_bucket\.emrfs_diagnostic\["source"\]\.id$', logging, re.M
    )
    assert re.search(
        r'^  target_bucket += aws_s3_bucket\.emrfs_diagnostic\["logs"\]\.id$',
        logging,
        re.M,
    )
    assert "force_destroy = false" in config
    for flag in (
        "block_public_acls",
        "block_public_policy",
        "ignore_public_acls",
        "restrict_public_buckets",
    ):
        assert re.search(rf"^  {flag} += true$", config, re.M)
    assert 'object_ownership = "BucketOwnerEnforced"' in config
    assert 'sse_algorithm = "AES256"' in config
    assert "days = 3" in config


@pytest.fixture
def statements(design):
    return design[1]["pilot"]["statements"]


def test_list_policy_matches_relocated_bronze(statements, bronze_policy):
    (actual,) = [
        statement
        for statement in statements
        if statement["Sid"] == "ListDiagnosticOutputAndTemporaryPrefixes"
    ]
    (original,) = [
        statement
        for statement in bronze_policy
        if statement.get("sid") == "ListJobOutputAndTemporaryPrefixes"
    ]
    assert actual["Effect"] == original.get("effect", "Allow") == "Allow"
    assert actual["Action"] == original["actions"] == ["s3:ListBucket"]
    assert actual["Resource"] == [BUCKET_ARN]
    (original_condition,) = original["conditions"]
    assert actual["Condition"] == {
        original_condition["test"]: {
            original_condition["variable"]: [
                f"{diagnostic.ROOT}/{prefix}" for prefix in original_condition["values"]
            ]
        }
    }


def condition_matches(operator, actual, expected):
    if actual is None:
        return False
    if operator == "StringEquals":
        return actual == expected
    if operator == "StringLike":
        return iam_checks.glob_matches(actual, expected)
    if operator == "NumericEquals":
        try:
            return Decimal(str(actual)) == Decimal(str(expected))
        except InvalidOperation:
            return False
    raise ValueError(f"Unsupported IAM condition operator: {operator}")


def allowed(
    statements, action, resource, prefix=None, *, delimiter=None, max_keys=None
):
    context = {"s3:prefix": prefix, "s3:delimiter": delimiter, "s3:max-keys": max_keys}
    effects = set()
    for statement in statements:
        if not any(
            iam_checks.glob_matches(action.lower(), pattern.lower())
            for pattern in statement["Action"]
        ) or not any(
            iam_checks.glob_matches(resource, p) for p in statement["Resource"]
        ):
            continue
        conditions = statement.get("Condition", {})
        unsupported = conditions.keys() - {
            "StringEquals",
            "StringLike",
            "NumericEquals",
        }
        if unsupported:
            raise ValueError(
                f"Unsupported IAM condition operators: {sorted(unsupported)}"
            )
        if all(
            any(
                condition_matches(operator, context.get(key), value)
                for value in (expected if isinstance(expected, list) else [expected])
            )
            for operator, entries in conditions.items()
            for key, expected in entries.items()
        ):
            effects.add(statement["Effect"])
    return "Allow" in effects and "Deny" not in effects


def test_probe_statements_match_exact_scope(statements):
    probe = {
        "Effect": "Allow",
        "Action": ["s3:ListBucket"],
        "Resource": [BUCKET_ARN],
    }
    assert [
        statement for statement in statements if statement["Sid"].startswith("Probe")
    ] == [
        {
            **probe,
            "Sid": "ProbeDiagnosticOutputAncestors",
            "Condition": {
                "StringEquals": {
                    "s3:delimiter": "/",
                    "s3:prefix": list(STATIC_ANCESTORS),
                },
                "NumericEquals": {"s3:max-keys": "1"},
            },
        },
        {
            **probe,
            "Sid": "ProbeDiagnosticOutputRunAncestor",
            "Condition": {
                "StringEquals": {"s3:delimiter": "/"},
                "NumericEquals": {"s3:max-keys": "1"},
                "StringLike": {"s3:prefix": f"{STATIC_ANCESTORS[-1]}{'?' * 32}/"},
            },
        },
    ]


def test_allowed_rejects_unmodeled_operators():
    statement = {
        "Effect": "Allow",
        "Action": ["s3:ListBucket"],
        "Resource": [BUCKET_ARN],
        "Condition": {
            "StringEquals": {"s3:delimiter": "/"},
            "NumericLessThanEquals": {"s3:max-keys": "1"},
        },
    }
    with pytest.raises(ValueError, match="NumericLessThanEquals"):
        allowed([statement], "s3:ListBucket", BUCKET_ARN)


@pytest.mark.parametrize("prefix", ANCESTORS)
def test_ancestor_probes_require_exact_request(statements, prefix):
    assert allowed(
        statements, "s3:ListBucket", BUCKET_ARN, prefix, delimiter="/", max_keys=1
    )
    assert allowed(
        statements, "s3:ListBucket", BUCKET_ARN, prefix, delimiter="/", max_keys="1"
    )
    for delimiter, max_keys in (
        (None, 1),
        (":", 1),
        ("/", None),
        ("/", 0),
        ("/", 2),
        ("/", 1000),
    ):
        assert not allowed(
            statements,
            "s3:ListBucket",
            BUCKET_ARN,
            prefix,
            delimiter=delimiter,
            max_keys=max_keys,
        )

    for bucket in (LOG_BUCKET_ARN, f"{BUCKET_ARN}-other"):
        assert not allowed(
            statements, "s3:ListBucket", bucket, prefix, delimiter="/", max_keys=1
        )
    for action in (
        "s3:GetObject",
        "s3:GetObjectVersion",
        "s3:PutObject",
        "s3:AbortMultipartUpload",
        "s3:DeleteObject",
        "s3:DeleteObjectVersion",
    ):
        assert not allowed(statements, action, f"{BUCKET_ARN}/{prefix}")
        assert not allowed(statements, action, f"{BUCKET_ARN}/{prefix}marker")


@pytest.mark.parametrize(
    "prefix",
    (
        None,
        "",
        "/",
        "artifacts",
        "artifacts/other/",
        "artifacts/diagnostics/emrfs/releases/",
        f"{RUN}/_temporary/",
        f"{RUN[:-1]}/",
        f"{RUN}b/",
        RUN,
        STATIC_ANCESTORS[-2].replace("lote=01", "lote=03"),
        STATIC_ANCESTORS[-1].replace("lote=01", "lote=03"),
        f"{RUN.replace('lote=01', 'lote=03')}/",
        f"{TABLE.replace('lote=01', 'lote=03')}/",
        f"{RUN.replace('lote=01', 'lote=02')}/",
    ),
)
def test_ancestor_probes_deny_other_prefixes(statements, prefix):
    assert not allowed(
        statements, "s3:ListBucket", BUCKET_ARN, prefix, delimiter="/", max_keys=1
    )


@pytest.mark.parametrize("segment", ("z" * 32, f"{'b' * 15}/{'b' * 16}"))
def test_run_probe_wildcards_match_any_32_characters(statements, segment):
    assert allowed(
        statements,
        "s3:ListBucket",
        BUCKET_ARN,
        f"{STATIC_ANCESTORS[-1]}{segment}/",
        delimiter="/",
        max_keys=1,
    )


def test_only_exact_artifacts_and_synthetic_objects_are_accessible(statements):
    artifact = f"{diagnostic.ROOT}/releases/{REVISION}/emrfs_diagnostic.py"
    assert allowed(statements, "s3:GetObject", f"{BUCKET_ARN}/{artifact}")
    for key in (TABLE + "/part-test.parquet", TEMP + "/temporary-file"):
        for action in ("s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"):
            assert allowed(statements, action, f"{BUCKET_ARN}/{key}")
        for action in ("s3:DeleteObject", "s3:DeleteObjectVersion"):
            assert not allowed(statements, action, f"{BUCKET_ARN}/{key}")

    for key in (
        TABLE.removeprefix(f"{diagnostic.ROOT}/") + "/part-test.parquet",
        "landing/example.csv",
        "silver/example.parquet",
        "gold/example.parquet",
        "artifacts/bronze-incremental/job.py",
        artifact.replace("a" * 64, "c" * 64),
    ):
        for action in ("s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"):
            assert not allowed(statements, action, f"{BUCKET_ARN}/{key}")
    assert not allowed(statements, "s3:PutObject", f"{BUCKET_ARN}/{artifact}")
    assert {action for statement in statements for action in statement["Action"]} == {
        "s3:GetBucketLocation",
        "s3:ListBucket",
        "s3:GetObject",
        "s3:PutObject",
        "s3:AbortMultipartUpload",
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
    }


def test_list_denies_root_parents_markers_and_other_buckets(statements):
    for prefix in (TABLE, f"{TABLE}/", f"{TABLE}/_temporary/", f"{TEMP}/"):
        assert allowed(statements, "s3:ListBucket", BUCKET_ARN, prefix)
        assert not allowed(statements, "s3:ListBucket", BUCKET_ARN + "-other", prefix)
    for prefix in (
        None,
        "",
        "/",
        "artifacts",
        diagnostic.ROOT,
        f"{diagnostic.ROOT}/",
        RUN,
        f"{RUN}/",
        f"{RUN}/_temporary/",
        TEMP,
        f"{TABLE}_$folder$",
        f"{TABLE}-copy/",
        TABLE.removeprefix(f"{diagnostic.ROOT}/"),
    ):
        assert not allowed(statements, "s3:ListBucket", BUCKET_ARN, prefix)


def test_logging_configuration_keeps_raw_clients_off():
    path = REPO / "scripts/diagnostics/emrfs/log4j2.properties"
    config = dict(
        line.split(" = ", 1)
        for line in path.read_text().splitlines()
        if line and not line.startswith("#")
    )
    assert config["name"] == "CeibaEmrfsDiagnostic"
    assert config["rootLogger.level"] == "off"
    assert not any("wire" in value or "headers" in value for value in config.values())
    for name in ("sdk", "shaded", "sdkV2"):
        assert config[f"logger.{name}.level"] == "off"
    assert config["appender.commit.filter.class.onMismatch"] == "DENY"
    assert config["appender.probe.layout.alwaysWriteExceptions"] == "false"


def test_request_handler_captures_allowlisted_fields(tmp_path):
    javac, java = shutil.which("javac"), shutil.which("java")
    if javac is None or java is None:
        pytest.skip("JDK 17 is required for the offline request handler test")

    sdk = "com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws"
    s3 = f"{sdk}.services.s3.model"
    log4j = "org.apache.logging.log4j"
    # The stubs describe the SDK and logger API used by the source. The Glue
    # classloader and the real shaded dependencies must be validated separately.
    sources = {
        f"{sdk}.Request": """
            public interface Request<T> {
                AmazonWebServiceRequest getOriginalRequest();
                java.util.Map<String, java.util.List<String>> getParameters();
            }
        """,
        f"{sdk}.AmazonWebServiceRequest": "public class AmazonWebServiceRequest {}",
        f"{sdk}.Response": "public class Response<T> {}",
        f"{sdk}.AmazonServiceException": """
            public class AmazonServiceException extends RuntimeException {
                public String getErrorCode() { return "AccessDenied"; }
                public int getStatusCode() { return 403; }
                public String getRequestId() { return "XAEZHDGKSV3A2W9Y"; }
                public String getMessage() { return "secret-in-service-error"; }
            }
        """,
        f"{sdk}.handlers.RequestHandler2": f"""
            import {sdk}.*;
            public class RequestHandler2 {{
                public void beforeRequest(Request<?> request) {{}}
                public void afterError(
                    Request<?> request, Response<?> response, Exception error) {{}}
            }}
        """,
        f"{s3}.ListObjectsRequest": f"""
            import {sdk}.AmazonWebServiceRequest;
            public class ListObjectsRequest extends AmazonWebServiceRequest {{}}
        """,
        f"{s3}.ListObjectsV2Request": f"""
            import {sdk}.AmazonWebServiceRequest;
            public class ListObjectsV2Request extends AmazonWebServiceRequest {{}}
        """,
        f"{log4j}.LogManager": """
            public class LogManager {
                public static Logger getLogger(String name) { return new Logger(); }
            }
        """,
        f"{log4j}.Logger": """
            public class Logger {
                public void info(String message, Object... args) {
                    for (Object arg : args) {
                        message = message.replaceFirst("\\\\{\\\\}",
                            java.util.regex.Matcher.quoteReplacement(arg.toString()));
                    }
                    System.out.println(message);
                }
                public void warn(String message) { info(message); }
            }
        """,
        "fixture.Main": f"""
            import {sdk}.*;
            import {sdk}.services.s3.model.*;
            import ceiba.diagnostics.emrfs.ListRequestHandler;
            import java.util.*;
            public class Main {{
                record Probe(AmazonWebServiceRequest getOriginalRequest,
                    Map<String, List<String>> getParameters)
                    implements Request<Object> {{}}
                public static void main(String[] args) {{
                    ListRequestHandler handler = new ListRequestHandler();
                    handler.afterError(new Probe(new ListObjectsV2Request(), Map.of(
                        "prefix", List.of(args[0]), "delimiter", List.of("/"),
                        "max-keys", List.of("1"),
                        "continuation-token", List.of("secret-token")
                    )), null, new AmazonServiceException());
                    handler.beforeRequest(new Probe(new ListObjectsRequest(), Map.of(
                        "prefix", List.of(""), "max-keys", List.of("1234")
                    )));
                    handler.beforeRequest(new Probe(new ListObjectsRequest(), Map.of(
                        "prefix", List.of("artifacts/diagnostics/emrfs/secret-path"),
                        "delimiter", List.of("secret-delimiter")
                    )));
                    handler.beforeRequest(new Probe(
                        new AmazonWebServiceRequest(), Map.of()));
                }}
            }}
        """,
    }
    files = [REPO / "scripts/diagnostics/emrfs/ListRequestHandler.java"]
    for qualified_name, source in sources.items():
        namespace, name = qualified_name.rsplit(".", 1)
        directory = tmp_path / namespace.replace(".", "/")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{name}.java"
        path.write_text(f"package {namespace};\n{source}")
        files.append(path)

    result = subprocess.run(
        [javac, "--release", "17", "-d", tmp_path, *files],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    result = subprocess.run(
        [java, "-cp", tmp_path, "fixture.Main", f"{RUN}/"],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    assert result.stdout.splitlines() == [
        "emrfs_handler_initialized",
        f"emrfs_list phase=error operation=ListObjectsV2 prefix={RUN}/ delimiter=/ "
        "max_keys=1 status=403 error_code=AccessDenied request_id=XAEZHDGKSV3A2W9Y",
        "emrfs_list phase=request operation=ListObjects prefix=empty delimiter=absent "
        "max_keys=1234 status=absent error_code=absent request_id=absent",
        "emrfs_list phase=request operation=ListObjects "
        "prefix=[redacted] delimiter=[redacted] "
        "max_keys=absent status=absent error_code=absent request_id=absent",
    ]
    assert result.stderr == ""
