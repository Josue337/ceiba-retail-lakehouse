"""One synthetic Parquet write for the managed AWS Glue 5.0 runtime."""

import argparse
import json
import re
import sys
import uuid

ROOT = "artifacts/diagnostics/emrfs"
SPARK_PROPERTIES = (
    "spark.sql.sources.commitProtocolClass",
    "spark.sql.parquet.output.committer.class",
    "spark.sql.sources.outputCommitterClass",
    "spark.sql.parquet.fs.optimized.committer.optimization-enabled",
)
HADOOP_PROPERTIES = (
    "fs.s3.impl",
    "fs.s3n.multipart.uploads.enabled",
    "mapreduce.outputcommitter.factory.scheme.s3",
    "mapreduce.outputcommitter.factory.class",
    "mapreduce.fileoutputcommitter.algorithm.version",
    "mapreduce.fileoutputcommitter.marksuccessfuljobs",
)
BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]")
CLASS_NAME = re.compile(
    r"(?:com\.amazon(?:aws)?|org\.apache|ceiba\.diagnostics\.emrfs)"
    r"(?:\.[A-Za-z_$][A-Za-z0-9_$]*)+"
)
S3_REQUEST_ID = re.compile(
    r"\bService: (?:Amazon S3|S3)[;,][^)\r\n]*?"
    r"\bRequest ID: ([A-Z0-9]{16})(?=[;,\s)]|$)"
)


class DiagnosticArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error text can contain submitted argument values.
        self.exit(2, "Invalid diagnostic arguments\n")


def parse_args(argv=None):
    parser = DiagnosticArgumentParser(allow_abbrev=False, add_help=False)
    parser.add_argument("--diagnostic-bucket", required=True, action="append")
    args, managed_args = parser.parse_known_args(argv)
    if (
        len(args.diagnostic_bucket) != 1
        or not BUCKET_NAME.fullmatch(args.diagnostic_bucket[0])
        or any(arg.startswith("--diagnostic-") for arg in managed_args)
    ):
        parser.error("Invalid diagnostic arguments")
    return args.diagnostic_bucket[0]


def output_uri(bucket, run_id):
    if not BUCKET_NAME.fullmatch(bucket) or not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("Invalid diagnostic destination")
    return (
        f"s3://{bucket}/{ROOT}/bronze/incremental/lote=01/runs/{run_id}/fuente=cliente/"
    )


def emit(event, **details):
    print(json.dumps({"event": event, **details}, sort_keys=True), flush=True)


def safe_setting(value):
    if value is None or value == "":
        return value

    if value in ("true", "false", "1", "2") or CLASS_NAME.fullmatch(value):
        return value

    return "[redacted]"


def report_runtime(spark, uri):
    context = spark.sparkContext
    jvm = context._jvm
    hadoop = spark._jsparkSession.sessionState().newHadoopConf()
    sql_options = spark._jsparkSession.conf().getAll()
    path = jvm.org.apache.hadoop.fs.Path(uri)
    factory = jvm.org.apache.hadoop.mapreduce.lib.output.PathOutputCommitterFactory
    file_committer = jvm.org.apache.hadoop.mapreduce.lib.output.FileOutputCommitter
    filesystem = jvm.org.apache.hadoop.fs.FileSystem.getFileSystemClass("s3", hadoop)

    spark_settings = {
        key: {
            "defined": sql_options.contains(key),
            "value": safe_setting(spark.conf.get(key, None)),
        }
        for key in SPARK_PROPERTIES
    }

    hadoop_settings = {
        key: {
            "defined": hadoop.getRaw(key) is not None,
            "value": safe_setting(hadoop.get(key)),
        }
        for key in HADOOP_PROPERTIES
    }
    emit(
        "runtime_configuration",
        spark_version=safe_version(spark.version),
        hadoop_version=safe_version(
            jvm.org.apache.hadoop.util.VersionInfo.getVersion()
        ),
        spark=spark_settings,
        hadoop=hadoop_settings,
        spark_commit_protocol=safe_setting(spark.conf.get(SPARK_PROPERTIES[0])),
        hadoop_factory_class=safe_setting(
            factory.getCommitterFactory(path, hadoop).getClass().getName()
        ),
        file_committer_algorithm=hadoop.getInt(
            HADOOP_PROPERTIES[-2],
            file_committer.FILEOUTPUTCOMMITTER_ALGORITHM_VERSION_DEFAULT,
        ),
        file_committer_marks_success=hadoop.getBoolean(HADOOP_PROPERTIES[-1], True),
    )
    emit("filesystem_resolved", implementation=safe_setting(filesystem.getName()))


def safe_version(version):
    return (
        version
        if re.fullmatch(r"\d+\.\d+\.\d+(?:[-.][a-zA-Z0-9.-]{1,24})?", version)
        else "[redacted]"
    )


def report_failure(stage, error):
    from py4j.java_gateway import JavaObject
    from py4j.protocol import Py4JError, Py4JJavaError

    details = {"stage": stage, "exception_type": type(error).__name__, "jvm_causes": []}
    cause = error.java_exception if isinstance(error, Py4JJavaError) else None
    try:
        for _ in range(10):
            if not isinstance(cause, JavaObject):
                break
            class_name = cause.getClass().getName()
            frames = [
                {"class": frame.getClassName(), "method": frame.getMethodName()}
                for frame in cause.getStackTrace()
                if CLASS_NAME.fullmatch(frame.getClassName())
                and re.fullmatch(r"[A-Za-z0-9_.$<>]{1,100}", frame.getMethodName())
            ][:16]
            details["jvm_causes"].append(
                {"class": safe_setting(class_name), "frames": frames}
            )
            if class_name.endswith((".AmazonS3Exception", ".S3Exception")):
                match = S3_REQUEST_ID.search(cause.getMessage() or "")
                if match:
                    details.setdefault("s3_request_id", match[1])
            cause = cause.getCause()
    except (Py4JError, OSError):
        details["jvm_details_unavailable"] = True
    emit("diagnostic_failed", **details)


def write_probe(spark, uri):
    # A distributed range gives four output tasks without any external inputs.
    data = spark.range(0, 32, numPartitions=4).selectExpr("id", "'synthetic' AS source")
    emit("parquet_write_started")
    data.write.mode("errorifexists").parquet(uri)
    emit("parquet_write_finalized")


def main():
    bucket = parse_args()
    run_id = uuid.uuid4().hex
    uri = output_uri(bucket, run_id)
    emit("diagnostic_started", run_id=run_id, prefix=uri.split("/", 3)[3])

    from pyspark.sql import SparkSession

    stage = "spark_startup"
    spark = None
    success = False
    try:
        spark = SparkSession.builder.appName("ceiba-emrfs-diagnostic").getOrCreate()
        stage = "runtime_configuration"
        try:
            report_runtime(spark, uri)
        except Exception as error:
            emit(
                "runtime_configuration_unavailable",
                exception_type=type(error).__name__,
            )
        stage = "parquet"
        write_probe(spark, uri)
        success = True
    except Exception as error:
        report_failure(stage, error)
    finally:
        if spark is not None:
            try:
                spark.stop()
            except Exception as error:
                report_failure("spark_stop", error)
                success = False
        emit("diagnostic_finished", run_id=run_id, success=success)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
