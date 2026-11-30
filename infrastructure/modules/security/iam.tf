data "aws_iam_policy_document" "glue_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["glue.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "glue" {
  name               = "${var.name_prefix}-glue-role"
  assume_role_policy = data.aws_iam_policy_document.glue_assume_role.json

  tags = {
    Name = "${var.name_prefix}-glue-role"
  }
}

data "aws_iam_policy_document" "glue_storage" {
  statement {
    sid    = "ListLakehouseBucket"
    effect = "Allow"

    actions = [
      "s3:ListBucket",
      "s3:GetBucketLocation"
    ]

    resources = [
      var.bucket_arn
    ]
  }

  statement {
    sid    = "ReadLakehouseObjects"
    effect = "Allow"

    actions = [
      "s3:GetObject"
    ]

    resources = [
      "${var.bucket_arn}/landing/*",
      "${var.bucket_arn}/bronze/*",
      "${var.bucket_arn}/silver/*",
      "${var.bucket_arn}/gold/*",
      "${var.bucket_arn}/artifacts/*",
      "${var.bucket_arn}/quarantine/*"
    ]
  }

  statement {
    sid    = "WriteProcessedObjects"
    effect = "Allow"

    actions = [
      "s3:PutObject",
      "s3:AbortMultipartUpload"
    ]

    resources = [
      "${var.bucket_arn}/bronze/*",
      "${var.bucket_arn}/silver/*",
      "${var.bucket_arn}/gold/*",
      "${var.bucket_arn}/quarantine/*",
      "${var.bucket_arn}/artifacts/temp/*"
    ]
  }
}

resource "aws_iam_policy" "glue_storage" {
  name        = "${var.name_prefix}-glue-storage"
  description = "Storage permissions for Ceiba Glue jobs"
  policy      = data.aws_iam_policy_document.glue_storage.json
}

resource "aws_iam_role_policy_attachment" "glue_storage" {
  role       = aws_iam_role.glue.name
  policy_arn = aws_iam_policy.glue_storage.arn
}

data "aws_iam_policy_document" "glue_logs" {
  statement {
    sid    = "WriteGlueLogs"
    effect = "Allow"

    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents"
    ]

    resources = [
      "arn:aws:logs:${var.aws_region}:${var.account_id}:log-group:/aws-glue/*"
    ]
  }
}

resource "aws_iam_role_policy" "glue_logs" {
  name   = "${var.name_prefix}-glue-logs"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue_logs.json
}

data "aws_iam_policy_document" "glue_catalog" {
  statement {
    sid    = "ManageLakehouseCatalog"
    effect = "Allow"

    actions = [
      "glue:GetDatabase",
      "glue:GetDatabases",
      "glue:GetUserDefinedFunction",
      "glue:GetUserDefinedFunctions",
      "glue:GetTable",
      "glue:GetTables",
      "glue:CreateTable",
      "glue:UpdateTable",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:BatchGetPartition",
      "glue:CreatePartition",
      "glue:BatchCreatePartition",
      "glue:UpdatePartition",
      "glue:GetTableVersion",
      "glue:GetTableVersions"
    ]

    resources = concat(
      [
        "arn:aws:glue:${var.aws_region}:${var.account_id}:catalog"
      ],
      values(var.catalog_database_arns),
      [
        for database_name in values(var.catalog_database_names) :
        "arn:aws:glue:${var.aws_region}:${var.account_id}:table/${database_name}/*"
      ]
    )
  }
}

resource "aws_iam_role_policy" "glue_catalog" {
  name   = "${var.name_prefix}-glue-catalog"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue_catalog.json
}

data "aws_iam_policy_document" "glue_batch_control" {
  statement {
    sid    = "ManageBatchProcessingState"
    effect = "Allow"

    actions = [
      "dynamodb:DescribeTable",
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:Query"
    ]

    resources = [
      var.batch_control_table_arn
    ]
  }
}

resource "aws_iam_role_policy" "glue_batch_control" {
  name   = "${var.name_prefix}-glue-batches"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue_batch_control.json
}

data "aws_iam_policy_document" "glue_secrets" {
  statement {
    sid    = "ReadNeonConnectionSecrets"
    effect = "Allow"

    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret"
    ]

    resources = [
      aws_secretsmanager_secret.neon_oltp.arn,
      aws_secretsmanager_secret.neon_dw.arn
    ]
  }
}

resource "aws_iam_role_policy" "glue_secrets" {
  name   = "${var.name_prefix}-glue-secrets"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue_secrets.json
}
