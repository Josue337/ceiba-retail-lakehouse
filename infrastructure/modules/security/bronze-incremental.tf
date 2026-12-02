locals {
  incremental_landing_keys = [
    "landing/incremental/lote=01/clientes.csv",
    "landing/incremental/lote=01/detalle_factura.csv",
    "landing/incremental/lote=01/facturas.csv",
    "landing/incremental/lote=01/pagos_factura.csv",
    "landing/incremental/lote=02/clientes.jsonl",
    "landing/incremental/lote=02/ventas.jsonl",
    "artifacts/manifests/incremental/lote=01/_published.json",
    "artifacts/manifests/incremental/lote=02/_published.json",
  ]

  incremental_batch_ids = ["lote_01", "lote_02"]
  incremental_tables    = ["cliente", "factura", "detalle_factura", "pago_factura"]

  # Each ? matches one character, including /. The writer validates UUID hex.
  incremental_run_id_pattern = "????????????????????????????????"
  incremental_run_patterns = var.bronze_incremental == null ? [] : [
    for prefix in var.bronze_incremental.output_prefixes : "${prefix}/${local.incremental_run_id_pattern}"
  ]
  incremental_table_paths = [
    for pair in setproduct(local.incremental_run_patterns, local.incremental_tables) :
    "${pair[0]}/fuente=${pair[1]}"
  ]
  incremental_data_prefixes = var.bronze_incremental == null ? [] : concat(
    local.incremental_table_paths, [var.bronze_incremental.temp_prefix]
  )
}

resource "aws_iam_role" "bronze_incremental" {
  count = var.bronze_incremental == null ? 0 : 1

  name               = var.bronze_incremental.role_name
  assume_role_policy = data.aws_iam_policy_document.glue_assume_role.json
}

data "aws_iam_policy_document" "bronze_incremental" {
  count = var.bronze_incremental == null ? 0 : 1

  statement {
    sid       = "ReadIncrementalInputVersions"
    actions   = ["s3:GetObjectVersion"]
    resources = [for key in local.incremental_landing_keys : "${var.bucket_arn}/${key}"]
  }

  statement {
    sid       = "ReadJobArtifacts"
    actions   = ["s3:GetObject"]
    resources = [for key in var.bronze_incremental.artifact_keys : "${var.bucket_arn}/${key}"]
  }

  statement {
    sid       = "ReadLakehouseBucketConfiguration"
    actions   = ["s3:GetBucketLocation", "s3:GetBucketVersioning"]
    resources = [var.bucket_arn]
  }

  statement {
    sid       = "ListJobOutputAndTemporaryPrefixes"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      # Cover EMRFS table directory probes that may omit the trailing slash.
      values = concat(
        local.incremental_table_paths,
        [for prefix in local.incremental_data_prefixes : "${prefix}/*"]
      )
    }
  }

  statement {
    sid       = "ProbeBronzeOutputAncestors"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]

    condition {
      test     = "StringEquals"
      variable = "s3:delimiter"
      values   = ["/"]
    }

    condition {
      test     = "NumericEquals"
      variable = "s3:max-keys"
      values   = ["1"]
    }

    condition {
      test     = "StringEquals"
      variable = "s3:prefix"
      values = [
        "bronze/",
        "bronze/incremental/",
        "bronze/incremental/lote=01/",
        "bronze/incremental/lote=02/",
        "bronze/incremental/lote=01/runs/",
        "bronze/incremental/lote=02/runs/",
      ]
    }
  }

  statement {
    sid       = "ProbeBronzeOutputRunAncestors"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]

    condition {
      test     = "StringEquals"
      variable = "s3:delimiter"
      values   = ["/"]
    }

    condition {
      test     = "NumericEquals"
      variable = "s3:max-keys"
      values   = ["1"]
    }

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = [for run in local.incremental_run_patterns : "${run}/"]
    }
  }

  statement {
    sid     = "ReadParquetAndTemporaries"
    actions = ["s3:GetObject"]
    resources = concat(
      [for path in local.incremental_table_paths : "${var.bucket_arn}/${path}"],
      [for prefix in local.incremental_data_prefixes : "${var.bucket_arn}/${prefix}/*"]
    )
  }

  statement {
    sid       = "WriteParquetAndTemporaries"
    actions   = ["s3:PutObject", "s3:AbortMultipartUpload"]
    resources = [for prefix in local.incremental_data_prefixes : "${var.bucket_arn}/${prefix}/*"]
  }

  statement {
    sid       = "PublishAndReadBronzeManifestVersions"
    actions   = ["s3:PutObject", "s3:GetObjectVersion"]
    resources = [for run in local.incremental_run_patterns : "${var.bucket_arn}/${run}/_published.json"]
  }

  # Reserve the publication filename for the immediate child of a run.
  # The table wildcards remain recursive for Spark output and commit files.
  statement {
    sid       = "DenyNestedBronzeManifestPublication"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:GetObjectVersion"]
    resources = [for prefix in var.bronze_incremental.output_prefixes : "${var.bucket_arn}/${prefix}/*/*/_published.json"]
  }

  statement {
    sid       = "ReadLandingBatchControl"
    actions   = ["dynamodb:GetItem"]
    resources = [var.batch_control_table_arn]

    condition {
      test     = "ForAllValues:StringEquals"
      variable = "dynamodb:LeadingKeys"
      values   = local.incremental_batch_ids
    }

    condition {
      test     = "Null"
      variable = "dynamodb:LeadingKeys"
      values   = ["false"]
    }
  }

  statement {
    sid       = "ReadAndWriteETLBatchControl"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
    resources = [var.bronze_incremental.etl_control_table_arn]

    condition {
      test     = "ForAllValues:StringEquals"
      variable = "dynamodb:LeadingKeys"
      values   = local.incremental_batch_ids
    }

    condition {
      test     = "Null"
      variable = "dynamodb:LeadingKeys"
      values   = ["false"]
    }
  }

  statement {
    sid       = "CreateJobLogGroups"
    actions   = ["logs:CreateLogGroup"]
    resources = [for arn in var.bronze_incremental.log_group_arns : "${trimsuffix(arn, ":*")}:*"]
  }

  statement {
    sid     = "WriteJobLogStreams"
    actions = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [
      for arn in var.bronze_incremental.log_group_arns :
      "${trimsuffix(arn, ":*")}:log-stream:*"
    ]
  }
}

resource "aws_iam_role_policy" "bronze_incremental" {
  count = var.bronze_incremental == null ? 0 : 1

  name   = "${var.name_prefix}-bronze-incremental"
  role   = aws_iam_role.bronze_incremental[count.index].name
  policy = data.aws_iam_policy_document.bronze_incremental[count.index].json
}
