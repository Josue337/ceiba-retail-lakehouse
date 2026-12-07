locals {
  # IAM ? matches one character. The runtime must enforce lowercase hex IDs.
  publication_run_id = "????????????????????????????????"
  publication_runs = {
    for stage in local.silver_gold_stages :
    stage => "${stage}/runs/execution_id=${local.publication_run_id}"
  }
  silver_staging_run = "silver/_staging/execution_id=${local.publication_run_id}"
  silver_staging_paths = [
    for batch in ["historical", "01", "02"] : "${local.silver_staging_run}/lote=${batch}"
  ]
  silver_work_directories = concat(local.silver_staging_paths, [
    local.silver_staging_run,
    local.publication_runs.silver,
    local.silver_gold_temp.silver,
  ])

  silver_historical_paths = [
    for name, spec in jsondecode(file("${path.module}/../pipelines/ingestion/schemas/landing_contract.json")).sources :
    "bronze/fuente=${name}/lote=${spec.batch_id}"
  ]
  silver_bronze_batch_ids = ["lote_01", "lote_02"]
  # Avance 2 consumes the verified publications. A new Bronze publication needs
  # a reviewed change to the input manifest and this IAM scope.
  silver_bronze_runs = {
    for batch in jsondecode(file("${path.module}/../docs/evidence/bronze-incremental-validation.json")).batches :
    batch.batch_id => dirname(batch.manifest_key)
    if contains(local.silver_bronze_batch_ids, batch.batch_id)
  }
  silver_bronze_tables = [
    for pair in setproduct(values(local.silver_bronze_runs), ["cliente", "factura", "detalle_factura", "pago_factura"]) :
    "${pair[0]}/fuente=${pair[1]}"
  ]
  lakehouse_arn = module.storage.bucket_arn
  # The log-group name is already known during planning, even for new groups.
  publication_log_group_arns = {
    for key, group in aws_cloudwatch_log_group.silver_gold :
    key => "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:${group.name}"
  }
  own_control_keys = {
    for stage in local.silver_gold_stages : stage => {
      "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = [stage == "gold" ? "ceiba-retail-gold" : "ceiba-retail"] }
      Null                        = { "dynamodb:LeadingKeys" = "false" }
    }
  }

  publication_work_paths = {
    silver = concat(
      [local.publication_runs.silver, local.silver_gold_temp.silver],
      local.silver_staging_paths,
    )
    gold = [local.publication_runs.gold, local.silver_gold_temp.gold]
  }

  silver_read_bronze_control = {
    Sid      = "ReadBronzeControl"
    Effect   = "Allow"
    Action   = "dynamodb:GetItem"
    Resource = aws_dynamodb_table.etl_batches.arn
    Condition = {
      "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = local.silver_bronze_batch_ids }
      Null                        = { "dynamodb:LeadingKeys" = "false" }
    }
  }

  silver_iam = [
    local.silver_read_bronze_control,
    {
      Sid      = "ReadIncrementalParquetMetadata"
      Effect   = "Allow"
      Action   = "s3:GetObject"
      Resource = [for path in local.silver_bronze_tables : "${local.lakehouse_arn}/${path}/*.parquet"]
    },
    {
      Sid      = "ListIncrementalParquetInventory"
      Effect   = "Allow"
      Action   = "s3:ListBucket"
      Resource = local.lakehouse_arn
      Condition = {
        StringEquals = { "s3:prefix" = [for path in local.silver_bronze_tables : "${path}/"] }
      }
    },
    {
      Sid    = "ReadIncrementalBronzeVersions"
      Effect = "Allow"
      Action = "s3:GetObjectVersion"
      Resource = concat(
        [for path in local.silver_bronze_tables : "${local.lakehouse_arn}/${path}/*.parquet"],
        [for path in values(local.silver_bronze_runs) : "${local.lakehouse_arn}/${path}/_published.json"],
      )
    },
    {
      Sid      = "ReadSilverDirectoryMarkers"
      Effect   = "Allow"
      Action   = "s3:GetObject"
      Resource = [for path in local.silver_work_directories : "${local.lakehouse_arn}/${path}"]
    },
    {
      Sid      = "ProbeSilverDirectoriesWithoutSlash"
      Effect   = "Allow"
      Action   = "s3:ListBucket"
      Resource = local.lakehouse_arn
      Condition = {
        StringLike    = { "s3:prefix" = local.silver_work_directories }
        StringEquals  = { "s3:delimiter" = "/" }
        NumericEquals = { "s3:max-keys" = "1" }
      }
    },
  ]

  silver_event_iam = [
    {
      Sid      = "ListSilverSparkEvents"
      Effect   = "Allow"
      Action   = "s3:ListBucket"
      Resource = local.lakehouse_arn
      Condition = {
        StringLike = { "s3:prefix" = [local.silver_event_prefix, "${local.silver_event_prefix}/*"] }
      }
    },
    {
      Sid      = "WriteSilverSparkEvents"
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:GetObject", "s3:AbortMultipartUpload"]
      Resource = "${local.lakehouse_arn}/${local.silver_event_prefix}/*"
    },
  ]

  gold_staging_path = "${local.silver_gold_temp.gold}/execution_id=${local.publication_run_id}"
  gold_staging_directories = concat([
    "artifacts", "artifacts/temp", local.silver_gold_temp.gold, local.gold_staging_path,
    local.publication_runs.gold, "${local.publication_runs.gold}/data",
    "${local.silver_gold_temp.gold}/output",
    "${local.silver_gold_temp.gold}/output/execution_id=${local.publication_run_id}*",
    ], flatten([
      for group in ["operational", "catalogs"] : [
        "${local.gold_staging_path}/${group}", "${local.gold_staging_path}/${group}/*"
      ]
  ]))

  gold_iam = [
    {
      Sid    = "ReadGoldPublicationReceiptsAndData"
      Effect = "Allow"
      Action = ["s3:GetObject", "s3:GetObjectVersion"]
      Resource = [
        "${local.lakehouse_arn}/${local.publication_runs.gold}/_published.json",
        "${local.lakehouse_arn}/${local.publication_runs.gold}/_physical_v1.json",
        "${local.lakehouse_arn}/${local.publication_runs.gold}/data/*",
      ]
    },
    {
      Sid    = "CreateGoldPublicationReceiptsAndData"
      Effect = "Allow"
      Action = "s3:PutObject"
      Resource = [
        "${local.lakehouse_arn}/${local.publication_runs.gold}/_published.json",
        "${local.lakehouse_arn}/${local.publication_runs.gold}/_physical_v1.json",
        "${local.lakehouse_arn}/${local.publication_runs.gold}/data/*.parquet",
      ]
      Condition = { StringEquals = { "s3:if-none-match" = "*" } }
    },
    {
      Sid       = "ReadSilverControl"
      Effect    = "Allow"
      Action    = "dynamodb:GetItem"
      Resource  = try(aws_dynamodb_table.publication_control["silver"].arn, null)
      Condition = local.own_control_keys.silver
    },
    {
      Sid       = "ReadCommittedSilverManifest"
      Effect    = "Allow"
      Action    = "s3:GetObjectVersion"
      Resource  = "${local.lakehouse_arn}/${local.d22_release.silver.manifest_key}"
      Condition = { StringEquals = { "s3:VersionId" = local.d22_release.silver.manifest_version_id } }
    },
    {
      Sid      = "ReadSilverPublicationVersions"
      Effect   = "Allow"
      Action   = "s3:GetObjectVersion"
      Resource = ["${local.lakehouse_arn}/${dirname(local.d22_release.silver.manifest_key)}/*.parquet"]
    },
    {
      Sid    = "ReadGoldStagingDirectoryMarkers"
      Effect = "Allow"
      Action = "s3:GetObject"
      Resource = [
        for path in local.gold_staging_directories : "${local.lakehouse_arn}/${path}"
      ]
    },
    {
      Sid      = "ProbeGoldDirectoriesWithoutSlash"
      Effect   = "Allow"
      Action   = "s3:ListBucket"
      Resource = local.lakehouse_arn
      Condition = {
        StringLike    = { "s3:prefix" = local.gold_staging_directories }
        StringEquals  = { "s3:delimiter" = "/" }
        NumericEquals = { "s3:max-keys" = "1" }
      }
    },
  ]
}

