mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  budget_alert_email = "terraform-test@example.invalid"
  emrfs_diagnostic   = { phase = "capture" }
}

run "disabled_preserves_bronze_and_capture" {
  command = plan

  assert {
    condition     = length(module.backend_lambda) == 0 && output.backend_lambda == null
    error_message = "Backend Lambda must default to zero module instances and a null output."
  }

  assert {
    condition = (
      output.bronze_job_name == "${local.name_prefix}-bronze" &&
      toset(keys(output.phase2_glue_jobs)) == toset(["bronze-incremental"]) &&
      length(aws_cloudwatch_log_group.bronze_incremental) == 2
    )
    error_message = "The historical and incremental Bronze configuration must stay active, with Silver and Gold disabled."
  }

  assert {
    condition = (
      length(aws_s3_bucket.emrfs_diagnostic) == 2 &&
      length(aws_s3_bucket_logging.emrfs_diagnostic) == 1 &&
      length(aws_glue_job.emrfs_diagnostic) == 0
    )
    error_message = "EMRFS capture must preserve S3 logging without enabling the Glue pilot."
  }
}
