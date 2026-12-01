output "bronze_job_name" {
  description = "Bronze Glue Job name"
  value       = aws_glue_job.bronze.name
}

output "bronze_job_arn" {
  description = "Bronze Glue Job ARN"
  value       = aws_glue_job.bronze.arn
}

output "phase2_jobs" {
  description = "Names and ARNs of enabled phase 2 jobs."
  value = {
    for key, job in aws_glue_job.phase2 : key => {
      name = job.name
      arn  = job.arn
    }
  }
}
