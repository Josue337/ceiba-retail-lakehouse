locals {
  september_glue_catalog   = "arn:aws:glue:${var.aws_region}:${local.september_account}:catalog"
  september_catalog_db     = "arn:aws:glue:${var.aws_region}:${local.september_account}:database/ceiba_analitica_*"
  september_catalog_tables = "arn:aws:glue:${var.aws_region}:${local.september_account}:table/ceiba_analitica_*/*"
  september_approvals = local.september_enabled ? [
    for stage in ["silver", "gold"] :
    "manifests/${stage}-approvals/${var.september_workflow.revision}/${var.september_workflow["${stage}_id"]}.json"
  ] : []
  september_control_manifests = concat(
    local.september_approvals,
    [local.september_landing, "${local.september_bronze_run}/_published.json",
      "${local.september_silver_run}/_published.json",
      local.silver_input_manifest,
    ],
    [for run in local.september_gold_runs : "${run}/_published.json"],
    compact([try(var.september_workflow.quarantine.key, null)])
  )
  september_control_data = concat(
    [for prefix in local.september_bronze_paths : "${prefix}/*.parquet"],
    ["${local.september_silver_run}/*/*.parquet"],
    [for run in local.september_gold_runs : "${run}/data/*/*.parquet"]
  )
  september_log_statements = {
    for stage, group in aws_cloudwatch_log_group.september_lambda : stage => {
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${group.arn}:log-stream:*"
    }
  }
  september_stage_directory = "silver/_staging/execution_id=${try(var.september_workflow.silver_id, local.publication_run_id)}/lote=03"
}

resource "aws_iam_role_policy" "september_landing" {
  count = local.september_enabled ? 1 : 0
  name  = "landing"
  role  = aws_iam_role.september_lambda["landing"].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.september_log_statements.landing,
      { Effect = "Allow", Action = "s3:GetBucketVersioning", Resource = local.lakehouse_arn },
      {
        Effect   = "Allow"
        Action   = "s3:GetObjectVersion"
        Resource = [for key in concat(local.september_reception, [local.september_gates.start]) : "${local.lakehouse_arn}/${key}"]
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = [for key in local.september_landing_objects : "${local.lakehouse_arn}/${key}"]
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = {
          StringEquals  = { "s3:prefix" = local.september_landing_objects }
          NumericEquals = { "s3:max-keys" = "1" }
        }
      },
      {
        Effect    = "Allow"
        Action    = "s3:PutObject"
        Resource  = [for key in local.september_landing_objects : "${local.lakehouse_arn}/${key}"]
        Condition = { StringEquals = { "s3:if-none-match" = "*" } }
      },
      {
        Effect    = "Allow"
        Action    = ["dynamodb:GetItem", "dynamodb:PutItem"]
        Resource  = aws_dynamodb_table.batch_control.arn
        Condition = local.september_batch_keys
      },
    ]
  })
}

