variable "gold_operations_enabled" {
  description = "Provision the D22 Gold operator roles and protect the release before artifact upload."
  type        = bool
  default     = false

  validation {
    condition     = !var.gold_operations_enabled || (var.silver_gold_control_enabled && var.aws_region == "us-east-2")
    error_message = "D22 Gold operations require the publication control tables in us-east-2."
  }
}

variable "gold_release" {
  description = "Enable Gold using verified S3 and Secrets Manager VersionIds."
  type = object({
    artifact_versions           = map(string)
    hmac_secret_version_id      = string
    warehouse_secret_version_id = string
    timestamp_basis             = string
  })
  default = null

  validation {
    condition = var.gold_release == null ? true : try(
      var.gold_operations_enabled &&
      toset(keys(var.gold_release.artifact_versions)) == toset(keys(local.gold_bundle.artifacts)) &&
      alltrue([for version in values(var.gold_release.artifact_versions) :
        can(regex("^[^[:space:][:cntrl:]]+$", version)) && length(version) <= 1024 && version != "null"
      ]) &&
      alltrue([for version in [var.gold_release.hmac_secret_version_id, var.gold_release.warehouse_secret_version_id] :
        can(regex("^[A-Za-z0-9_-]{32,64}$", version))
      ]) && contains(["utc", "bogota_wall_clock"], var.gold_release.timestamp_basis),
      false
    )
    error_message = "Enable Gold protection and provide the four S3 VersionIds, two secret VersionIds and the approved timestamp basis."
  }
}

variable "gold_bundle" {
  description = "Verified Gold artifact metadata for the selected revision."
  type = object({
    artifact_revision = string
    artifacts = map(object({
      checksum_sha256 = string
      size_bytes      = number
    }))
  })
  default = null

  validation {
    condition = var.gold_bundle == null ? true : (
      can(regex("^[0-9a-f]{40}$", var.gold_bundle.artifact_revision)) &&
      toset(keys(var.gold_bundle.artifacts)) == toset(keys(local.d22_release.artifacts)) &&
      alltrue([for artifact in values(var.gold_bundle.artifacts) :
        can(regex("^[A-Za-z0-9+/]{43}=$", artifact.checksum_sha256)) && artifact.size_bytes > 0
      ])
    )
    error_message = "Provide the revision, S3 checksum and size for all four Gold artifacts."
  }
}

variable "gold_candidate_revision" {
  description = "Protect the next Gold revision for upload while the verified release remains deployed."
  type        = string
  default     = null

  validation {
    condition = var.gold_candidate_revision == null ? true : (
      var.gold_release != null && can(regex("^[0-9a-f]{40}$", var.gold_candidate_revision))
    )
    error_message = "A Gold candidate requires a 40-character revision and an active verified release."
  }
}

locals {
  d22_release          = jsondecode(file("${path.module}/../docs/evidence/d22-release.json"))
  gold_g1_manifest_key = jsondecode(file("${path.module}/../docs/evidence/d22-gold-activation.json")).gold_publication.receipt.manifest_key
  gold_bundle = var.gold_bundle == null ? {
    artifact_revision = local.d22_release.artifact_revision
    artifacts = { for name, data in local.d22_release.artifacts : name => {
      checksum_sha256 = data.checksum_sha256
      size_bytes      = data.size_bytes
    } }
  } : var.gold_bundle
  gold_artifact_dir = "artifacts/gold/${local.gold_bundle.artifact_revision}"
  gold_protected_revisions = distinct(compact([
    local.d22_release.artifact_revision,
    local.gold_bundle.artifact_revision,
    var.gold_candidate_revision,
  ]))
  gold_artifacts = flatten([
    for revision in local.gold_protected_revisions : [
      for name in keys(local.d22_release.artifacts) : "artifacts/gold/${revision}/${name}"
    ]
  ])
  gold_approval_keys = [
    for revision in local.gold_protected_revisions : "manifests/gold-approvals/${revision}/${local.publication_run_id}.json"
  ]
  gold_job_name    = "${local.name_prefix}-gold"
  gold_job_arn     = "arn:aws:glue:${var.aws_region}:${data.aws_caller_identity.current.account_id}:job/${local.gold_job_name}"
  gold_role_prefix = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/${local.gold_job_name}"
  gold_operator_roles = {
    for name in ["publisher", "approver", "invoker"] : name => "${local.gold_role_prefix}-${name}"
  }
  gold_release_jobs = var.gold_release == null ? {} : {
    gold = {
      enabled                     = true
      script_key                  = "${local.gold_artifact_dir}/ceiba_gold_job.py"
      zip_key                     = "${local.gold_artifact_dir}/ceiba_gold_lib.zip"
      hmac_secret_version_id      = var.gold_release.hmac_secret_version_id
      warehouse_secret_version_id = var.gold_release.warehouse_secret_version_id
      timestamp_basis             = var.gold_release.timestamp_basis
      worker_type                 = "G.1X"
      workers                     = 4
      timeout_minutes             = 30
      arguments                   = {}
    }
  }
  gold_operator_writes = {
    publisher = local.gold_artifacts
    approver  = local.gold_approval_keys
    invoker   = []
  }
  gold_operator_reads = {
    publisher = local.gold_artifacts
    approver = concat(
      local.gold_approval_keys,
      [local.d22_release.silver.manifest_key, local.gold_g1_manifest_key],
      local.september_enabled ? [
        "${local.september_silver_run}/_published.json"
      ] : []
    )
    invoker = concat(local.gold_artifacts, local.gold_approval_keys, [
      local.d22_release.silver.manifest_key, "${local.publication_runs.gold}/_published.json",
    ])
  }
}

