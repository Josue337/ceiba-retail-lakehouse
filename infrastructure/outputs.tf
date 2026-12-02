output "project_name" {
  description = "Lakehouse project name"
  value       = var.project_name
}

output "environment" {
  description = "Deployment environment"
  value       = var.environment
}

output "aws_region" {
  description = "AWS deployment region"
  value       = var.aws_region
}

output "resource_prefix" {
  description = "Common resource naming prefix"
  value       = local.name_prefix
}

output "aws_account_id_length" {
  description = "AWS authentication validation"
  value       = length(data.aws_caller_identity.current.account_id)
}

output "lakehouse_bucket_name" {
  description = "Name of the lakehouse S3 bucket"
  value       = module.storage.bucket_name
}

output "lakehouse_bucket_arn" {
  description = "ARN of the lakehouse S3 bucket"
  value       = module.storage.bucket_arn
}

output "lakehouse_paths" {
  description = "Lakehouse storage layer paths"
  value       = module.storage.paths
}

output "glue_role_name" {
  description = "Glue execution role name"
  value       = module.security.glue_role_name
}

output "glue_role_arn" {
  description = "Glue execution role ARN"
  value       = module.security.glue_role_arn
}

output "glue_databases" {
  description = "Glue Data Catalog databases by layer"
  value       = module.catalog.database_names
}

output "glue_log_groups" {
  description = "CloudWatch log groups for Glue jobs"

  value = {
    error  = aws_cloudwatch_log_group.glue_error.name
    output = aws_cloudwatch_log_group.glue_output.name
  }
}

output "batch_control_table_name" {
  description = "DynamoDB batch control table name"
  value       = aws_dynamodb_table.batch_control.name
}

output "batch_control_table_arn" {
  description = "DynamoDB batch control table ARN"
  value       = aws_dynamodb_table.batch_control.arn
}

output "etl_control_table_name" {
  description = "DynamoDB ETL batch control table name"
  value       = aws_dynamodb_table.etl_batches.name
}

output "etl_control_table_arn" {
  description = "DynamoDB ETL batch control table ARN"
  value       = aws_dynamodb_table.etl_batches.arn
}

output "neon_oltp_secret_arn" {
  description = "ARN of the Neon OLTP connection secret"
  value       = module.security.neon_oltp_secret_arn
}

output "neon_dw_secret_arn" {
  description = "ARN of the Neon DW connection secret"
  value       = module.security.neon_dw_secret_arn
}

output "neon_dw_api_secret_arn" {
  description = "ARN of the Neon DW read-only API connection secret"
  value       = module.security.neon_dw_api_secret_arn
}

output "customer_hmac_secret_arn" {
  description = "Customer HMAC secret ARN for a future explicitly authorized Gold role."
  value       = module.security.customer_hmac_secret_arn
}

output "landing_crawler_name" {
  description = "Glue crawler for historical Landing data"
  value       = aws_glue_crawler.landing.name
}

output "landing_crawler_arn" {
  description = "Landing crawler ARN"
  value       = aws_glue_crawler.landing.arn
}

output "bronze_job_name" {
  description = "Bronze Glue Job name"
  value       = module.glue.bronze_job_name
}

output "bronze_job_arn" {
  description = "Bronze Glue Job ARN"
  value       = module.glue.bronze_job_arn
}

output "phase2_glue_jobs" {
  description = "Names and ARNs of enabled phase 2 Glue jobs."
  value       = module.glue.phase2_jobs
}