resource "aws_iam_role_policy" "september_control" {
  count = local.september_enabled ? 1 : 0
  name  = "verify"
  role  = aws_iam_role.september_lambda["control"].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      local.september_log_statements.control,
      { Effect = "Allow", Action = ["s3:GetBucketVersioning", "s3:GetBucketPolicy"], Resource = local.lakehouse_arn },
      {
        Effect   = "Allow", Action = "s3:GetObjectVersion"
        Resource = [for key in concat(local.september_control_manifests, local.september_control_data) : "${local.lakehouse_arn}/${key}"]
      },
      {
        Effect   = "Allow", Action = "s3:GetObject"
        Resource = [for key in concat(local.september_control_data, [for step in ["silver", "gold", "final"] : local.september_gates[step]]) : "${local.lakehouse_arn}/${key}"]
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = {
          StringLike    = { "s3:prefix" = [for step in ["silver", "gold", "final"] : local.september_gates[step]] }
          NumericEquals = { "s3:max-keys" = "1" }
        }
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = {
          StringLike = { "s3:prefix" = concat(
            [for path in local.september_bronze_paths : "${path}/"],
            ["${local.september_silver_run}/*/"], [for run in local.september_gold_runs : "${run}/data/"]
          ) }
        }
      },
      {
        Effect    = "Allow"
        Action    = "dynamodb:GetItem"
        Resource  = aws_dynamodb_table.etl_batches.arn
        Condition = local.september_batch_keys
      },
      { Effect = "Allow", Action = ["glue:GetJob", "glue:GetJobRun"], Resource = local.september_job_arns },
      { Effect = "Allow", Action = ["glue:GetDatabase", "glue:GetTables"], Resource = [
        local.september_glue_catalog, local.september_catalog_db, local.september_catalog_tables,
      ] },
      ], [
      for stage in ["silver", "gold"] : {
        Effect   = "Allow"
        Action   = "dynamodb:GetItem"
        Resource = aws_dynamodb_table.publication_control[stage].arn
        Condition = merge(local.own_control_keys[stage], {
          "ForAnyValue:StringEquals" = { "dynamodb:EnclosingOperation" = "TransactGetItems" }
        })
      }
    ])
  })
}

locals {
  september_jobs_statements = {
    bronze = [
      {
        Effect   = "Allow", Action = "s3:GetObjectVersion"
        Resource = [for key in local.september_landing_objects : "${local.lakehouse_arn}/${key}"]
      },
      {
        Effect   = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = [for path in local.september_bronze_paths : "${local.lakehouse_arn}/${path}/*"]
      },
      {
        Effect   = "Allow", Action = "s3:GetObject"
        Resource = [for path in local.september_bronze_paths : "${local.lakehouse_arn}/${path}"]
      },
      {
        Effect   = "Allow", Action = ["s3:PutObject", "s3:GetObjectVersion"]
        Resource = "${local.lakehouse_arn}/${local.september_bronze_run}/_published.json"
      },
      {
        Effect   = "Deny", Action = ["s3:PutObject", "s3:GetObjectVersion"]
        Resource = "${local.lakehouse_arn}/bronze/incremental/lote=03/runs/*/*/_published.json"
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = { StringLike = { "s3:prefix" = concat(
          local.september_bronze_paths, [for path in local.september_bronze_paths : "${path}/*"]
        ) } }
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = {
          StringLike = { "s3:prefix" = [
            "bronze/incremental/lote=03/", "bronze/incremental/lote=03/runs/", "${local.september_bronze_run}/"
          ] }
          StringEquals  = { "s3:delimiter" = "/" }
          NumericEquals = { "s3:max-keys" = "1" }
        }
      },
      {
        Effect    = "Allow", Action = "dynamodb:GetItem"
        Resource  = aws_dynamodb_table.batch_control.arn
        Condition = local.september_batch_keys
      },
      {
        Effect    = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem"]
        Resource  = aws_dynamodb_table.etl_batches.arn
        Condition = local.september_batch_keys
      },
    ]
    silver = [
      {
        Effect    = "Allow", Action = "dynamodb:GetItem"
        Resource  = aws_dynamodb_table.etl_batches.arn
        Condition = local.september_batch_keys
      },
      {
        Effect = "Allow", Action = "s3:GetObjectVersion"
        Resource = concat(
          ["${local.lakehouse_arn}/${local.september_landing}", "${local.lakehouse_arn}/${local.september_bronze_run}/_published.json"],
          ["${local.lakehouse_arn}/${local.september_stage_directory}/*.parquet"],
          [for path in local.september_bronze_paths : "${local.lakehouse_arn}/${path}/*.parquet"]
        )
      },
      {
        Effect = "Allow", Action = "s3:GetObject"
        Resource = concat(
          ["${local.lakehouse_arn}/${local.september_stage_directory}", "${local.lakehouse_arn}/${local.september_stage_directory}/*"],
          [for path in local.september_bronze_paths : "${local.lakehouse_arn}/${path}/*.parquet"]
        )
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = { StringLike = { "s3:prefix" = concat(
          [for path in local.september_bronze_paths : "${path}/"], ["${local.september_stage_directory}/*"]
        ) } }
      },
      {
        Effect = "Allow", Action = "s3:ListBucket", Resource = local.lakehouse_arn
        Condition = {
          StringLike    = { "s3:prefix" = [local.september_stage_directory] }
          StringEquals  = { "s3:delimiter" = "/" }
          NumericEquals = { "s3:max-keys" = "1" }
        }
      },
      {
        Effect   = "Allow", Action = ["s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = "${local.lakehouse_arn}/${local.september_stage_directory}/*"
      },
    ]
    gold = [
      {
        Effect = "Allow", Action = "s3:GetObjectVersion"
        Resource = [
          "${local.lakehouse_arn}/${local.september_silver_run}/_published.json",
          "${local.lakehouse_arn}/${local.september_silver_run}/operational/*/*.parquet",
          "${local.lakehouse_arn}/${local.september_silver_run}/catalogs/*/*.parquet",
        ]
      },
    ]
  }
}

