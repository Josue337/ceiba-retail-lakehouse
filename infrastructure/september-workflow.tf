variable "september_workflow" {
  description = "Reviewed deployment configuration for the operator-started September workflow. Null disables all September grants and resources."
  type = object({
    revision        = string
    artifact_path   = string
    artifact_sha256 = string
    operator_arn    = string
    approver_arn    = string
    prior_sources = map(object({
      manifest_key        = string
      manifest_version_id = string
      manifest_sha256     = string
    }))
    quarantine = object({
      key        = string
      version_id = string
      sha256     = string
    })
    silver_id          = string
    gold_id            = string
    gold_receipt_id    = optional(string)
    silver_predecessor = string
    gold_predecessor   = string
  })
  default = null

  validation {
    condition = var.september_workflow == null ? true : (
      var.aws_region == "us-east-2" &&
      var.september_workflow.operator_arn != var.september_workflow.approver_arn &&
      alltrue([for arn in [var.september_workflow.operator_arn, var.september_workflow.approver_arn] :
        can(regex("^arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9_+=,.@/-]+$", arn))
      ]) &&
      can(regex("^[a-f0-9]{40}$", var.september_workflow.revision)) &&
      alltrue([for id in compact([var.september_workflow.silver_id, var.september_workflow.gold_id, var.september_workflow.gold_receipt_id]) :
        can(regex("^[a-f0-9]{32}$", id))
      ]) &&
      var.september_workflow.silver_id != "" && var.september_workflow.gold_id != "" &&
      alltrue([for hash in concat([
        var.september_workflow.artifact_sha256, var.september_workflow.silver_predecessor,
        var.september_workflow.gold_predecessor, var.september_workflow.quarantine.sha256
        ], [for ref in values(var.september_workflow.prior_sources) : ref.manifest_sha256]
      ) : can(regex("^[a-f0-9]{64}$", hash))]) &&
      toset(keys(var.september_workflow.prior_sources)) == toset(["historical", "01", "02"]) &&
      alltrue([for version in concat([var.september_workflow.quarantine.version_id], [
        for ref in values(var.september_workflow.prior_sources) : ref.manifest_version_id
      ]) : version != "null" && length(version) <= 1024 && can(regex("^[^[:space:][:cntrl:]]+$", version))])
    )
    error_message = "September requires independent operator roles, the exact baseline references and approved release and attempt identifiers."
  }
}

variable "gold_monthly_aggregates_enabled" {
  description = "Set only after 015/016 and initialization of the reviewed Gold generation 1."
  type        = bool
  default     = false

  validation {
    condition     = !var.gold_monthly_aggregates_enabled || var.september_workflow != null
    error_message = "The monthly driver flag requires an explicitly configured September release."
  }
}

