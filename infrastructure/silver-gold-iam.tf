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

  silver_iam = [
    {
      Sid      = "ReadBronzeControl"
      Effect   = "Allow"
      Action   = "dynamodb:GetItem"
      Resource = aws_dynamodb_table.etl_batches.arn
      Condition = {
        "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = local.silver_bronze_batch_ids }
        Null                        = { "dynamodb:LeadingKeys" = "false" }
      }
    },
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
  ]

  gold_iam = [
    {
      Sid       = "ReadSilverControl"
      Effect    = "Allow"
      Action    = "dynamodb:GetItem"
      Resource  = try(aws_dynamodb_table.publication_control["silver"].arn, null)
      Condition = local.own_control_keys.silver
    },
    {
      Sid    = "ReadSilverPublicationVersions"
      Effect = "Allow"
      Action = "s3:GetObjectVersion"
      Resource = [
        "${local.lakehouse_arn}/${local.publication_runs.silver}/_published.json",
        "${local.lakehouse_arn}/${local.publication_runs.silver}/*.parquet",
      ]
    },
  ]
}

resource "aws_iam_role" "silver_gold" {
  for_each = local.silver_gold_jobs

  name = "${local.name_prefix}-${each.key}-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "glue.amazonaws.com" }
    }]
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
        Action   = ["dynamodb:PutItem", "dynamodb:ConditionCheckItem"]
        Resource = aws_dynamodb_table.publication_control[each.key].arn
        Condition = merge(local.own_control_keys[each.key], {
          "ForAnyValue:StringEquals" = { "dynamodb:EnclosingOperation" = "TransactWriteItems" }
        })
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
        Resource = concat(
          [for key in [each.value.script_key, each.value.zip_key] : "${local.lakehouse_arn}/${key}"],
          each.key == "gold" ? ["${local.lakehouse_arn}/${dirname(each.value.script_key)}/ceiba_gold.gluewheels.zip"] : [],
        )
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
        Resource = [for path in local.publication_work_paths[each.key] : "${local.lakehouse_arn}/${path}/*"]
      },
      {
        Sid    = "CleanOwnTemporaries"
        Effect = "Allow"
        Action = "s3:DeleteObject"
        Resource = concat(
          ["${local.lakehouse_arn}/${local.silver_gold_temp[each.key]}/*"],
          each.key == "silver" ? [for path in local.silver_staging_paths : "${local.lakehouse_arn}/${path}/*"] : [],
        )
      },
      {
        Sid      = "CreateOwnLogGroups"
        Effect   = "Allow"
        Action   = "logs:CreateLogGroup"
        Resource = [for type in ["error", "output"] : "${trimsuffix(aws_cloudwatch_log_group.silver_gold["${each.key}/${type}"].arn, ":*")}:*"]
      },
      {
        Sid      = "WriteOwnLogStreams"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [for type in ["error", "output"] : "${trimsuffix(aws_cloudwatch_log_group.silver_gold["${each.key}/${type}"].arn, ":*")}:log-stream:*"]
      }],
      [for statement in local.silver_iam : statement if each.key == "silver"],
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
          Resource = "${local.lakehouse_arn}/manifests/gold-approvals/${basename(dirname(each.value.script_key))}/*.json"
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
        [
          "${local.lakehouse_arn}/${each.value.historical_inventory_key}",
          "${local.lakehouse_arn}/manifests/silver-input/*.json",
          "${local.lakehouse_arn}/manifests/authorizations/*.json",
          "${local.lakehouse_arn}/manifests/silver-approvals/${basename(dirname(each.value.script_key))}/*.json",
        ],
      )
    }]
  })
}

resource "aws_iam_role_policy_attachment" "silver_input" {
  for_each = aws_iam_policy.silver_input

  role       = aws_iam_role.silver_gold[each.key].name
  policy_arn = each.value.arn
}