resource "aws_iam_policy" "september_jobs" {
  for_each = local.september_enabled ? toset(["bronze", "silver", "gold"]) : toset([])
  name     = "${local.september_name}-${each.key}-scope"
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.september_jobs_statements[each.key]
  })
}

resource "aws_iam_role_policy_attachment" "september_jobs" {
  for_each   = aws_iam_policy.september_jobs
  role       = each.key == "bronze" ? local.bronze_incremental_role_name : aws_iam_role.silver_gold[each.key].name
  policy_arn = each.value.arn
  depends_on = [module.security]
}

resource "aws_iam_role" "september_operator" {
  for_each = local.september_enabled ? toset(["operator", "approver"]) : toset([])
  name     = "${local.september_name}-${each.key}"

  lifecycle {
    precondition {
      condition = var.operational_identity_userids == null ? true : (
        var.september_workflow["${each.key}_arn"] ==
        local.operational_entry_arns[each.key]
      )
      error_message = "The configured September principal must match its operational entry role."
    }
  }
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "sts:AssumeRole"
      Principal = {
        AWS = lookup(local.operational_entry_arns, each.key, var.september_workflow["${each.key}_arn"])
      }
    }]
  })
}

resource "aws_iam_role_policy" "september_operator" {
  for_each = aws_iam_role.september_operator
  name     = "workflow"
  role     = each.value.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Effect    = "Allow"
      Action    = "s3:PutObject"
      Resource  = [for key in(each.key == "operator" ? local.september_reception : values(local.september_gates)) : "${local.lakehouse_arn}/${key}"]
      Condition = { StringEquals = { "s3:if-none-match" = "*" } }
      }], [for statement in [
      { Effect = "Allow", Action = "states:StartExecution", Resource = local.september_machine_arn },
      {
        Effect   = "Allow", Action = ["states:DescribeExecution", "states:GetExecutionHistory", "states:StopExecution"]
        Resource = "arn:aws:states:${var.aws_region}:${local.september_account}:execution:${local.september_name}:*"
      },
      ] : statement if each.key == "operator"], [
      for statement in [
        {
          Effect   = "Allow"
          Action   = "s3:GetBucketVersioning"
          Resource = local.lakehouse_arn
        },
        {
          Effect = "Allow"
          Action = "s3:GetObjectVersion"
          Resource = [
            for key in distinct(concat(
              local.september_control_manifests,
              values(local.september_gates),
              [for ref in values(var.september_workflow.prior_sources) : ref.manifest_key]
            )) : "${local.lakehouse_arn}/${key}"
          ]
        },
        {
          Effect   = "Allow"
          Action   = ["states:DescribeExecution", "states:GetExecutionHistory"]
          Resource = "arn:aws:states:${var.aws_region}:${local.september_account}:execution:${local.september_name}:*"
        }
    ] : statement if each.key == "approver"])
  })
}
