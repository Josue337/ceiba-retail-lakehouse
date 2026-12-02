variable "name_prefix" {
  description = "Lakehouse resource name prefix."
  type        = string
}

variable "neon_api_secret_arn" {
  description = "Full ARN of the existing Neon DW API secret, including the Secrets Manager suffix."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^arn:aws:secretsmanager:us-east-2:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]+/neon-dw-api-[A-Za-z0-9]{6}$", var.neon_api_secret_arn))
    error_message = "Supply the full us-east-2 Neon DW API secret ARN, including its six-character suffix."
  }
}

variable "reserve_concurrency" {
  description = "Reserve two concurrent executions after confirming the regional account capacity."
  type        = bool
  default     = false
  nullable    = false
}

variable "artifact" {
  description = "Approved ZIP path and release metadata. The build manifest must be next to the ZIP."
  type = object({
    zip_path                = string
    git_revision            = string
    sha256                  = string
    compressed_size_bytes   = number
    uncompressed_size_bytes = number
  })
  nullable = false
}
