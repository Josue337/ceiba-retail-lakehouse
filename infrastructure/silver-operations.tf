locals {
  silver_bootstrap_release  = jsondecode(file("${path.module}/../docs/evidence/silver-bootstrap-release.json"))
  silver_bootstrap_revision = local.silver_bootstrap_release.artifact_revision
  silver_release_revision   = coalesce(var.silver_candidate_revision, local.silver_bootstrap_revision)
  silver_legacy_revision    = local.silver_bootstrap_release.base_revision
  silver_legacy_sdk         = "ceiba_silver_sdk.gluewheels.zip"
  silver_active_revision    = coalesce(try(var.silver_release_versions.revision, null), local.silver_legacy_revision)
  silver_active_legacy      = local.silver_active_revision == local.silver_legacy_revision
  silver_recovery_active    = !contains([local.silver_legacy_revision, local.silver_bootstrap_revision], local.silver_active_revision)
  silver_event_prefix       = "artifacts/spark-events/silver/${local.silver_active_revision}"
  silver_active_root        = "artifacts/silver/${local.silver_active_revision}"
  silver_inventory_key      = "bronze/manifests/historical/d64dd604578f68270a2915bb394eb43659e8d2d89b2363e9b4a92306a1bf5ff5.json"
  silver_release_filenames  = ["ceiba_silver_job.py", "ceiba_silver_lib.zip", "release.json"]
  silver_operator_revisions = distinct(concat([local.silver_release_revision], local.silver_recovery_active ? [local.silver_active_revision] : []))
  silver_operator_artifacts = [
    for entry in setproduct(local.silver_operator_revisions, local.silver_release_filenames) :
    "artifacts/silver/${entry[0]}/${entry[1]}"
  ]
  silver_known_revisions = distinct(concat(compact([
    local.silver_legacy_revision, local.silver_bootstrap_revision, local.silver_active_revision, local.silver_release_revision,
  ]), sort(tolist(var.silver_retained_revisions))))
  silver_protected_artifacts = concat(
    flatten([for revision in local.silver_known_revisions : [
      for name in local.silver_release_filenames : "artifacts/silver/${revision}/${name}"
    ]]),
    ["artifacts/silver/${local.silver_legacy_revision}/${local.silver_legacy_sdk}"],
  )
  silver_input_manifest = "manifests/silver-input/????????????????????????????????????????????????????????????????.json"
  silver_quarantine = {
    for revision in local.silver_known_revisions :
    revision => "manifests/authorizations/silver-empty-${revision}.json"
  }
  silver_approval = {
    for revision in local.silver_known_revisions :
    revision => "manifests/silver-approvals/${revision}/${local.publication_run_id}.json"
  }
  silver_sources = {
    for revision, quarantine in local.silver_quarantine :
    revision => [local.silver_inventory_key, quarantine, local.silver_input_manifest]
  }
  silver_operator_sources   = distinct(flatten([for revision in local.silver_operator_revisions : local.silver_sources[revision]]))
  silver_operator_inputs    = concat(local.silver_operator_artifacts, local.silver_operator_sources)
  silver_operator_approvals = [for revision in local.silver_operator_revisions : local.silver_approval[revision]]

  silver_iam_role_prefix = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/${local.name_prefix}-silver"
  silver_operator_role_arns = {
    for name in ["publisher", "approver", "invoker"] : name => "${local.silver_iam_role_prefix}-${name}"
  }
  silver_operator_job_arn = "arn:aws:glue:${var.aws_region}:${data.aws_caller_identity.current.account_id}:job/${local.name_prefix}-silver"

  silver_release_jobs = var.silver_release_versions == null ? {} : {
    silver = {
      enabled                     = true
      script_key                  = "${local.silver_active_root}/ceiba_silver_job.py"
      zip_key                     = "${local.silver_active_root}/ceiba_silver_lib.zip"
      historical_inventory_key    = local.silver_inventory_key
      hmac_secret_version_id      = null
      warehouse_secret_version_id = null
      timestamp_basis             = null
      wheels_approval             = null
      artifact_approval = {
        script_version_id = var.silver_release_versions.script_version_id
        zip_version_id    = var.silver_release_versions.zip_version_id
        script_sha256     = local.silver_active_legacy ? "9eee51373b913c3702ce1cd3f231e4a756562f7c6ac524c74c84c79257499101" : coalesce(var.silver_release_versions.script_sha256, local.silver_bootstrap_release.files["ceiba_silver_job.py"].sha256)
        zip_sha256        = local.silver_active_legacy ? local.silver_bootstrap_release.base_library_sha256 : coalesce(var.silver_release_versions.zip_sha256, local.silver_bootstrap_release.files["ceiba_silver_lib.zip"].sha256)
      }
      arguments       = {}
      worker_type     = "G.1X"
      workers         = local.silver_recovery_active ? 4 : 2
      timeout_minutes = local.silver_recovery_active ? 30 : 15
    }
  }

  silver_operator_objects = {
    publisher = {
      create  = local.silver_operator_inputs
      current = local.silver_operator_inputs
      version = local.silver_operator_inputs
    }
    approver = {
      create  = local.silver_operator_approvals
      current = local.silver_operator_approvals
      version = distinct(concat(
        local.silver_operator_approvals,
        local.silver_operator_sources, [local.d22_release.silver.manifest_key],
        local.september_enabled ? concat(
          [for ref in values(var.september_workflow.prior_sources) : ref.manifest_key],
          ["${local.september_bronze_run}/_published.json"]
        ) : []
      ))
    }
    invoker = {
      create  = []
      current = local.silver_operator_artifacts
      version = concat(local.silver_operator_inputs, local.silver_operator_approvals, ["${local.publication_runs.silver}/_published.json"])
    }
  }
}

