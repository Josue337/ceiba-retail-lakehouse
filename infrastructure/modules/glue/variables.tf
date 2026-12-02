variable "name_prefix" {
  description = "Project and environment name prefix"
  type        = string
}

variable "bucket_name" {
  description = "Lakehouse S3 bucket name"
  type        = string
}

variable "glue_role_arn" {
  description = "Existing Glue execution role ARN"
  type        = string
}

variable "bronze_artifact_prefix" {
  description = "Versioned S3 prefix for Bronze job artifacts"
  type        = string
}

variable "phase2_jobs" {
  description = "Enabled phase 2 jobs keyed by their suffix."
  type = map(object({
    script_key      = string
    zip_key         = string
    role_arn        = string
    arguments       = map(string)
    worker_type     = string
    workers         = number
    timeout_minutes = number
    temp_prefix     = string
  }))
  default = {}
}

variable "bronze_incremental_arguments" {
  description = "Environment arguments fixed for the incremental Bronze consumer."
  type        = map(string)
  default     = {}
}

variable "silver_gold_arguments" {
  description = "Environment and artifact arguments fixed for each enabled Silver or Gold job."
  type        = map(map(string))
  default     = {}
}
