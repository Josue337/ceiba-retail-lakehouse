mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

run "customer_hmac_metadata" {
  command = plan

  module {
    source = "./modules/security"
  }

  variables {
    name_prefix  = "ceiba-retail-lakehouse-dev"
    project_name = "ceiba-retail-lakehouse"
    environment  = "dev"
    aws_region   = "us-east-2"
    account_id   = "123456789012"
    bucket_arn   = "arn:aws:s3:::ceiba-test-bucket"

    catalog_database_names = {
      landing = "ceiba_landing"
      bronze  = "ceiba_bronze"
      silver  = "ceiba_silver"
      gold    = "ceiba_gold"
    }

    catalog_database_arns = {
      landing = "arn:aws:glue:us-east-2:123456789012:database/ceiba_landing"
      bronze  = "arn:aws:glue:us-east-2:123456789012:database/ceiba_bronze"
      silver  = "arn:aws:glue:us-east-2:123456789012:database/ceiba_silver"
      gold    = "arn:aws:glue:us-east-2:123456789012:database/ceiba_gold"
    }

    batch_control_table_arn = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-test-batches"
  }

  override_resource {
    target          = aws_secretsmanager_secret.customer_hmac
    override_during = plan

    values = {
      arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/customer-hmac-a1b2c3"
    }
  }

  assert {
    condition = (
      aws_secretsmanager_secret.customer_hmac.name ==
      "ceiba-retail-lakehouse/dev/customer-hmac"
    )
    error_message = "Unexpected HMAC secret name."
  }

  assert {
    condition = (
      aws_secretsmanager_secret.customer_hmac.recovery_window_in_days == 7
    )
    error_message = "Recovery window must be seven days."
  }

  assert {
    condition = (
      output.customer_hmac_secret_arn ==
      aws_secretsmanager_secret.customer_hmac.arn
    )
    error_message = "Incorrect security module output."
  }
}

run "customer_hmac_root_integration" {
  command = plan

  variables {
    budget_alert_email = "terraform-test@example.invalid"

    backend_lambda = {
      enabled = true
    }

    backend_rest_api = {
      enabled = true
    }

    emrfs_diagnostic = {
      phase            = "pilot"
      artifact_release = "5449286b7dabf2b025ce47654670d37ea2dcee8893a6cfa35734a537fc8b4685"
    }
  }

  override_resource {
    target          = module.security.aws_secretsmanager_secret.customer_hmac
    override_during = plan

    values = {
      arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/customer-hmac-a1b2c3"
    }
  }

  assert {
    condition = (
      output.customer_hmac_secret_arn ==
      "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/customer-hmac-a1b2c3"
    )
    error_message = "Incorrect root HMAC output."
  }

  assert {
    condition = (
      toset(keys(output.phase2_glue_jobs)) ==
      toset(["bronze-incremental"])
    )
    error_message = "Silver and Gold must remain disabled."
  }

  assert {
    condition = (
      length(module.backend_lambda) == 1 &&
      length(module.backend_rest_api) == 1 &&
      length(aws_glue_job.emrfs_diagnostic) == 1
    )
    error_message = "Existing enabled services must be preserved."
  }
}
