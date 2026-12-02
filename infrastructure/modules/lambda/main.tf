locals {
  function_name = "${var.name_prefix}-api"
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 14
}

resource "aws_lambda_function" "api" {
  function_name = local.function_name
  role          = aws_iam_role.api.arn
  runtime       = local.runtime
  architectures = [local.architecture]
  handler       = local.handler
  package_type  = "Zip"
  memory_size   = 256
  timeout       = 25

  filename                       = var.artifact.zip_path
  source_code_hash               = local.zip_size_valid ? filebase64sha256(var.artifact.zip_path) : null
  reserved_concurrent_executions = var.reserve_concurrency ? 2 : -1

  environment {
    variables = {
      NEON_API_SECRET_ID = var.neon_api_secret_arn
      NEON_CA_PATH       = "/var/task/${local.ca_path}"
    }
  }

  # The inline policy also depends on the pre-created log group.
  depends_on = [aws_iam_role_policy.api]

  lifecycle {
    precondition {
      condition     = local.zip_exists
      error_message = "The approved backend Lambda ZIP is missing at ${var.artifact.zip_path}."
    }

    precondition {
      condition     = !local.zip_exists || local.zip_size_valid
      error_message = "The backend Lambda ZIP must match its approved byte size and fit the 50 MiB direct upload limit."
    }

    precondition {
      condition     = !local.zip_size_valid || local.zip_sha256 == var.artifact.sha256
      error_message = "The backend Lambda ZIP SHA-256 differs from the approved SHA-256."
    }

    precondition {
      condition     = local.zip_sha256 != var.artifact.sha256 || local.manifest_valid
      error_message = "The backend Lambda manifest is missing, invalid or inconsistent with the approved release metadata."
    }
  }
}