locals {
  september_enabled     = var.september_workflow != null
  september_name        = "${local.name_prefix}-september"
  september_account     = data.aws_caller_identity.current.account_id
  september_machine_arn = "arn:aws:states:${var.aws_region}:${local.september_account}:stateMachine:${local.september_name}"
  september_jobs = {
    bronze = "${local.name_prefix}-bronze-incremental"
    silver = "${local.name_prefix}-silver"
    gold   = local.gold_job_name
  }
  september_job_arns  = [for name in values(local.september_jobs) : "arn:aws:glue:${var.aws_region}:${local.september_account}:job/${name}"]
  september_contract  = jsondecode(file("${path.module}/../pipelines/ingestion/schemas/september_landing_contract.json"))
  september_files     = keys(local.september_contract.files)
  september_tables    = sort([for source in values(local.september_contract.files) : source.table])
  september_landing   = "artifacts/manifests/incremental/lote=03/_published.json"
  september_gate_base = "manifests/september-workflow/${local.publication_run_id}"
  september_gates     = { for step in ["start", "silver", "gold", "final"] : step => "${local.september_gate_base}/${step}.json" }
  september_reception = [for file in local.september_files : "reception/september/${local.publication_run_id}/${file}"]
  september_landing_objects = concat([local.september_landing], [
    for file in local.september_files : "landing/incremental/lote=03/${file}"
  ])
  september_bronze_run   = "bronze/incremental/lote=03/runs/${local.publication_run_id}"
  september_bronze_paths = [for table in local.september_tables : "${local.september_bronze_run}/fuente=${table}"]
  september_silver_run   = "silver/runs/execution_id=${try(var.september_workflow.silver_id, local.publication_run_id)}"
  september_gold_run     = "gold/runs/execution_id=${try(var.september_workflow.gold_id, local.publication_run_id)}"

  september_gold_runs = distinct(concat(
    [local.september_gold_run],
    [for id in compact([try(var.september_workflow.gold_receipt_id, null)]) : "gold/runs/execution_id=${id}"]
  ))
  september_gold_env = var.gold_monthly_aggregates_enabled ? "CUSTOMER_CEIBA_GOLD_MONTHLY_AGGREGATES=016" : "CUSTOMER_CEIBA_SEPTEMBER_WORKFLOW=1"

  september_functions = local.september_enabled ? toset(["landing", "control"]) : toset([])
  september_batch_keys = {
    "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["lote_03"] }
    Null                        = { "dynamodb:LeadingKeys" = "false" }
  }

  september_job_config = local.september_enabled ? {
    for stage, key in { bronze = "bronze-incremental", silver = "silver", gold = "gold" } :
    stage => {
      job         = local.september_jobs[stage]
      script      = "s3://${module.storage.bucket_name}/${try(local.phase2_glue_jobs[key].script_key, "missing")}"
      zip         = "s3://${module.storage.bucket_name}/${try(local.phase2_glue_jobs[key].zip_key, "missing")}"
      timeout     = try(local.phase2_glue_jobs[key].timeout_minutes, 0)
      revision    = var.september_workflow.revision
      execution   = stage == "bronze" ? null : var.september_workflow["${stage}_id"]
      predecessor = stage == "bronze" ? null : var.september_workflow["${stage}_predecessor"]
      table       = stage == "bronze" ? aws_dynamodb_table.etl_batches.name : try(aws_dynamodb_table.publication_control[stage].name, "")
      protected = merge(
        { bucket = module.storage.bucket_name },
        stage == "bronze" ? {
          "control-table"     = aws_dynamodb_table.batch_control.name
          "etl-control-table" = aws_dynamodb_table.etl_batches.name
          } : {
          artifact_revision = var.september_workflow.revision
          bucket_owner      = local.september_account
          etl_control_table = try(aws_dynamodb_table.publication_control[stage].name, "")
        },
        stage == "silver" ? {
          bronze_control_table     = aws_dynamodb_table.etl_batches.name
          historical_inventory_key = local.silver_inventory_key
        } : {},
        stage == "gold" ? {
          silver_control_table        = try(aws_dynamodb_table.publication_control["silver"].name, "")
          hmac_secret_id              = module.security.customer_hmac_secret_arn
          hmac_secret_version_id      = try(local.silver_gold_jobs.gold.hmac_secret_version_id, "")
          warehouse_secret_id         = module.security.neon_dw_secret_arn
          warehouse_secret_version_id = try(local.silver_gold_jobs.gold.warehouse_secret_version_id, "")
          timestamp_basis             = "utc"
          "customer-driver-env-vars"  = local.september_gold_env
        } : {}
      )
    }
  } : {}

  september_settings = local.september_enabled ? merge(local.september_job_config, {
    bucket           = module.storage.bucket_name
    owner            = local.september_account
    revision         = var.september_workflow.revision
    previous_sources = var.september_workflow.prior_sources
    quarantine       = var.september_workflow.quarantine
  }) : null

  september_control_env = local.september_enabled ? jsonencode(merge(local.september_settings, {
    # Bronze uses the batch control record instead of a Silver/Gold publication identity.
    bronze = {
      for key, value in local.september_job_config.bronze : key => value
      if !contains(["execution", "predecessor", "revision"], key)
    }
  })) : ""
  september_control_env_bytes = length(jsonencode({
    WORKFLOW = base64gzip(local.september_control_env)
  }))

  september_lambda_trust = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }]
  })
}

resource "aws_cloudwatch_log_group" "september_lambda" {
  for_each          = local.september_functions
  name              = "/aws/lambda/${local.september_name}-${each.key}"
  retention_in_days = 7
}

resource "aws_iam_role" "september_lambda" {
  for_each           = local.september_functions
  name               = "${local.september_name}-${each.key}"
  assume_role_policy = local.september_lambda_trust
}

