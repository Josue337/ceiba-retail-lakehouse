variable "backend_rest_api" {
  description = "Opt in to the regional REST API, its IAM-protected analytical routes, and its access logs independently."
  type = object({
    enabled                   = optional(bool, false)
    analytical_routes_enabled = optional(bool, false)
    access_logs_enabled       = optional(bool, false)
    summary_only              = optional(bool, false)
  })
  default  = {}
  nullable = false

  validation {
    condition     = !var.backend_rest_api.enabled || var.backend_lambda.enabled
    error_message = "Enable backend_lambda before enabling backend_rest_api."
  }

  validation {
    condition     = var.backend_rest_api.enabled || !(var.backend_rest_api.analytical_routes_enabled || var.backend_rest_api.access_logs_enabled)
    error_message = "Enable backend_rest_api before opting into analytical routes or access logs."
  }

  validation {
    condition     = !var.backend_rest_api.summary_only || (var.backend_rest_api.analytical_routes_enabled && (var.backend_lambda.d22_release || var.backend_lambda.d234_release))
    error_message = "Summary-only activation requires analytical routes and an explicit D22 or D23.4 Lambda release."
  }
}

module "backend_rest_api" {
  source = "./modules/api-gateway"
  count  = var.backend_rest_api.enabled && var.backend_lambda.enabled ? 1 : 0

  name                      = "${local.name_prefix}-rest-api"
  lambda_function_arn       = module.backend_lambda[count.index].deployment.function_arn
  lambda_invoke_arn         = module.backend_lambda[count.index].deployment.invoke_arn
  analytical_routes_enabled = var.backend_rest_api.analytical_routes_enabled
  access_logs_enabled       = var.backend_rest_api.access_logs_enabled
  summary_only              = var.backend_rest_api.summary_only
}

output "backend_rest_api" {
  description = "Regional REST API ID, stage, URLs and analytical routes status. Null when disabled."
  value       = one(module.backend_rest_api[*].deployment)
}
