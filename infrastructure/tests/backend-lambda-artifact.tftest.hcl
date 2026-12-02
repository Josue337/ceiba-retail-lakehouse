mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  name_prefix         = "ceiba-retail-lakehouse-dev"
  neon_api_secret_arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/neon-dw-api-a1b2c3"
  artifact = {
    zip_path                = abspath("../dist/lambda-8429940/backend-lambda.zip")
    git_revision            = "8429940cad9f247421165e920092498ba857712a"
    sha256                  = "80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be"
    compressed_size_bytes   = 21992865
    uncompressed_size_bytes = 35870958
  }
}

run "approved_candidate" {
  command = plan

  variables {
    budget_alert_email = "terraform-test@example.invalid"
    backend_lambda     = { enabled = true }
    emrfs_diagnostic   = { phase = "capture" }
  }

  assert {
    condition = (
      output.backend_lambda.function_name == "ceiba-retail-lakehouse-dev-api" &&
      output.backend_lambda.artifact_sha256 == "80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be"
    )
    error_message = "The root configuration must enable the approved candidate and expose its pinned hash."
  }
}

run "execution_contract" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  override_resource {
    target          = aws_cloudwatch_log_group.api
    override_during = plan
    values = {
      arn = "arn:aws:logs:us-east-2:123456789012:log-group:/aws/lambda/ceiba-retail-lakehouse-dev-api"
    }
  }

  assert {
    condition = (
      aws_lambda_function.api.runtime == "python3.11" &&
      one(aws_lambda_function.api.architectures) == "x86_64" &&
      aws_lambda_function.api.handler == "backend.handler.lambda_handler" &&
      aws_lambda_function.api.package_type == "Zip" &&
      aws_lambda_function.api.memory_size == 256 &&
      aws_lambda_function.api.timeout == 25 &&
      aws_lambda_function.api.reserved_concurrent_executions == -1 &&
      length(aws_lambda_function.api.vpc_config) == 0
    )
    error_message = "Unexpected Lambda execution settings."
  }

  assert {
    condition = (
      aws_lambda_function.api.source_code_hash == filebase64sha256(var.artifact.zip_path) &&
      aws_lambda_function.api.filename == var.artifact.zip_path &&
      one(aws_lambda_function.api.environment).variables == tomap({
        NEON_API_SECRET_ID = var.neon_api_secret_arn
        NEON_CA_PATH       = "/var/task/botocore/cacert.pem"
      })
    )
    error_message = "Lambda must load the candidate ZIP directly and receive only the secret ARN and CA path."
  }

  assert {
    condition = aws_iam_role.api.assume_role_policy == jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Effect    = "Allow"
        Action    = "sts:AssumeRole"
        Principal = { Service = "lambda.amazonaws.com" }
      }]
    })
    error_message = "The execution role must trust only the Lambda service."
  }

  assert {
    condition = aws_iam_role_policy.api.policy == jsonencode({
      Version = "2012-10-17"
      Statement = [
        {
          Sid      = "ReadCurrentNeonApiSecret"
          Effect   = "Allow"
          Action   = "secretsmanager:GetSecretValue"
          Resource = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/neon-dw-api-a1b2c3"
          Condition = {
            StringEqualsIfExists = { "secretsmanager:VersionStage" = "AWSCURRENT" }
            Null                 = { "secretsmanager:VersionId" = "true" }
          }
        },
        {
          Sid      = "WriteFunctionLogStreams"
          Effect   = "Allow"
          Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
          Resource = "arn:aws:logs:us-east-2:123456789012:log-group:/aws/lambda/ceiba-retail-lakehouse-dev-api:log-stream:*"
        }
      ]
    })
    error_message = "The inline policy must grant only current API secret reads and writes to this function's log streams."
  }

  assert {
    condition = (
      aws_cloudwatch_log_group.api.name == "/aws/lambda/ceiba-retail-lakehouse-dev-api" &&
      aws_cloudwatch_log_group.api.retention_in_days == 14
    )
    error_message = "The default Lambda log group must be created with 14 days of retention."
  }
}

run "reserved_concurrency_opt_in" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    reserve_concurrency = true
  }

  assert {
    condition     = aws_lambda_function.api.reserved_concurrent_executions == 2
    error_message = "The concurrency opt-in must reserve exactly two executions."
  }
}

run "missing_zip" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    artifact = merge(var.artifact, { zip_path = abspath("../dist/absent/backend-lambda.zip") })
  }

  expect_failures = [aws_lambda_function.api]
}

run "wrong_size" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    artifact = merge(var.artifact, { compressed_size_bytes = 1 })
  }

  expect_failures = [aws_lambda_function.api]
}

run "wrong_hash" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    artifact = merge(var.artifact, { sha256 = sha256("unapproved") })
  }

  expect_failures = [aws_lambda_function.api]
}

run "inconsistent_manifest" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    artifact = merge(var.artifact, { git_revision = "0000000000000000000000000000000000000000" })
  }

  expect_failures = [aws_lambda_function.api]
}
