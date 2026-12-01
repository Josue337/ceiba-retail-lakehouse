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
  incremental_write_prefixes = var.bronze_incremental == null ? toset([]) : setunion(
    var.bronze_incremental.output_prefixes,
    toset([var.bronze_incremental.temp_prefix])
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
    sid       = "LocateLakehouseBucket"
    actions   = ["s3:GetBucketLocation"]
    resources = [var.bucket_arn]
  }

  statement {
    sid       = "ListJobOutputAndTemporaryPrefixes"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = [for prefix in local.incremental_write_prefixes : "${prefix}/*"]
    }
  }

  statement {
    sid       = "ReadAndWriteJobOutputAndTemporaries"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = [for prefix in local.incremental_write_prefixes : "${var.bucket_arn}/${prefix}/*"]
  }

  statement {
    sid       = "ReadLandingBatchControl"
    actions   = ["dynamodb:GetItem"]
    resources = [var.batch_control_table_arn]

    condition {
      test     = "ForAllValues:StringEquals"
      variable = "dynamodb:LeadingKeys"
      values   = ["lote_01", "lote_02"]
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
