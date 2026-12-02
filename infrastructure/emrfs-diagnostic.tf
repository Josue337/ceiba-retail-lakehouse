variable "emrfs_diagnostic" {
  description = "Select a phase of the isolated Glue 5.0 EMRFS diagnostic."
  type = object({
    phase            = optional(string, "off")
    artifact_release = optional(string, "")
  })
  default  = {}
  nullable = false

  validation {
    condition     = contains(["off", "capture", "pilot", "drain", "retain-source"], var.emrfs_diagnostic.phase)
    error_message = "EMRFS diagnostic phases are off, capture, pilot, drain and retain-source."
  }

  validation {
    condition     = var.emrfs_diagnostic.phase == "off" || var.aws_region == "us-east-2"
    error_message = "The EMRFS diagnostic must use us-east-2."
  }

  validation {
    condition     = var.emrfs_diagnostic.phase != "pilot" || can(regex("^[a-f0-9]{64}$", var.emrfs_diagnostic.artifact_release))
    error_message = "The EMRFS pilot requires a 64-character lowercase hexadecimal artifact release ID."
  }
}

locals {
  emrfs_diagnostic_root        = "artifacts/diagnostics/emrfs"
  emrfs_diagnostic_name        = "${local.name_prefix}-emrfs-diagnostic"
  emrfs_diagnostic_logs        = "/aws-glue/jobs/${local.emrfs_diagnostic_name}"
  emrfs_diagnostic_temp        = "${local.emrfs_diagnostic_root}/artifacts/temp/bronze-incremental"
  emrfs_diagnostic_job_enabled = var.emrfs_diagnostic.phase == "pilot"
  emrfs_diagnostic_script      = "${local.emrfs_diagnostic_root}/releases/${var.emrfs_diagnostic.artifact_release}/emrfs_diagnostic.py"
  emrfs_diagnostic_tables = [
    for pair in setproduct(["01", "02"], ["cliente", "factura", "detalle_factura", "pago_factura"]) :
    "${local.emrfs_diagnostic_root}/bronze/incremental/lote=${pair[0]}/runs/????????????????????????????????/fuente=${pair[1]}"
  ]
  emrfs_diagnostic_data = [
    for prefix in concat(local.emrfs_diagnostic_tables, [local.emrfs_diagnostic_temp]) : "${prefix}/*"
  ]
  emrfs_diagnostic_lote_01 = "${local.emrfs_diagnostic_root}/bronze/incremental/lote=01"
  emrfs_diagnostic_static_ancestors = [
    "artifacts/",
    "artifacts/diagnostics/",
    "${local.emrfs_diagnostic_root}/",
    "${local.emrfs_diagnostic_root}/bronze/",
    "${local.emrfs_diagnostic_root}/bronze/incremental/",
    "${local.emrfs_diagnostic_lote_01}/",
    "${local.emrfs_diagnostic_lote_01}/runs/",
  ]
  emrfs_diagnostic_s3_statements = [
    {
      Sid      = "ReadDiagnosticArtifacts"
      Effect   = "Allow"
      Action   = ["s3:GetObject"]
      Resource = ["${aws_s3_bucket.emrfs_diagnostic["source"].arn}/${local.emrfs_diagnostic_script}"]
    },
    {
      Sid      = "ReadBucketLocation"
      Effect   = "Allow"
      Action   = ["s3:GetBucketLocation"]
      Resource = [aws_s3_bucket.emrfs_diagnostic["source"].arn]
    },
    {
      Sid      = "ListDiagnosticOutputAndTemporaryPrefixes"
      Effect   = "Allow"
      Action   = ["s3:ListBucket"]
      Resource = [aws_s3_bucket.emrfs_diagnostic["source"].arn]
      Condition = {
        StringLike = {
          "s3:prefix" = concat(local.emrfs_diagnostic_tables, local.emrfs_diagnostic_data)
        }
      }
    },
    {
      Sid      = "ProbeDiagnosticOutputAncestors"
      Effect   = "Allow"
      Action   = ["s3:ListBucket"]
      Resource = [aws_s3_bucket.emrfs_diagnostic["source"].arn]
      Condition = {
        StringEquals = {
          "s3:delimiter" = "/"
          "s3:prefix"    = local.emrfs_diagnostic_static_ancestors
        }
        NumericEquals = {
          "s3:max-keys" = "1"
        }
      }
    },
    {
      Sid      = "ProbeDiagnosticOutputRunAncestor"
      Effect   = "Allow"
      Action   = ["s3:ListBucket"]
      Resource = [aws_s3_bucket.emrfs_diagnostic["source"].arn]
      Condition = {
        StringEquals = {
          "s3:delimiter" = "/"
        }
        NumericEquals = {
          "s3:max-keys" = "1"
        }
        StringLike = {
          "s3:prefix" = "${local.emrfs_diagnostic_lote_01}/runs/????????????????????????????????/"
        }
      }
    },
    {
      Sid      = "ReadDiagnosticData"
      Effect   = "Allow"
      Action   = ["s3:GetObject"]
      Resource = [for key in concat(local.emrfs_diagnostic_tables, local.emrfs_diagnostic_data) : "${aws_s3_bucket.emrfs_diagnostic["source"].arn}/${key}"]
    },
    {
      Sid      = "WriteDiagnosticData"
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:AbortMultipartUpload"]
      Resource = [for key in local.emrfs_diagnostic_data : "${aws_s3_bucket.emrfs_diagnostic["source"].arn}/${key}"]
    },
  ]
}

