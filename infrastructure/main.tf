variable "athena_sealed_paths" {
  description = "Verified Silver run and Gold data paths to seal before catalog activation."
  type        = set(string)
  default     = []
}

module "storage" {
  source = "./modules/storage"

  name_prefix = local.name_prefix
  account_id  = data.aws_caller_identity.current.account_id

  athena_sealed_paths   = var.athena_sealed_paths
  release_only_prefixes = var.release_only_prefixes

  september_protection = !local.september_enabled ? null : {
    gates       = values(local.september_gates)
    gate_writer = "arn:aws:iam::${local.september_account}:role/${local.september_name}-approver"
    reception   = local.september_reception
    intake_keys = local.september_landing_objects
  }

  gold_protection = var.gold_operations_enabled ? {
    artifact_keys      = local.gold_artifacts
    approval_keys      = local.gold_approval_keys
    publisher_role_arn = local.gold_operator_roles.publisher
    approver_role_arn  = local.gold_operator_roles.approver
    execution_role_arn = "${local.gold_role_prefix}-role"
  } : null

  silver_protection = !var.silver_operations_enabled ? null : {
    input_keys         = concat(local.silver_protected_artifacts, [local.silver_inventory_key], values(local.silver_quarantine))
    publisher_role_arn = local.silver_operator_role_arns.publisher
    approver_role_arn  = local.silver_operator_role_arns.approver
    execution_role_arn = "${local.silver_iam_role_prefix}-role"
  }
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
      "--bronze_control_table"                  = aws_dynamodb_table.etl_batches.name
      "--historical_inventory_key"              = job.historical_inventory_key
      "--enable-s3-parquet-optimized-committer" = "true"
      } : {
      "--silver_control_table"            = aws_dynamodb_table.publication_control["silver"].name
      "--hmac_secret_id"                  = module.security.customer_hmac_secret_arn
      "--hmac_secret_version_id"          = job.hmac_secret_version_id
      "--warehouse_secret_id"             = module.security.neon_dw_secret_arn
      "--warehouse_secret_version_id"     = job.warehouse_secret_version_id
      "--timestamp_basis"                 = job.timestamp_basis
      "--additional-python-modules"       = "s3://${module.storage.bucket_name}/${dirname(job.script_key)}/ceiba_gold.gluewheels.zip"
      "--python-modules-installer-option" = "--no-index"
      }, stage == "gold" && !local.september_enabled ? {
      "--input_manifest_key"        = local.d22_release.silver.manifest_key
      "--input_manifest_version_id" = local.d22_release.silver.manifest_version_id
      "--input_manifest_sha256"     = local.d22_release.silver.manifest_sha256
      } : {}, stage == "gold" && local.september_enabled ? {
      "--customer-driver-env-vars" = local.september_gold_env
      } : {}, stage == "silver" && local.silver_active_legacy ? {
      "--additional-python-modules"       = "s3://${module.storage.bucket_name}/${dirname(job.script_key)}/${local.silver_legacy_sdk}"
      "--python-modules-installer-option" = "--no-index"
      } : {}, stage == "silver" && local.silver_recovery_active ? {
      "--enable-spark-ui"       = "true"
      "--spark-event-logs-path" = "s3://${module.storage.bucket_name}/${local.silver_event_prefix}/"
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
    data.aws_s3_object.gold_release,
  ]
}
