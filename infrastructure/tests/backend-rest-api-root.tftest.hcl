mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }

  mock_resource "aws_lambda_function" {
    override_during = plan
    defaults = {
      arn        = "arn:aws:lambda:us-east-2:123456789012:function:ceiba-retail-lakehouse-dev-api"
      invoke_arn = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:123456789012:function:ceiba-retail-lakehouse-dev-api/invocations"
    }
  }
}

variables {
  budget_alert_email = "terraform-test@example.invalid"
  emrfs_diagnostic   = { phase = "capture" }
  backend_lambda     = { enabled = true }
}

run "api_disabled_by_default_with_existing_services" {
  command = plan

  assert {
    condition     = length(module.backend_rest_api) == 0 && output.backend_rest_api == null
    error_message = "Default must produce no API Gateway module, permissions or API output."
  }

  assert {
    condition = (
      output.backend_lambda.function_name == "ceiba-retail-lakehouse-dev-api" &&
      output.backend_lambda.artifact_sha256 == "80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be" &&
      output.bronze_job_name == "${local.name_prefix}-bronze" &&
      toset(keys(output.phase2_glue_jobs)) == toset(["bronze-incremental"]) &&
      length(aws_cloudwatch_log_group.bronze_incremental) == 2 &&
      length(aws_s3_bucket.emrfs_diagnostic) == 2 &&
      length(aws_s3_bucket_logging.emrfs_diagnostic) == 1 &&
      length(aws_glue_job.emrfs_diagnostic) == 0
    )
    error_message = "The approved Lambda, Bronze and EMRFS capture must remain active, with Silver, Gold and the EMRFS pilot disabled."
  }
}

run "reject_api_without_lambda" {
  command = plan

  variables {
    backend_lambda   = { enabled = false }
    backend_rest_api = { enabled = true }
  }

  expect_failures = [var.backend_rest_api]
}

run "reject_features_without_api" {
  command = plan

  variables {
    backend_rest_api = { analytical_routes_enabled = true, access_logs_enabled = true }
  }

  expect_failures = [var.backend_rest_api]
}

run "enable_health_without_changing_existing_services" {
  command = plan

  variables {
    backend_rest_api = { enabled = true }
  }

  assert {
    condition     = length(module.backend_rest_api) == 1 && output.backend_rest_api.stage == "dev" && !output.backend_rest_api.analytical_routes_enabled
    error_message = "API opt-in must include one API module with only the dev health contract enabled."
  }

  assert {
    condition = (
      output.backend_lambda.function_name == run.api_disabled_by_default_with_existing_services.backend_lambda.function_name &&
      output.backend_lambda.artifact_sha256 == run.api_disabled_by_default_with_existing_services.backend_lambda.artifact_sha256 &&
      output.backend_lambda.function_arn == run.api_disabled_by_default_with_existing_services.backend_lambda.function_arn &&
      output.backend_lambda.invoke_arn == run.api_disabled_by_default_with_existing_services.backend_lambda.invoke_arn &&
      output.bronze_job_name == run.api_disabled_by_default_with_existing_services.bronze_job_name &&
      toset(keys(output.phase2_glue_jobs)) == toset(["bronze-incremental"]) &&
      length(aws_cloudwatch_log_group.bronze_incremental) == 2 &&
      length(aws_s3_bucket.emrfs_diagnostic) == 2 &&
      length(aws_s3_bucket_logging.emrfs_diagnostic) == 1 &&
      length(aws_glue_job.emrfs_diagnostic) == 0
    )
    error_message = "API opt-in must preserve the Lambda integration metadata, Bronze jobs and capture resources."
  }
}

run "select_d234_with_all_analytics" {
  command = plan

  variables {
    backend_lambda   = { enabled = true, d234_release = true }
    backend_rest_api = { enabled = true, analytical_routes_enabled = true }
  }

  assert {
    condition = (
      output.backend_lambda.artifact_sha256 == "0d2abb6ff02041afce6404e05903a420928d04df2bf7f3074803fd888f2aab04" &&
      length(module.backend_rest_api) == 1 &&
      output.backend_rest_api.stage == "dev" &&
      output.backend_rest_api.analytical_routes_enabled
    )
    error_message = "D23.4 must select the integrated ZIP and enable analytics on a single dev stage."
  }
}

run "reject_two_lambda_releases" {
  command = plan

  variables {
    backend_lambda = { enabled = true, d22_release = true, d234_release = true }
  }

  expect_failures = [var.backend_lambda]
}