resource "aws_cloudwatch_log_group" "emrfs_diagnostic" {
  for_each = local.emrfs_diagnostic_job_enabled ? toset(["error", "output"]) : toset([])

  name              = "${local.emrfs_diagnostic_logs}/${each.key}"
  retention_in_days = 3
}

resource "aws_iam_role" "emrfs_diagnostic" {
  count = local.emrfs_diagnostic_job_enabled ? 1 : 0

  name = "${local.emrfs_diagnostic_name}-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "glue.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "emrfs_diagnostic" {
  count = local.emrfs_diagnostic_job_enabled ? 1 : 0

  name = local.emrfs_diagnostic_name
  role = aws_iam_role.emrfs_diagnostic[count.index].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(local.emrfs_diagnostic_s3_statements, [
      {
        Sid      = "CreateDiagnosticLogGroups"
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup"]
        Resource = [for group in aws_cloudwatch_log_group.emrfs_diagnostic : "${trimsuffix(group.arn, ":*")}:*"]
      },
      {
        Sid      = "WriteDiagnosticLogStreams"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [for group in aws_cloudwatch_log_group.emrfs_diagnostic : "${trimsuffix(group.arn, ":*")}:log-stream:*"]
      },
    ])
  })
}

resource "aws_glue_job" "emrfs_diagnostic" {
  count = local.emrfs_diagnostic_job_enabled ? 1 : 0

  name                    = local.emrfs_diagnostic_name
  role_arn                = aws_iam_role.emrfs_diagnostic[count.index].arn
  glue_version            = "5.0"
  execution_class         = "STANDARD"
  worker_type             = "G.1X"
  number_of_workers       = 2
  timeout                 = 5
  max_retries             = 0
  job_run_queuing_enabled = false

  execution_property {
    max_concurrent_runs = 1
  }

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${aws_s3_bucket.emrfs_diagnostic["source"].id}/${local.emrfs_diagnostic_script}"
  }

  non_overridable_arguments = {
    "--scriptLocation"         = "s3://${aws_s3_bucket.emrfs_diagnostic["source"].id}/${local.emrfs_diagnostic_script}"
    "--job-language"           = "python"
    "--diagnostic-bucket"      = aws_s3_bucket.emrfs_diagnostic["source"].id
    "--custom-logGroup-prefix" = local.emrfs_diagnostic_logs
    "--TempDir"                = "s3://${aws_s3_bucket.emrfs_diagnostic["source"].id}/${local.emrfs_diagnostic_temp}/"
    "--enable-spark-ui"        = "false"
    "--job-bookmark-option"    = "job-bookmark-disable"
  }

  depends_on = [aws_iam_role_policy.emrfs_diagnostic, aws_s3_bucket_logging.emrfs_diagnostic]
}