resource "aws_lambda_function" "september" {
  for_each                       = local.september_functions
  function_name                  = "${local.september_name}-${each.key}"
  role                           = aws_iam_role.september_lambda[each.key].arn
  runtime                        = "python3.11"
  architectures                  = ["x86_64"]
  handler                        = "orchestration.${each.key}.handler"
  filename                       = var.september_workflow.artifact_path
  source_code_hash               = try(filebase64sha256(var.september_workflow.artifact_path), null)
  memory_size                    = each.key == "landing" ? 3008 : 1024
  timeout                        = each.key == "landing" ? 895 : 300
  reserved_concurrent_executions = -1

  environment {
    variables = each.key == "landing" ? {
      BUCKET        = module.storage.bucket_name
      BUCKET_OWNER  = local.september_account
      REVISION      = var.september_workflow.revision
      LANDING_TABLE = aws_dynamodb_table.batch_control.name
      } : {
      WORKFLOW = base64gzip(local.september_control_env)
    }
  }

  lifecycle {
    precondition {
      condition     = try(filesha256(var.september_workflow.artifact_path) == var.september_workflow.artifact_sha256, false)
      error_message = "Build and verify the September Lambda ZIP locally before deployment."
    }
    precondition {
      condition     = each.key != "control" || local.september_control_env_bytes <= 3500
      error_message = "The serialized September Lambda environment exceeds the 3500-byte planning budget."
    }
  }
  depends_on = [aws_iam_role_policy.september_landing, aws_iam_role_policy.september_control]
}

resource "aws_cloudwatch_log_group" "september_states" {
  count             = local.september_enabled ? 1 : 0
  name              = "/aws/vendedlogs/states/${local.september_name}"
  retention_in_days = 7
}

resource "aws_iam_role" "september_states" {
  count = local.september_enabled ? 1 : 0
  name  = "${local.september_name}-states"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "states.amazonaws.com" }
      Condition = {
        ArnEquals    = { "aws:SourceArn" = local.september_machine_arn }
        StringEquals = { "aws:SourceAccount" = local.september_account }
      }
    }]
  })
}

resource "aws_iam_role_policy" "september_states" {
  count = local.september_enabled ? 1 : 0
  name  = "workflow"
  role  = aws_iam_role.september_states[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "lambda:InvokeFunction", Resource = [for fn in aws_lambda_function.september : fn.arn] },
      { Effect = "Allow", Action = "glue:StartJobRun", Resource = local.september_job_arns },
      {
        Effect = "Allow", Resource = "*"
        Action = [
          "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery",
          "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups",
        ]
      },
    ]
  })
}

resource "aws_sfn_state_machine" "september" {
  count      = local.september_enabled ? 1 : 0
  name       = local.september_name
  type       = "STANDARD"
  role_arn   = aws_iam_role.september_states[0].arn
  definition = jsonencode(local.september_definition)

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.september_states[0].arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  lifecycle {
    precondition {
      condition = try(
        var.silver_operations_enabled && var.gold_operations_enabled &&
        local.silver_release_revision == var.september_workflow.revision &&
        var.september_workflow.quarantine.key == local.silver_quarantine[var.september_workflow.revision] &&
        var.september_workflow.prior_sources.historical.manifest_key == local.silver_inventory_key &&
        alltrue([for batch in ["01", "02"] :
          var.september_workflow.prior_sources[batch].manifest_key == "${local.silver_bronze_runs["lote_${batch}"]}/_published.json"
        ]) &&
        var.gold_release.timestamp_basis == "utc" &&
        alltrue([for job in ["bronze-incremental", "silver", "gold"] :
          contains(keys(module.glue.phase2_jobs), job) &&
          basename(dirname(local.phase2_glue_jobs[job].script_key)) == var.september_workflow.revision &&
          local.phase2_glue_jobs[job].timeout_minutes >= (job == "bronze-incremental" ? 15 : 30)
        ]),
        false
      )
      error_message = "Enable matching reviewed Glue releases, protect the same revision, preserve the historical sources and configure at least 30 minutes for Silver and Gold."
    }
  }

  depends_on = [aws_iam_role_policy.september_states, aws_iam_role_policy_attachment.september_jobs]
}

output "september_workflow" {
  value = local.september_enabled ? {
    state_machine_arn = aws_sfn_state_machine.september[0].arn
    operator_arn      = aws_iam_role.september_operator["operator"].arn
    gate_approver_arn = aws_iam_role.september_operator["approver"].arn
    jobs              = local.september_jobs
    reception_prefix  = "reception/september/"
    gates_prefix      = "manifests/september-workflow/"
  } : null
}

output "september_approval_settings" {
  description = "Export to a restricted local file for release approval drafting."
  sensitive   = true
  value       = local.september_settings
}
