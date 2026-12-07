variable "backend_lambda" {
  description = "Opt in to the approved backend Lambda and optionally reserve two concurrent executions after verifying the regional quota."
  type = object({
    enabled             = optional(bool, false)
    reserve_concurrency = optional(bool, false)
    d22_release         = optional(bool, false)
    d234_release        = optional(bool, false)
  })
  default  = {}
  nullable = false

  validation {
    condition     = var.backend_lambda.enabled || !(var.backend_lambda.reserve_concurrency || var.backend_lambda.d22_release || var.backend_lambda.d234_release)
    error_message = "Enable backend Lambda before reserving concurrency or selecting a release."
  }

  validation {
    condition     = !(var.backend_lambda.d22_release && var.backend_lambda.d234_release)
    error_message = "Select at most one explicit backend Lambda release."
  }

  validation {
    condition     = !var.backend_lambda.enabled || var.aws_region == "us-east-2"
    error_message = "Backend Lambda must use us-east-2."
  }
}

locals {
  backend_lambda_revision = "8429940cad9f247421165e920092498ba857712a"
  backend_lambda_release  = "${path.root}/../dist/lambda-${substr(local.backend_lambda_revision, 0, 7)}"
}

module "backend_lambda" {
  source = "./modules/lambda"
  count  = var.backend_lambda.enabled ? 1 : 0

  name_prefix         = local.name_prefix
  neon_api_secret_arn = module.security.neon_dw_api_secret_arn
  reserve_concurrency = var.backend_lambda.reserve_concurrency

  artifact = var.backend_lambda.d234_release ? {
    zip_path                = abspath("${path.root}/../dist/d234/lambda/backend-lambda.zip")
    git_revision            = "8a5017f3fcb00a408ebaf697ecd02d55743e02f1"
    sha256                  = "0d2abb6ff02041afce6404e05903a420928d04df2bf7f3074803fd888f2aab04"
    compressed_size_bytes   = 21994031
    uncompressed_size_bytes = 35879026
    } : var.backend_lambda.d22_release ? {
    zip_path                = abspath("${path.root}/../dist/d22/lambda/backend-lambda.zip")
    git_revision            = local.d22_release.artifact_revision
    sha256                  = local.d22_release.lambda.sha256
    compressed_size_bytes   = local.d22_release.lambda.compressed_size_bytes
    uncompressed_size_bytes = local.d22_release.lambda.uncompressed_size_bytes
    } : {
    zip_path                = abspath("${local.backend_lambda_release}/backend-lambda.zip")
    git_revision            = local.backend_lambda_revision
    sha256                  = "80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be"
    compressed_size_bytes   = 21992865
    uncompressed_size_bytes = 35870958
  }
}

output "backend_lambda" {
  description = "Backend Lambda names, ARNs and approved artifact SHA-256. Null when disabled."
  value       = one(module.backend_lambda[*].deployment)
}
