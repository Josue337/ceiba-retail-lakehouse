output "glue_role_name" {
  description = "IAM role name for Glue jobs"
  value       = aws_iam_role.glue.name
}

output "glue_role_arn" {
  description = "IAM role ARN for Glue jobs"
  value       = aws_iam_role.glue.arn
}

output "neon_oltp_secret_arn" {
  description = "Neon OLTP secret ARN"
  value       = aws_secretsmanager_secret.neon_oltp.arn
}

output "neon_dw_secret_arn" {
  description = "Neon Data Warehouse secret ARN"
  value       = aws_secretsmanager_secret.neon_dw.arn
}
