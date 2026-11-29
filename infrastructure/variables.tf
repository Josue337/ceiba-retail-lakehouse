variable "project_name" {
  description = "Name of the lakehouse project"
  type        = string
  default     = "ceiba-retail-lakehouse"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "Environment must be dev, test or prod."
  }
}

variable "aws_region" {
  description = "AWS deployment region"
  type        = string
  default     = "us-east-2"
}

variable "budget_limit_usd" {
  description = "Monthly AWS budget limit in USD"
  type        = number
  default     = 20

  validation {
    condition     = var.budget_limit_usd > 0 && var.budget_limit_usd <= 20
    error_message = "Budget must be greater than zero and at most 20 USD."
  }
}

variable "budget_alert_email" {
  description = "Email address for AWS budget notifications"
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@ ]+@[^@ ]+\\.[^@ ]+$", var.budget_alert_email))
    error_message = "A valid notification email is required."
  }
}
