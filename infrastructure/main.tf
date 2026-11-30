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
}

module "glue" {
  source = "./modules/glue"

  name_prefix   = local.name_prefix
  bucket_name   = module.storage.bucket_name
  glue_role_arn = module.security.glue_role_arn

  bronze_artifact_prefix = "artifacts/bronze/ee8e8c4"

  depends_on = [
    module.security,
    aws_cloudwatch_log_group.glue_error,
    aws_cloudwatch_log_group.glue_output
  ]
}
