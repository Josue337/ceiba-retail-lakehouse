locals {
  emrfs_diagnostic_log_prefix = "server-access/"
  emrfs_diagnostic_buckets = toset(concat(
    var.emrfs_diagnostic.phase != "off" ? ["source"] : [],
    contains(["capture", "pilot", "drain"], var.emrfs_diagnostic.phase) ? ["logs"] : []
  ))
  emrfs_diagnostic_capture_enabled = contains(["capture", "pilot"], var.emrfs_diagnostic.phase)
}

resource "aws_s3_bucket" "emrfs_diagnostic" {
  for_each = local.emrfs_diagnostic_buckets

  bucket        = "ceiba-emrfs-${each.key}-${data.aws_caller_identity.current.account_id}-${substr(sha256(local.name_prefix), 0, 8)}"
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "emrfs_diagnostic" {
  for_each = local.emrfs_diagnostic_buckets
  bucket   = aws_s3_bucket.emrfs_diagnostic[each.key].id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "emrfs_diagnostic" {
  for_each = local.emrfs_diagnostic_buckets
  bucket   = aws_s3_bucket.emrfs_diagnostic[each.key].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "emrfs_diagnostic" {
  for_each = local.emrfs_diagnostic_buckets
  bucket   = aws_s3_bucket.emrfs_diagnostic[each.key].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "emrfs_diagnostic_source" {
  count  = contains(local.emrfs_diagnostic_buckets, "source") ? 1 : 0
  bucket = aws_s3_bucket.emrfs_diagnostic["source"].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "emrfs_diagnostic_logs" {
  count  = contains(local.emrfs_diagnostic_buckets, "logs") ? 1 : 0
  bucket = aws_s3_bucket.emrfs_diagnostic["logs"].id

  rule {
    id     = "expire-server-access-logs"
    status = "Enabled"

    filter {
      prefix = local.emrfs_diagnostic_log_prefix
    }

    expiration {
      days = 3
    }
  }
}

resource "aws_s3_bucket_policy" "emrfs_diagnostic_logs" {
  count  = contains(local.emrfs_diagnostic_buckets, "logs") ? 1 : 0
  bucket = aws_s3_bucket.emrfs_diagnostic["logs"].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DeliverDiagnosticSourceAccessLogs"
      Effect    = "Allow"
      Principal = { Service = "logging.s3.amazonaws.com" }
      Action    = "s3:PutObject"
      Resource  = "${aws_s3_bucket.emrfs_diagnostic["logs"].arn}/${local.emrfs_diagnostic_log_prefix}*"
      Condition = {
        ArnEquals    = { "aws:SourceArn" = aws_s3_bucket.emrfs_diagnostic["source"].arn }
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
      }
    }]
  })

  depends_on = [
    aws_s3_bucket_public_access_block.emrfs_diagnostic,
    aws_s3_bucket_ownership_controls.emrfs_diagnostic,
    aws_s3_bucket_server_side_encryption_configuration.emrfs_diagnostic
  ]
}

resource "aws_s3_bucket_logging" "emrfs_diagnostic" {
  count                 = local.emrfs_diagnostic_capture_enabled ? 1 : 0
  bucket                = aws_s3_bucket.emrfs_diagnostic["source"].id
  expected_bucket_owner = data.aws_caller_identity.current.account_id
  target_bucket         = aws_s3_bucket.emrfs_diagnostic["logs"].id
  target_prefix         = local.emrfs_diagnostic_log_prefix

  depends_on = [aws_s3_bucket_policy.emrfs_diagnostic_logs, aws_s3_bucket_lifecycle_configuration.emrfs_diagnostic_logs]
}