resource "aws_iam_role" "silver_gold" {
  for_each = local.silver_gold_jobs

  name = "${local.name_prefix}-${each.key}-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [merge({
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "glue.amazonaws.com" }
      }, each.key == "silver" ? {
      Condition = {
        StringEquals = {
          "aws:SourceAccount" = data.aws_caller_identity.current.account_id
        }
        ArnEquals = {
          "aws:SourceArn" = local.silver_operator_job_arn
        }
      }
    } : {})]
  })
}

resource "aws_iam_role_policy" "silver_gold" {
  for_each = local.silver_gold_jobs

  name = "${local.name_prefix}-${each.key}"
  role = aws_iam_role.silver_gold[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Sid      = "ReadOwnControlTransactionally"
        Effect   = "Allow"
        Action   = "dynamodb:GetItem"
        Resource = aws_dynamodb_table.publication_control[each.key].arn
        Condition = merge(local.own_control_keys[each.key], {
          "ForAnyValue:StringEquals" = { "dynamodb:EnclosingOperation" = "TransactGetItems" }
        })
      },
      {
        Sid      = "WriteOwnControlTransactionally"
        Effect   = "Allow"
        Action   = "dynamodb:PutItem"
        Resource = aws_dynamodb_table.publication_control[each.key].arn
        Condition = merge(local.own_control_keys[each.key], {
          "ForAnyValue:StringEquals" = { "dynamodb:EnclosingOperation" = "TransactWriteItems" }
        })
      },
      {
        # ConditionCheckItem is itself a transaction-only permission.
        Sid       = "CheckOwnControlTransactionally"
        Effect    = "Allow"
        Action    = "dynamodb:ConditionCheckItem"
        Resource  = aws_dynamodb_table.publication_control[each.key].arn
        Condition = local.own_control_keys[each.key]
      },
      {
        Sid      = "ReadBucketConfiguration"
        Effect   = "Allow"
        Action   = ["s3:GetBucketLocation", "s3:GetBucketVersioning"]
        Resource = local.lakehouse_arn
      },
      {
        Sid    = "ReadApprovedArtifacts"
        Effect = "Allow"
        Action = "s3:GetObject"
        Resource = [for key in(each.key == "gold" ? [for path in local.gold_artifacts : path if basename(path) != "release.json"] : concat(
          [each.value.script_key, each.value.zip_key],
          local.silver_active_legacy ? ["${dirname(each.value.script_key)}/${local.silver_legacy_sdk}"] : [],
        )) : "${local.lakehouse_arn}/${key}"]
      },
      {
        Sid      = "ListOwnWork"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = local.lakehouse_arn
        Condition = {
          StringLike = { "s3:prefix" = [for path in local.publication_work_paths[each.key] : "${path}/*"] }
        }
      },
      {
        Sid      = "ProbeWorkingDirectoryAncestors"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = local.lakehouse_arn
        Condition = {
          StringLike = {
            "s3:prefix" = concat(
              ["${each.key}/", "${each.key}/runs/", "artifacts/", "artifacts/temp/"],
              each.key == "silver" ? ["silver/_staging/", "${local.silver_staging_run}/"] : [],
            )
          }
          StringEquals  = { "s3:delimiter" = "/" }
          NumericEquals = { "s3:max-keys" = "1" }
        }
      },
      {
        Sid      = "ReadAndWriteOwnWork"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
        Resource = [for path in local.publication_work_paths[each.key] : "${local.lakehouse_arn}/${path}/*" if each.key != "gold" || path == local.silver_gold_temp.gold]
      },
      {
        Sid      = "CleanOwnTemporaries"
        Effect   = "Allow"
        Action   = "s3:DeleteObject"
        Resource = ["${local.lakehouse_arn}/${local.silver_gold_temp[each.key]}/*"]
      },
      {
        Sid      = "CreateOwnLogGroups"
        Effect   = "Allow"
        Action   = "logs:CreateLogGroup"
        Resource = [for type in ["error", "output"] : "${local.publication_log_group_arns["${each.key}/${type}"]}:*"]
      },
      {
        Sid      = "WriteOwnLogStreams"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [for type in ["error", "output"] : "${local.publication_log_group_arns["${each.key}/${type}"]}:log-stream:*"]
      }],
      [for statement in local.silver_iam : statement if each.key == "silver"],
      [for statement in local.silver_event_iam : statement if each.key == "silver" && local.silver_recovery_active],
      [for statement in local.gold_iam : statement if each.key == "gold"],
      [for statement in [
        {
          Sid       = "ReadApprovedCustomerHmacVersion"
          Effect    = "Allow"
          Action    = "secretsmanager:GetSecretValue"
          Resource  = module.security.customer_hmac_secret_arn
          Condition = { StringEquals = { "secretsmanager:VersionId" = each.value.hmac_secret_version_id } }
        },
        {
          Sid       = "ReadApprovedWarehouseVersion"
          Effect    = "Allow"
          Action    = "secretsmanager:GetSecretValue"
          Resource  = module.security.neon_dw_secret_arn
          Condition = { StringEquals = { "secretsmanager:VersionId" = each.value.warehouse_secret_version_id } }
        },
        {
          Sid      = "ReadGoldReleaseApprovals"
          Effect   = "Allow"
          Action   = "s3:GetObjectVersion"
          Resource = [for key in local.gold_approval_keys : "${local.lakehouse_arn}/${key}"]
        },
      ] : statement if each.key == "gold"],
    )
  })
}

# Preserve the explicit historical partitions within the IAM role inline
# policy quota by granting these read-only inputs in a dedicated policy.
resource "aws_iam_policy" "silver_input" {
  for_each = { for stage, job in local.silver_gold_jobs : stage => job if stage == "silver" }

  name = "${local.name_prefix}-silver-input"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "ReadHistoricalBronzeAndInputManifestVersions"
      Effect = "Allow"
      Action = "s3:GetObjectVersion"
      Resource = concat(
        [for path in local.silver_historical_paths : "${local.lakehouse_arn}/${path}/*.parquet"],
        [for path in local.silver_historical_paths : "${local.lakehouse_arn}/${path}/_published.json"],
        [for path in concat(local.silver_sources[local.silver_active_revision], [local.silver_approval[local.silver_active_revision]]) : "${local.lakehouse_arn}/${path}"],
      )
    }]
  })
}

resource "aws_iam_role_policy_attachment" "silver_input" {
  for_each = aws_iam_policy.silver_input

  role       = aws_iam_role.silver_gold[each.key].name
  policy_arn = each.value.arn
}
