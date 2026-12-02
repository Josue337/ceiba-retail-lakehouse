locals {
  name_prefix = "${var.project_name}-${var.environment}"

  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
    Application = "RetailLakehouse"
  }

  phase2_allowed_arguments = {
    bronze-incremental = toset([])
    silver             = toset([])
    gold               = toset([])
  }

  phase2_glue_jobs = merge({
    for name, job in coalesce(var.phase2_glue_jobs, {}) : name => job
    if job != null && contains(keys(local.phase2_allowed_arguments), name)
  }, local.silver_release_jobs, local.gold_release_jobs)

  bronze_incremental           = try(local.phase2_glue_jobs["bronze-incremental"], null)
  bronze_incremental_enabled   = try(local.bronze_incremental.enabled, false)
  bronze_incremental_logs      = "/aws-glue/jobs/${local.name_prefix}-bronze-incremental"
  bronze_incremental_role_name = "${local.name_prefix}-bronze-incremental-role"
  bronze_incremental_temp      = "artifacts/temp/bronze-incremental"

  bronze_incremental_run_prefixes = toset([
    "bronze/incremental/lote=01/runs",
    "bronze/incremental/lote=02/runs",
  ])
}
