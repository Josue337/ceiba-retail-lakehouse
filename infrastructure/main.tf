module "storage" {
  source = "./modules/storage"

  name_prefix = local.name_prefix
  account_id  = data.aws_caller_identity.current.account_id
}

module "catalog" {
  source = "./modules/catalog"

  name_prefix = local.name_prefix
  bucket_name = module.storage.bucket_name
}

module "security" {
  source = "./modules/security"

  name_prefix  = local.name_prefix
  project_name = var.project_name
  environment  = var.environment
  aws_region   = var.aws_region
  account_id   = data.aws_caller_identity.current.account_id

  bucket_arn = module.storage.bucket_arn

  catalog_database_names = module.catalog.database_names
  catalog_database_arns  = module.catalog.database_arns

  batch_control_table_arn = aws_dynamodb_table.batch_control.arn

  bronze_incremental = local.bronze_incremental_enabled ? {
    role_name             = local.bronze_incremental_role_name
    artifact_keys         = [local.bronze_incremental.script_key, local.bronze_incremental.zip_key]
    output_prefixes       = local.bronze_incremental_run_prefixes
    temp_prefix           = local.bronze_incremental_temp
    log_group_arns        = [for group in aws_cloudwatch_log_group.bronze_incremental : group.arn]
    etl_control_table_arn = aws_dynamodb_table.etl_batches.arn
  } : null
}

module "glue" {
  source = "./modules/glue"

  name_prefix   = local.name_prefix
  bucket_name   = module.storage.bucket_name
  glue_role_arn = module.security.historical_glue_job_role_arn

  bronze_artifact_prefix = "artifacts/bronze/ee8e8c4"

  silver_gold_arguments = {
    for stage, job in local.silver_gold_jobs : stage => merge({
      "--bucket"                 = module.storage.bucket_name
      "--bucket_owner"           = data.aws_caller_identity.current.account_id
      "--etl_control_table"      = aws_dynamodb_table.publication_control[stage].name
      "--artifact_revision"      = basename(dirname(job.script_key))
      "--custom-logGroup-prefix" = local.silver_gold_logs[stage]
      }, stage == "silver" ? {
      "--bronze_control_table"     = aws_dynamodb_table.etl_batches.name
      "--historical_inventory_key" = job.historical_inventory_key
    } : {})
  }

  phase2_jobs = {
    for name, job in local.phase2_glue_jobs : name => {
      script_key      = job.script_key
      zip_key         = job.zip_key
      role_arn        = name == "bronze-incremental" ? module.security.bronze_incremental_role_arn : aws_iam_role.silver_gold[name].arn
      arguments       = job.arguments
      worker_type     = job.worker_type
      workers         = job.workers
      timeout_minutes = job.timeout_minutes
      temp_prefix     = name == "bronze-incremental" ? local.bronze_incremental_temp : local.silver_gold_temp[name]
    } if job.enabled && (name == "bronze-incremental" || contains(keys(local.silver_gold_jobs), name))
  }

  bronze_incremental_arguments = {
    "--bucket"                 = module.storage.bucket_name
    "--control-table"          = aws_dynamodb_table.batch_control.name
    "--etl-control-table"      = aws_dynamodb_table.etl_batches.name
    "--custom-logGroup-prefix" = local.bronze_incremental_logs
  }

  depends_on = [
    aws_cloudwatch_log_group.glue_error,
    aws_cloudwatch_log_group.glue_output,
    aws_iam_role_policy.silver_gold,
    aws_iam_role_policy_attachment.silver_input,
  ]
}
