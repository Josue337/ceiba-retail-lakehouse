output "glue_role_name" {
  description = "IAM role name for Glue jobs"
  value       = aws_iam_role.glue.name
}

output "glue_role_arn" {
  description = "IAM role ARN for Glue jobs"
  value       = aws_iam_role.glue.arn
}

output "historical_glue_job_role_arn" {
  description = "Historical Glue execution role after its policies are attached."
  value       = aws_iam_role.glue.arn

  depends_on = [
    aws_iam_role_policy_attachment.glue_storage,
    aws_iam_role_policy.glue_logs,
    aws_iam_role_policy.glue_catalog,
    aws_iam_role_policy.glue_batch_control,
    aws_iam_role_policy.glue_secrets
  ]
}

output "neon_oltp_secret_arn" {
  description = "Neon OLTP secret ARN"
  value       = aws_secretsmanager_secret.neon_oltp.arn
}

output "neon_dw_secret_arn" {
  description = "Neon Data Warehouse secret ARN"
  value       = aws_secretsmanager_secret.neon_dw.arn
}

output "neon_dw_api_secret_arn" {
  description = "Neon Data Warehouse read-only API secret ARN"
  value       = aws_secretsmanager_secret.neon_dw_api.arn
}

output "customer_hmac_secret_arn" {
  description = "Customer HMAC secret ARN. Gold access is not granted by this module."
  value       = aws_secretsmanager_secret.customer_hmac.arn
}

output "bronze_incremental_role_arn" {
  description = "Execution role ARN when incremental Bronze is enabled."
  value       = one(aws_iam_role.bronze_incremental[*].arn)

  depends_on = [aws_iam_role_policy.bronze_incremental]
}
