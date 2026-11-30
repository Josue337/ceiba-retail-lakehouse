output "bronze_job_name" {
  description = "Bronze Glue Job name"
  value       = aws_glue_job.bronze.name
}

output "bronze_job_arn" {
  description = "Bronze Glue Job ARN"
  value       = aws_glue_job.bronze.arn
}
