variable "name_prefix" {
  description = "Common resource naming prefix"
  type        = string
}

variable "project_name" {
  description = "Project name"
  type        = string
}

variable "environment" {
  description = "Deployment environment"
  type        = string
}

variable "aws_region" {
  description = "AWS deployment region"
  type        = string
}

variable "account_id" {
  description = "AWS account identifier"
  type        = string
}

variable "bucket_arn" {
  description = "Lakehouse S3 bucket ARN"
  type        = string
}

variable "catalog_database_names" {
  description = "Glue database names by layer"
  type        = map(string)
}

variable "catalog_database_arns" {
  description = "Glue database ARNs by layer"
  type        = map(string)
}

variable "batch_control_table_arn" {
  description = "DynamoDB batch control table ARN"
  type        = string
}

variable "bronze_incremental" {
  description = "Approved Bronze incremental artifacts, run and temporary prefixes, log groups and ETL table ARN. Null disables its role."
  type = object({
    role_name             = string
    artifact_keys         = set(string)
    output_prefixes       = set(string)
    temp_prefix           = string
    log_group_arns        = set(string)
    etl_control_table_arn = string
  })
  default = null
}
