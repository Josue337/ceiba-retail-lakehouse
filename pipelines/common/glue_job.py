"""Manage Glue lifecycle around an approved stage runner."""


def run_glue(config, runner):
    from awsglue.context import GlueContext
    from awsglue.job import Job
    from pyspark.context import SparkContext

    context = GlueContext(SparkContext.getOrCreate())
    spark = context.spark_session
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.ansi.enabled", "true")
    job = Job(context)
    job.init(config.job_name, {"JOB_NAME": config.job_name})
    result = runner(spark)
    if result["status"] not in {"PUBLISHED", "ALREADY_PUBLISHED", "RECOVERED"}:
        raise RuntimeError(f"Glue publication stopped: {result['status']}")
    job.commit()
    return result
