locals {
  bronze_incremental_table_names = [
    lookup(var.bronze_incremental_arguments, "--control-table", ""),
    lookup(var.bronze_incremental_arguments, "--etl-control-table", ""),
  ]
}

resource "aws_glue_job" "phase2" {
  for_each = var.phase2_jobs

  name     = "${var.name_prefix}-${each.key}"
  role_arn = each.value.role_arn

  glue_version      = "5.0"
  worker_type       = each.value.worker_type
  number_of_workers = each.value.workers

  execution_class         = "STANDARD"
  timeout                 = each.value.timeout_minutes
  max_retries             = 0
  job_run_queuing_enabled = false

  execution_property {
    max_concurrent_runs = 1
  }

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${var.bucket_name}/${each.value.script_key}"
  }

  default_arguments = each.value.arguments

  non_overridable_arguments = merge(
    each.key == "bronze-incremental" ? var.bronze_incremental_arguments : {},
    {
      "--scriptLocation"      = "s3://${var.bucket_name}/${each.value.script_key}"
      "--job-language"        = "python"
      "--job-bookmark-option" = "job-bookmark-disable"
      "--enable-spark-ui"     = "false"
      "--extra-py-files"      = "s3://${var.bucket_name}/${each.value.zip_key}"
      "--TempDir"             = "s3://${var.bucket_name}/${each.value.temp_prefix}/"
    },
    lookup(var.silver_gold_arguments, each.key, {})
  )

  lifecycle {
    precondition {
      condition     = each.value.role_arn != var.glue_role_arn
      error_message = "Phase 2 jobs must use an execution role separate from the historical Glue role."
    }

    precondition {
      condition = each.key != "bronze-incremental" || (
        length(distinct(local.bronze_incremental_table_names)) == 2 && alltrue([
          for name in local.bronze_incremental_table_names : can(regex("^[A-Za-z0-9_.-]{3,255}$", name))
        ])
      )
      error_message = "Bronze incremental requires distinct plain DynamoDB names for the Landing and ETL control tables."
    }
  }
}
