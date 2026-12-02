resource "aws_s3_bucket" "lakehouse" {
  bucket = "${var.name_prefix}-${var.account_id}"

  force_destroy = false

  tags = {
    Name = "${var.name_prefix}-storage"
  }
}

resource "aws_s3_bucket_public_access_block" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

locals {
  silver_input_paths = var.silver_protection == null ? [] : var.silver_protection.input_keys
  silver_insert_only = concat(local.silver_input_paths, [
    "manifests/silver-input/*.json",
    "manifests/silver-approvals/*",
    "silver/runs/*/_published.json",
  ])
}

data "aws_iam_policy_document" "lakehouse" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.lakehouse.arn,
      "${aws_s3_bucket.lakehouse.arn}/*"
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  dynamic "statement" {
    for_each = var.silver_protection == null ? {} : {
      RequireSilverCreateOnly = {
        actions  = ["s3:PutObject"]
        paths    = local.silver_insert_only
        operator = "StringNotEquals"
        key      = "s3:if-none-match"
        value    = "*"
      }
      RestrictSilverInputWriter = {
        actions  = ["s3:PutObject"]
        paths    = distinct(concat(local.silver_input_paths, ["manifests/silver-input/*.json"]))
        operator = "ArnNotEquals"
        key      = "aws:PrincipalArn"
        value    = var.silver_protection.publisher_role_arn
      }
      RestrictSilverApprovalWriter = {
        actions  = ["s3:PutObject"]
        paths    = ["manifests/silver-approvals/*"]
        operator = "ArnNotEquals"
        key      = "aws:PrincipalArn"
        value    = var.silver_protection.approver_role_arn
      }
      RestrictSilverWorkWriter = {
        actions  = ["s3:PutObject", "s3:AbortMultipartUpload"]
        paths    = ["silver/_staging/*", "silver/runs/*"]
        operator = "ArnNotEquals"
        key      = "aws:PrincipalArn"
        value    = var.silver_protection.execution_role_arn
      }
    }
    content {
      sid       = statement.key
      effect    = "Deny"
      actions   = statement.value.actions
      resources = [for key in statement.value.paths : "${aws_s3_bucket.lakehouse.arn}/${key}"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      condition {
        test     = statement.value.operator
        variable = statement.value.key
        values   = [statement.value.value]
      }
    }
  }

  dynamic "statement" {
    for_each = var.silver_protection == null ? [] : [true]
    content {
      sid       = "ProtectSilverReferencesFromDeletion"
      effect    = "Deny"
      actions   = ["s3:DeleteObject", "s3:DeleteObjectVersion"]
      resources = [for key in concat(local.silver_insert_only, ["silver/_staging/*", "silver/runs/*"]) : "${aws_s3_bucket.lakehouse.arn}/${key}"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id
  policy = data.aws_iam_policy_document.lakehouse.json

  depends_on = [
    aws_s3_bucket_public_access_block.lakehouse
  ]

  lifecycle {
    precondition {
      condition = var.silver_protection == null ? true : length(toset([
        var.silver_protection.publisher_role_arn,
        var.silver_protection.approver_role_arn,
        var.silver_protection.execution_role_arn,
      ])) == 3
      error_message = "The Silver publisher, approver and execution roles must be distinct."
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  depends_on = [
    aws_s3_bucket_versioning.lakehouse
  ]

  rule {
    id     = "cleanup-old-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  rule {
    id     = "cleanup-athena-results"
    status = "Enabled"

    filter {
      prefix = "athena-results/"
    }

    expiration {
      days = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }
}
