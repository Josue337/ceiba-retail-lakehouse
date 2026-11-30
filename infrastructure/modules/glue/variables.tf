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
