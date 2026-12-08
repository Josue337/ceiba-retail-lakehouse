variable "name_prefix" {
  description = "Common resource naming prefix"
  type        = string
}

variable "account_id" {
  description = "AWS account identifier"
  type        = string
}

variable "silver_protection" {
  description = "Protect the approved Silver paths before publishing release artifacts."
  type = object({
    input_keys         = list(string)
    publisher_role_arn = string
    execution_role_arn = string
    approver_role_arn  = string
  })
  default = null
}

variable "gold_protection" {
  description = "Protect approved Gold releases, approvals, job staging and receipts."
  type = object({
    artifact_keys      = list(string)
    approval_keys      = list(string)
    publisher_role_arn = string
    approver_role_arn  = string
    execution_role_arn = string
  })
  default = null
}

variable "release_only_prefixes" {
  description = "Exact revision directories verified to contain only immutable Silver or Gold release artifacts."
  type        = set(string)
  default     = []
  nullable    = false

  validation {
    condition = alltrue([for prefix in var.release_only_prefixes :
      can(regex("^artifacts/(silver|gold)/[0-9a-f]{40}/$", prefix))
    ])
    error_message = "Use only exact artifacts/silver/<Git SHA>/ or artifacts/gold/<Git SHA>/ release prefixes."
  }
}

variable "athena_sealed_paths" {
  description = "Exact, verified publication prefixes sealed before catalog registration."
  type        = set(string)
  default     = []

  validation {
    condition = alltrue([for path in var.athena_sealed_paths :
      can(regex("^silver/runs/execution_id=[0-9a-f]{32}/$", path)) ||
      can(regex("^gold/runs/execution_id=[0-9a-f]{32}/data/$", path))
    ])
    error_message = "Seal only an exact Silver run or an exact Gold data prefix."
  }
}

variable "september_protection" {
  description = "Optional write-once workflow gates, reception and Landing keys."
  type = object({
    gates       = list(string)
    gate_writer = string
    reception   = list(string)
    intake_keys = list(string)
  })
  default = null
}
