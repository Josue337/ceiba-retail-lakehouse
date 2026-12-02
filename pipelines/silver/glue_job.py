"""AWS Glue 5.0 entry point for Silver."""

import sys

from pipelines.common.glue_arguments import resolve_runtime
from pipelines.silver.input_loader import load_silver_inputs


def prepare_execution(argv, s3, resolver=None):
    """Validate runtime arguments and versioned input references."""
    config = resolve_runtime(
        "silver",
        argv,
        resolver=resolver,
    )

    inputs = load_silver_inputs(s3, config)

    return config, inputs


def main(argv=None):
    """Initialize the Silver job without permitting unsafe publication."""
    import boto3
    from awsglue.context import GlueContext
    from awsglue.job import Job
    from pyspark.context import SparkContext

    argv = sys.argv if argv is None else argv

    s3 = boto3.client("s3")

    config, inputs = prepare_execution(argv, s3)

    glue_context = GlueContext(SparkContext.getOrCreate())

    spark = glue_context.spark_session

    spark.conf.set(
        "spark.sql.session.timeZone",
        "UTC",
    )

    spark.conf.set(
        "spark.sql.ansi.enabled",
        "true",
    )

    job = Job(glue_context)

    job.init(
        config.job_name,
        {"JOB_NAME": config.job_name},
    )

    if set(inputs["bronze_manifests"]) != {
        "historical",
        "01",
        "02",
    }:
        raise ValueError("Incomplete Bronze inputs")

    raise RuntimeError(
        "Silver publication disabled: ETL control and input binding pending"
    )


if __name__ == "__main__":
    main()
