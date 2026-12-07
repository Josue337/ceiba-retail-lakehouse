variable "name" {
  description = "Name of the regional REST API."
  type        = string
  nullable    = false
}

variable "lambda_function_arn" {
  description = "ARN of the existing backend function for the resource-based permissions."
  type        = string
  nullable    = false
}

variable "lambda_invoke_arn" {
  description = "API Gateway integration URI exported by the existing Lambda."
  type        = string
  nullable    = false
}

variable "analytical_routes_enabled" {
  description = "Publish nine analytical GET methods using AWS IAM, or only summary when summary_only is set."
  type        = bool
  default     = false
  nullable    = false
}

variable "access_logs_enabled" {
  description = "Enable access logs after verifying the existing regional API Gateway CloudWatch role."
  type        = bool
  default     = false
  nullable    = false
}

variable "summary_only" {
  description = "When analytics are enabled, expose only the IAM-protected sales summary."
  type        = bool
  default     = false
}
