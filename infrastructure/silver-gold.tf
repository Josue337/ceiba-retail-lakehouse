locals {
  silver_gold_stages = toset(["silver", "gold"])
  silver_gold_jobs = {
    for stage, job in local.phase2_glue_jobs : stage => job
    if contains(local.silver_gold_stages, stage) && job.enabled && var.silver_gold_control_enabled
  }
  silver_gold_temp = {
    for stage in local.silver_gold_stages : stage => "artifacts/temp/${stage}"
  }
  silver_gold_logs = {
    for stage in local.silver_gold_stages : stage => "/aws-glue/jobs/${local.name_prefix}-${stage}"
  }
  silver_gold_log_groups = {
    for pair in setproduct(keys(local.silver_gold_jobs), ["error", "output"]) :
    "${pair[0]}/${pair[1]}" => local.silver_gold_logs[pair[0]]
  }
}

resource "aws_dynamodb_table" "publication_control" {
  for_each = var.silver_gold_control_enabled ? local.silver_gold_stages : toset([])

  name         = "${local.name_prefix}-${each.key}-control"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pipeline_id"
  range_key    = "record_id"

  attribute {
    name = "pipeline_id"
    type = "S"
  }

  attribute {
    name = "record_id"
    type = "S"
  }

  server_side_encryption {
    enabled = true
  }
}

resource "aws_cloudwatch_log_group" "silver_gold" {
  for_each = local.silver_gold_log_groups

  name              = "${each.value}/${basename(each.key)}"
  retention_in_days = 14
}

output "silver_gold_control_tables" {
  description = "Names and ARNs of the enabled Silver and Gold control tables."
  value = {
    for stage, table in aws_dynamodb_table.publication_control :
    stage => { name = table.name, arn = table.arn }
  }
}