data "aws_s3_object" "gold_release" {
  for_each = var.gold_release == null ? toset([]) : toset(keys(local.gold_bundle.artifacts))

  bucket        = module.storage.bucket_name
  key           = "${local.gold_artifact_dir}/${each.key}"
  checksum_mode = "ENABLED"

  lifecycle {
    postcondition {
      condition = self.version_id == var.gold_release.artifact_versions[each.key] && try(
        self.checksum_sha256 == local.gold_bundle.artifacts[each.key].checksum_sha256 &&
        self.content_length == local.gold_bundle.artifacts[each.key].size_bytes,
        false
      )
      error_message = "The current Gold artifact must match its verified release version, size and S3 SHA-256 checksum."
    }
  }
}

resource "aws_iam_role" "gold_operator" {
  for_each = var.gold_operations_enabled ? local.gold_operator_roles : {}

  depends_on = [aws_iam_role_policy.operational_entry]

  name                 = "${local.gold_job_name}-${each.key}"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "sts:AssumeRole"
      Principal = {
        AWS = each.key == "approver" ? lookup(local.operational_entry_arns, "approver", local.operational_login_role_arn) : local.operational_login_role_arn
      }
    }]
  })
}

resource "aws_iam_role_policy" "gold_operator" {
  for_each = aws_iam_role.gold_operator

  name = each.value.name
  role = each.value.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [{
        Sid      = "ReadBucketVersioning"
        Effect   = "Allow"
        Action   = "s3:GetBucketVersioning"
        Resource = local.lakehouse_arn
        }, {
        Sid      = "ReadPermittedVersions"
        Effect   = "Allow"
        Action   = "s3:GetObjectVersion"
        Resource = [for path in local.gold_operator_reads[each.key] : "${local.lakehouse_arn}/${path}"]
        }, {
        Sid      = "ReadCurrentArtifacts"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = [for path in each.key == "invoker" ? local.gold_artifacts : local.gold_operator_writes[each.key] : "${local.lakehouse_arn}/${path}"]
      }],
      [for paths in [local.gold_operator_writes[each.key]] : {
        Sid       = "CreatePermittedObjects"
        Effect    = "Allow"
        Action    = "s3:PutObject"
        Resource  = [for path in paths : "${local.lakehouse_arn}/${path}"]
        Condition = { StringEquals = { "s3:if-none-match" = "*" } }
      } if length(paths) > 0],
      [for stage in ["silver", "gold"] : {
        Sid      = "Read${title(stage)}Control"
        Effect   = "Allow"
        Action   = "dynamodb:GetItem"
        Resource = aws_dynamodb_table.publication_control[stage].arn
        Condition = merge(local.own_control_keys[stage], {
          "ForAnyValue:StringEquals" = { "dynamodb:EnclosingOperation" = "TransactGetItems" }
        })
      } if each.key != "publisher"],
      [for name in [each.key] : {
        Sid       = "CheckEmptyGoldNamespace"
        Effect    = "Allow"
        Action    = "dynamodb:Query"
        Resource  = aws_dynamodb_table.publication_control["gold"].arn
        Condition = local.own_control_keys.gold
      } if name == "approver"],
      [for name in [each.key] : {
        Sid      = "InvokeOnlyGold"
        Effect   = "Allow"
        Action   = ["glue:GetJob", "glue:GetJobRuns", "glue:GetJobRun", "glue:StartJobRun"]
        Resource = local.gold_job_arn
      } if name == "invoker"],
    )
  })
}

output "gold_operator_role_arns" {
  description = "Gold publishing, approval and invocation roles."
  value       = { for name, role in aws_iam_role.gold_operator : name => role.arn }
}