resource "aws_iam_role" "silver_operator" {
  for_each = var.silver_operations_enabled ? local.silver_operator_role_arns : {}

  depends_on = [aws_iam_role_policy.operational_entry]

  name                 = "${local.name_prefix}-silver-${each.key}"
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

resource "aws_iam_role_policy" "silver_operator" {
  for_each = aws_iam_role.silver_operator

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
      }],
      [for action, paths in {
        GetObject        = local.silver_operator_objects[each.key].current
        GetObjectVersion = local.silver_operator_objects[each.key].version
        } : {
        Sid      = action
        Effect   = "Allow"
        Action   = "s3:${action}"
        Resource = [for path in paths : "${local.lakehouse_arn}/${path}"]
      }],
      [for paths in [local.silver_operator_objects[each.key].create] : {
        Sid       = "CreateAuthorizedDocuments"
        Effect    = "Allow"
        Action    = "s3:PutObject"
        Resource  = [for path in paths : "${local.lakehouse_arn}/${path}"]
        Condition = { StringEquals = { "s3:if-none-match" = "*" } }
      } if length(paths) > 0],
      [local.silver_read_bronze_control],
      [for role in [each.key] : {
        Sid      = "ReadSilverControlTransactionally"
        Effect   = "Allow"
        Action   = "dynamodb:GetItem"
        Resource = aws_dynamodb_table.publication_control["silver"].arn
        Condition = merge(local.own_control_keys.silver, {
          "ForAnyValue:StringEquals" = { "dynamodb:EnclosingOperation" = "TransactGetItems" }
        })
      } if role != "publisher"],
      [for role in [each.key] : {
        Sid      = "RunAndInspectSilver"
        Effect   = "Allow"
        Action   = ["glue:GetJob", "glue:GetJobRuns", "glue:GetJobRun", "glue:StartJobRun"]
        Resource = local.silver_operator_job_arn
      } if role == "invoker"],
    )
  })
}

output "silver_operator_role_arns" {
  description = "Use these roles with temporary STS profiles sourced from the ceiba AWS Login profile."
  value       = { for name, role in aws_iam_role.silver_operator : name => role.arn }
}
