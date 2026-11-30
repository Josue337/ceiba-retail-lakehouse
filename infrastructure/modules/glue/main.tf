resource "aws_glue_job" "bronze" {
  name        = "${var.name_prefix}-bronze"
  description = "Process official Landing sources into Bronze Parquet"

  role_arn = var.glue_role_arn

  glue_version      = "5.0"
  worker_type       = "G.1X"
  number_of_workers = 2

  execution_class = "STANDARD"
  timeout         = 15
  max_retries     = 0

  job_run_queuing_enabled = false

  execution_property {
    max_concurrent_runs = 1
  }

  command {
    name = "glueetl"

    script_location = "s3://${var.bucket_name}/${var.bronze_artifact_prefix}/ceiba_bronze_job.py"

    python_version = "3"
  }

  default_arguments = {
    "--job-language"        = "python"
    "--job-bookmark-option" = "job-bookmark-disable"
    "--enable-metrics"      = "true"
    "--enable-spark-ui"     = "false"

    "--bucket" = var.bucket_name
    "--source" = "canal_venta"

    "--extra-py-files" = "s3://${var.bucket_name}/${var.bronze_artifact_prefix}/ceiba_bronze_lib.zip"

    "--TempDir" = "s3://${var.bucket_name}/artifacts/temp/bronze/"
  }
}
