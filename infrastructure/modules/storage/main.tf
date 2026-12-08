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
  silver_input_keys           = var.silver_protection == null ? [] : var.silver_protection.input_keys
  gold_artifact_keys          = var.gold_protection == null ? [] : var.gold_protection.artifact_keys
  configured_release_prefixes = toset([for key in concat(local.silver_input_keys, local.gold_artifact_keys) : "${dirname(key)}/"])
  # Only the bucket's existing release-artifact denies expand; the operator grants stay on exact keys.
  silver_input_paths = distinct([for key in local.silver_input_keys :
    contains(var.release_only_prefixes, "${dirname(key)}/") ? "${dirname(key)}/*" : key
  ])
  gold_artifact_paths = distinct([for key in local.gold_artifact_keys :
    contains(var.release_only_prefixes, "${dirname(key)}/") ? "${dirname(key)}/*" : key
  ])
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

  dynamic "statement" {
    for_each = length(var.athena_sealed_paths) == 0 ? [] : [true]
    content {
      sid       = "SealAthenaPublicationPaths"
      effect    = "Deny"
      actions   = ["s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion"]
      resources = [for path in var.athena_sealed_paths : "${aws_s3_bucket.lakehouse.arn}/${path}*"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
    }
  }

  dynamic "statement" {
    for_each = var.gold_protection == null ? {} : {
      RequireGoldCreateOnly = {
        actions = ["s3:PutObject"]
        paths = concat(local.gold_artifact_paths, var.gold_protection.approval_keys, [
          "gold/runs/*/_published.json",
          "gold/runs/*/_physical_v1.json",
          "gold/runs/*/data/*",
        ])
        operator = "StringNotEquals"
        key      = "s3:if-none-match"
        value    = "*"
      }
      RestrictGoldArtifactWriter = {
        actions  = ["s3:PutObject"]
        paths    = local.gold_artifact_paths
        operator = "ArnNotEquals"
        key      = "aws:PrincipalArn"
        value    = var.gold_protection.publisher_role_arn
      }
      RestrictGoldApprovalWriter = {
        actions  = ["s3:PutObject"]
        paths    = var.gold_protection.approval_keys
        operator = "ArnNotEquals"
        key      = "aws:PrincipalArn"
        value    = var.gold_protection.approver_role_arn
      }
      RestrictGoldWorkWriter = {
        actions  = ["s3:PutObject", "s3:AbortMultipartUpload"]
        paths    = ["gold/runs/*", "artifacts/temp/gold/*"]
        operator = "ArnNotEquals"
        key      = "aws:PrincipalArn"
        value    = var.gold_protection.execution_role_arn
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
    for_each = var.gold_protection == null ? [] : [var.gold_protection]
    content {
      sid       = "ProtectGoldReferencesFromDeletion"
      effect    = "Deny"
      actions   = ["s3:DeleteObject", "s3:DeleteObjectVersion"]
      resources = [for key in concat(local.gold_artifact_paths, statement.value.approval_keys, ["gold/runs/*", "artifacts/temp/gold/execution_id=*"]) : "${aws_s3_bucket.lakehouse.arn}/${key}"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
    }
  }

  dynamic "statement" {
    for_each = var.september_protection == null ? [] : [var.september_protection]
    content {
      sid       = "IndependentlyAuthorizeSeptemberWorkflow"
      effect    = "Deny"
      actions   = ["s3:PutObject"]
      resources = [for key in statement.value.gates : "${aws_s3_bucket.lakehouse.arn}/${key}"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      condition {
        test     = "ArnNotEquals"
        variable = "aws:PrincipalArn"
        values   = [statement.value.gate_writer]
      }
    }
  }

  dynamic "statement" {
    for_each = var.september_protection == null ? {} : {
      RequireSeptemberCreateOnly = {
        actions = ["s3:PutObject"]
        guard   = true
      }
      PreserveSeptemberVersions = {
        actions = ["s3:DeleteObject", "s3:DeleteObjectVersion"]
        guard   = false
      }
    }
    content {
      sid       = statement.key
      effect    = "Deny"
      actions   = statement.value.actions
      resources = [for key in concat(var.september_protection.gates, var.september_protection.reception, var.september_protection.intake_keys) : "${aws_s3_bucket.lakehouse.arn}/${key}"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      dynamic "condition" {
        for_each = statement.value.guard ? [1] : []
        content {
          test     = "StringNotEquals"
          variable = "s3:if-none-match"
          values   = ["*"]
        }
      }
    }
  }

}

resource "aws_s3_bucket_policy" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id
  policy = var.september_protection == null ? data.aws_iam_policy_document.lakehouse.json : local.compact_publication_policy

  depends_on = [
    aws_s3_bucket_public_access_block.lakehouse
  ]

  lifecycle {
    precondition {
      condition     = length(setsubtract(var.release_only_prefixes, local.configured_release_prefixes)) == 0
      error_message = "A verified release-only prefix must contain configured Silver or Gold artifact keys."
    }
    precondition {
      condition     = var.september_protection == null || local.compact_publication_policy_bytes <= 20 * 1024
      error_message = "The September bucket policy is ${local.compact_publication_policy_bytes} bytes. S3 allows at most 20 KiB."
    }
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
