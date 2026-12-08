mock_provider "aws" {
  override_during = plan

  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  budget_alert_email          = "terraform-test@example.invalid"
  phase2_glue_jobs            = {}
  emrfs_diagnostic            = { phase = "capture" }
  silver_gold_control_enabled = false
  silver_operations_enabled   = false
  silver_release_versions     = null
  silver_candidate_revision   = null
  gold_operations_enabled     = false
  gold_release                = null
}

run "disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(output.silver_gold_control_tables) == 0 &&
      length(aws_iam_role.silver_operator) == 0 &&
      length(aws_iam_role.silver_gold) == 0 &&
      length(aws_iam_role_policy.silver_gold) == 0 &&
      length(aws_iam_policy.silver_input) == 0 &&
      length(aws_iam_role_policy_attachment.silver_input) == 0 &&
      length(aws_cloudwatch_log_group.silver_gold) == 0 &&
      length(output.phase2_glue_jobs) == 0
    )
    error_message = "Default settings must create no Silver or Gold resources."
  }

  assert {
    condition = (
      aws_dynamodb_table.batch_control.hash_key == "batch_id" &&
      aws_dynamodb_table.etl_batches.hash_key == "batch_id" &&
      aws_dynamodb_table.etl_batches.range_key == "stage" &&
      module.glue.bronze_job_name == "ceiba-retail-lakehouse-dev-bronze"
    )
    error_message = "Existing Landing and Bronze controls and the historical job must remain."
  }
}

run "tables_only" {
  command = plan

  variables {
    silver_gold_control_enabled = true
  }

  assert {
    condition = (
      toset(keys(output.silver_gold_control_tables)) == toset(["silver", "gold"]) &&
      alltrue([
        for stage, table in aws_dynamodb_table.publication_control :
        table.name == "ceiba-retail-lakehouse-dev-${stage}-control" &&
        table.billing_mode == "PAY_PER_REQUEST" &&
        table.hash_key == "pipeline_id" &&
        table.range_key == "record_id" &&
        toset([for key in table.attribute : "${key.name}:${key.type}"]) == toset(["pipeline_id:S", "record_id:S"]) &&
        one(table.server_side_encryption).enabled &&
        length(table.global_secondary_index) == 0 &&
        length(table.local_secondary_index) == 0
      ]) &&
      length(aws_iam_role.silver_gold) == 0 &&
      length(aws_cloudwatch_log_group.silver_gold) == 0 &&
      length(output.phase2_glue_jobs) == 0
    )
    error_message = "Explicit table activation must provision two scoped controls without enabling their jobs."
  }
}

run "operator_bootstrap_keeps_jobs_disabled" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
  }

  assert {
    condition = (
      toset(keys(output.silver_operator_role_arns)) == toset(["publisher", "approver", "invoker"]) &&
      toset(keys(aws_iam_role_policy.silver_operator)) == toset(["publisher", "approver", "invoker"]) &&
      length(aws_iam_role.silver_gold) == 0 &&
      length(aws_cloudwatch_log_group.silver_gold) == 0 &&
      length(output.phase2_glue_jobs) == 0
    )
    error_message = "Create only the operator roles and their policies before activating Silver."
  }

  assert {
    condition = alltrue([
      for name, role in aws_iam_role.silver_operator :
      role.name == "ceiba-retail-lakehouse-dev-silver-${name}" &&
      role.max_session_duration == 3600 &&
      one(jsondecode(role.assume_role_policy).Statement).Principal.AWS == "arn:aws:iam::123456789012:role/managed/AccountFullAccessRole" &&
      one(jsondecode(role.assume_role_policy).Statement).Action == "sts:AssumeRole"
    ])
    error_message = "Only the same-account managed login role may assume the one-hour operator roles."
  }
}

run "release_cannot_activate_without_operators" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_release_versions = {
      script_version_id = "test-script-version"
      zip_version_id    = "test-zip-version"
    }
  }

  expect_failures = [var.silver_release_versions]
}

run "reject_unapproved_release" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    phase2_glue_jobs = {
      silver = {
        enabled                  = true
        script_key               = "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/job.py"
        zip_key                  = "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/library.zip"
        historical_inventory_key = "bronze/manifests/historical/inventory.json"
      }
    }
  }

  expect_failures = [var.phase2_glue_jobs]
}

run "reject_controls_disabled" {
  command = plan

  variables {
    phase2_glue_jobs = {
      gold = {
        enabled                     = true
        script_key                  = "artifacts/gold/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/job.py"
        zip_key                     = "artifacts/gold/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/library.zip"
        hmac_secret_version_id      = "01234567890123456789012345678901"
        warehouse_secret_version_id = "01234567890123456789012345678902"
        timestamp_basis             = "utc"
        wheels_approval = {
          version_id = "approved-wheels-version"
          sha256     = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
        }
        artifact_approval = {
          script_version_id = "test-script-version"
          script_sha256     = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          zip_version_id    = "test-zip-version"
          zip_sha256        = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
        }
      }
    }
  }

  expect_failures = [var.phase2_glue_jobs]
}

run "reject_batch_03_inventory" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    phase2_glue_jobs = {
      silver = {
        enabled                  = true
        script_key               = "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/job.py"
        zip_key                  = "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/library.zip"
        historical_inventory_key = "bronze/incremental/lote=03/_published.json"
        artifact_approval = {
          script_version_id = "test-script-version"
          script_sha256     = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          zip_version_id    = "test-zip-version"
          zip_sha256        = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
        }
      }
    }
  }

  expect_failures = [var.phase2_glue_jobs]
}

run "managed_roles_and_scoped_policies" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    silver_release_versions = {
      script_version_id = "test-script-version"
      zip_version_id    = "test-zip-version"
    }
    phase2_glue_jobs = {
      bronze-incremental = {
        enabled    = true
        script_key = "artifacts/bronze-incremental/approved/job.py"
        zip_key    = "artifacts/bronze-incremental/approved/library.zip"
      }
    }
    gold_operations_enabled = true
    gold_release = {
      artifact_versions = {
        "ceiba_gold_job.py"         = "script-version"
        "ceiba_gold_lib.zip"        = "zip-version"
        "ceiba_gold.gluewheels.zip" = "wheels-version"
        "release.json"              = "release-version"
      }
      hmac_secret_version_id      = "01234567890123456789012345678901"
      warehouse_secret_version_id = "01234567890123456789012345678902"
      timestamp_basis             = "utc"
    }
  }

  override_data {
    target          = data.aws_s3_object.gold_release["ceiba_gold_job.py"]
    override_during = plan
    values = {
      version_id      = "script-version"
      checksum_sha256 = "1fV/O7QMrsKqVV8U5+V2bTaqCpwak9cdHAZjtfQphhw="
      content_length  = 139
    }
  }

  override_data {
    target          = data.aws_s3_object.gold_release["ceiba_gold_lib.zip"]
    override_during = plan
    values = {
      version_id      = "zip-version"
      checksum_sha256 = "LKJsdSU7PnaVzvt4ee5E31EulfTowH/ywZEqXdbOxXM="
      content_length  = 100726
    }
  }

  override_data {
    target          = data.aws_s3_object.gold_release["ceiba_gold.gluewheels.zip"]
    override_during = plan
    values = {
      version_id      = "wheels-version"
      checksum_sha256 = "dSnBUvxKcDH2SCZ0u3GR8Ck8py8ljhZAmRagz8h2hkY="
      content_length  = 4209588
    }
  }

  override_data {
    target          = data.aws_s3_object.gold_release["release.json"]
    override_during = plan
    values = {
      version_id      = "release-version"
      checksum_sha256 = "+i2yHUDicCgNkQBknTDqLNkRg12DD/OgqIZGdzCLA3g="
      content_length  = 1085
    }
  }

  override_resource {
    target          = module.storage.aws_s3_bucket.lakehouse
    override_during = plan
    values          = { arn = "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012" }
  }
  override_resource {
    target          = aws_dynamodb_table.publication_control["silver"]
    override_during = plan
    values          = { arn = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-silver-control" }
  }
  override_resource {
    target          = aws_dynamodb_table.publication_control["gold"]
    override_during = plan
    values          = { arn = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-gold-control" }
  }
  override_resource {
    target          = aws_dynamodb_table.etl_batches
    override_during = plan
    values          = { arn = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-etl-batches" }
  }
  override_resource {
    target          = module.security.aws_secretsmanager_secret.neon_dw
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/neon-dw-a1b2c3" }
  }
  override_resource {
    target          = module.security.aws_secretsmanager_secret.customer_hmac
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/customer-hmac-a1b2c3" }
  }

  override_resource {
    target          = aws_cloudwatch_log_group.silver_gold["silver/error"]
    override_during = plan
    values          = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:/aws-glue/jobs/ceiba-retail-lakehouse-dev-silver/error" }
  }

  override_resource {
    target          = aws_cloudwatch_log_group.silver_gold["silver/output"]
    override_during = plan
    values          = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:/aws-glue/jobs/ceiba-retail-lakehouse-dev-silver/output" }
  }

  override_resource {
    target          = aws_cloudwatch_log_group.silver_gold["gold/error"]
    override_during = plan
    values          = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:/aws-glue/jobs/ceiba-retail-lakehouse-dev-gold/error" }
  }

  override_resource {
    target          = aws_cloudwatch_log_group.silver_gold["gold/output"]
    override_during = plan
    values          = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:/aws-glue/jobs/ceiba-retail-lakehouse-dev-gold/output" }
  }

  assert {
    condition = (
      toset(keys(output.phase2_glue_jobs)) == toset(["bronze-incremental", "silver", "gold"]) &&
      toset(keys(aws_iam_role.silver_gold)) == toset(["silver", "gold"]) &&
      alltrue([
        for stage, role in aws_iam_role.silver_gold :
        role.name == "ceiba-retail-lakehouse-dev-${stage}-role" &&
        aws_iam_role_policy.silver_gold[stage].role == role.name &&
        one(jsondecode(role.assume_role_policy).Statement).Principal.Service == "glue.amazonaws.com"
      ]) &&
      alltrue([
        for key, group in aws_cloudwatch_log_group.silver_gold :
        group.name == "/aws-glue/jobs/ceiba-retail-lakehouse-dev-${key}" &&
        group.retention_in_days == 14
      ]) &&
      length(aws_cloudwatch_log_group.silver_gold) == 4
    )
    error_message = "Silver and Gold need separate Glue roles and log groups while Bronze incremental remains enabled."
  }

  assert {
    condition = alltrue([
      for stage, policy in aws_iam_role_policy.silver_gold : (
        length([for s in jsondecode(policy.policy).Statement : s if strcontains(jsonencode(s.Action), "dynamodb:")]) == 4 &&
        alltrue([
          for s in jsondecode(policy.policy).Statement :
          s.Effect == "Allow" && s.Resource == output.silver_gold_control_tables[stage].arn &&
          toset(s.Condition["ForAllValues:StringEquals"]["dynamodb:LeadingKeys"]) == toset([stage == "gold" ? "ceiba-retail-gold" : "ceiba-retail"]) &&
          s.Condition.Null["dynamodb:LeadingKeys"] == "false" &&
          (s.Sid == "CheckOwnControlTransactionally" ?
            (s.Action == "dynamodb:ConditionCheckItem" && !can(s.Condition["ForAnyValue:StringEquals"])) :
            (s.Sid == "ReadOwnControlTransactionally" ?
              (s.Action == "dynamodb:GetItem" && s.Condition["ForAnyValue:StringEquals"]["dynamodb:EnclosingOperation"] == "TransactGetItems") :
              (s.Action == "dynamodb:PutItem" && s.Condition["ForAnyValue:StringEquals"]["dynamodb:EnclosingOperation"] == "TransactWriteItems")
            )
          )
          if contains(["ReadOwnControlTransactionally", "WriteOwnControlTransactionally", "CheckOwnControlTransactionally"], s.Sid)
        ])
      )
    ])
    error_message = "Own-table access must enforce the pipeline key and exact transaction types, with no extra DynamoDB grants."
  }

  assert {
    condition = (
      one([for s in jsondecode(aws_iam_role_policy.silver_gold["silver"].policy).Statement : s if s.Sid == "ReadBronzeControl"]) == {
        Sid      = "ReadBronzeControl"
        Effect   = "Allow"
        Action   = "dynamodb:GetItem"
        Resource = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-etl-batches"
        Condition = {
          "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["lote_01", "lote_02"] }
          Null                        = { "dynamodb:LeadingKeys" = "false" }
        }
      } &&
      one([for s in jsondecode(aws_iam_role_policy.silver_gold["gold"].policy).Statement : s if s.Sid == "ReadSilverControl"]) == {
        Sid      = "ReadSilverControl"
        Effect   = "Allow"
        Action   = "dynamodb:GetItem"
        Resource = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-silver-control"
        Condition = {
          "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["ceiba-retail"] }
          Null                        = { "dynamodb:LeadingKeys" = "false" }
        }
      }
    )
    error_message = "Upstream control reads must be scoped and write-free, excluding Landing and lote_03."
  }

  assert {
    condition = (
      !strcontains(aws_iam_role_policy.silver_gold["silver"].policy, "secretsmanager:") &&
      [for s in jsondecode(aws_iam_role_policy.silver_gold["gold"].policy).Statement : s if strcontains(jsonencode(s.Action), "secretsmanager:")] == [
        {
          Sid      = "ReadApprovedCustomerHmacVersion"
          Effect   = "Allow"
          Action   = "secretsmanager:GetSecretValue"
          Resource = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/customer-hmac-a1b2c3"
          Condition = {
            StringEquals = { "secretsmanager:VersionId" = "01234567890123456789012345678901" }
          }
        },
        {
          Sid      = "ReadApprovedWarehouseVersion"
          Effect   = "Allow"
          Action   = "secretsmanager:GetSecretValue"
          Resource = "arn:aws:secretsmanager:us-east-2:123456789012:secret:ceiba-retail-lakehouse/dev/neon-dw-a1b2c3"
          Condition = {
            StringEquals = { "secretsmanager:VersionId" = "01234567890123456789012345678902" }
          }
        }
      ]
    )
    error_message = "Only Gold may read the exact HMAC and ETL warehouse secret versions. The API secret remains out of scope."
  }

  assert {
    condition = alltrue([
      for stage, policy in aws_iam_role_policy.silver_gold :
      length(policy.policy) <= 10240 &&
      !strcontains(policy.policy, "/landing/") &&
      !strcontains(policy.policy, "lote=03") &&
      !strcontains(policy.policy, "s3:DeleteObjectVersion") &&
      !strcontains(policy.policy, "s3:ListBucketVersions") &&
      !strcontains(policy.policy, "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/*") &&
      alltrue([
        for s in jsondecode(policy.policy).Statement : alltrue([
          for arn in s.Resource :
          startswith(arn, "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/${stage}/runs/execution_id=") ||
          startswith(arn, "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/artifacts/temp/${stage}/") ||
          (stage == "silver" && startswith(arn, "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/silver/_staging/execution_id="))
        ])
        if strcontains(jsonencode(s.Action), "s3:PutObject") || strcontains(jsonencode(s.Action), "s3:DeleteObject")
      ])
    ])
    error_message = "S3 mutation must stay within each role's run or temporary paths and preserve input data and object versions."
  }

  assert {
    condition = (
      toset(one([for s in jsondecode(aws_iam_role_policy.silver_gold["gold"].policy).Statement : s.Resource if s.Sid == "ReadSilverPublicationVersions"])) == toset([
        "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/silver/runs/execution_id=98d00fd8105c461c92fe94d9b12c1c1b/*.parquet",
      ]) &&
      one([for s in jsondecode(aws_iam_role_policy.silver_gold["gold"].policy).Statement : s if s.Sid == "ReadCommittedSilverManifest"]).Condition.StringEquals["s3:VersionId"] == "MvNdKL.BUsxwEm5OYwAuoVFhbkCIObKT" &&
      local.gold_release_jobs.gold.workers == 4 && local.gold_release_jobs.gold.timeout_minutes == 30 &&
      !strcontains(aws_iam_role_policy.silver_gold["gold"].policy, "/bronze/") &&
      contains(one([for s in jsondecode(aws_iam_role_policy.silver_gold["silver"].policy).Statement : s.Resource if s.Sid == "ReadIncrementalBronzeVersions"]), "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/bronze/incremental/lote=01/runs/1fb202cde84a4da5ad02364b6fb892cf/_published.json") &&
      contains(one([for s in jsondecode(aws_iam_role_policy.silver_gold["silver"].policy).Statement : s.Resource if s.Sid == "ReadIncrementalBronzeVersions"]), "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/bronze/incremental/lote=02/runs/2312624dea264d3ea310f6e8cf762068/fuente=cliente/*.parquet") &&
      !strcontains(aws_iam_role_policy.silver_gold["silver"].policy, "/gold/")
    )
    error_message = "Versioned readers must be scoped to the approved historical and incremental inputs or Silver publication paths."
  }

  assert {
    condition = (
      toset(keys(aws_iam_role_policy_attachment.silver_input)) == toset(["silver"]) &&
      aws_iam_role_policy_attachment.silver_input["silver"].role == aws_iam_role.silver_gold["silver"].name &&
      length(aws_iam_policy.silver_input["silver"].policy) <= 6144 &&
      one(jsondecode(aws_iam_policy.silver_input["silver"].policy).Statement).Action == "s3:GetObjectVersion" &&
      length(one(jsondecode(aws_iam_policy.silver_input["silver"].policy).Statement).Resource) == 38 &&
      alltrue([
        for resource in [
          "bronze/fuente=divipola_geografia/lote=catalogs/*.parquet",
          "bronze/manifests/historical/d64dd604578f68270a2915bb394eb43659e8d2d89b2363e9b4a92306a1bf5ff5.json",
          "manifests/silver-input/????????????????????????????????????????????????????????????????.json",
          "manifests/authorizations/silver-empty-75bfc70abfa1c45e57d7e3476b2f865a3ac5578a.json",
          "manifests/silver-approvals/75bfc70abfa1c45e57d7e3476b2f865a3ac5578a/????????????????????????????????.json",
          ] : contains(
          one(jsondecode(aws_iam_policy.silver_input["silver"].policy).Statement).Resource,
          "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/${resource}",
        )
      ])
    )
    error_message = "Only Silver may read the versioned historical and authorization inputs, within the IAM policy quota."
  }

  assert {
    condition = alltrue([
      for stage, policy in aws_iam_role_policy.silver_gold : alltrue([
        for s in jsondecode(policy.policy).Statement :
        s.Resource == "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012" &&
        s.Condition.StringEquals["s3:delimiter"] == "/" &&
        s.Condition.NumericEquals["s3:max-keys"] == "1" &&
        toset(s.Condition.StringLike["s3:prefix"]) == toset(concat(
          ["${stage}/", "${stage}/runs/", "artifacts/", "artifacts/temp/"],
          stage == "silver" ? ["silver/_staging/", "silver/_staging/execution_id=????????????????????????????????/"] : [],
        ))
        if s.Sid == "ProbeWorkingDirectoryAncestors"
      ])
    ])
    error_message = "EMRFS ancestors require the exact prefixes, delimiter slash and max-keys 1. Root listing is forbidden."
  }
}

run "publication_glue_runtime" {
  command = plan

  module {
    source = "./modules/glue"
  }

  variables {
    name_prefix            = "ceiba-retail-lakehouse-dev"
    bucket_name            = "ceiba-retail-lakehouse-dev-123456789012"
    glue_role_arn          = "arn:aws:iam::123456789012:role/historical"
    bronze_artifact_prefix = "artifacts/bronze/ee8e8c4"

    phase2_jobs = {
      for stage in ["silver", "gold"] : stage => {
        script_key      = "artifacts/${stage}/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/job.py"
        zip_key         = "artifacts/${stage}/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/library.zip"
        role_arn        = "arn:aws:iam::123456789012:role/${stage}"
        arguments       = {}
        worker_type     = "G.1X"
        workers         = 2
        timeout_minutes = 15
        temp_prefix     = "artifacts/temp/${stage}"
      }
    }
    silver_gold_arguments = {
      for stage in ["silver", "gold"] : stage => merge({
        "--bucket"                 = "ceiba-retail-lakehouse-dev-123456789012"
        "--bucket_owner"           = "123456789012"
        "--etl_control_table"      = "ceiba-retail-lakehouse-dev-${stage}-control"
        "--artifact_revision"      = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        "--custom-logGroup-prefix" = "/aws-glue/jobs/ceiba-retail-lakehouse-dev-${stage}"
        }, stage == "silver" ? {
        "--bronze_control_table"                  = "ceiba-retail-lakehouse-dev-etl-batches"
        "--historical_inventory_key"              = "bronze/manifests/historical/inventory.json"
        "--enable-s3-parquet-optimized-committer" = "true"
        "--additional-python-modules"             = "s3://ceiba-retail-lakehouse-dev-123456789012/artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/ceiba_silver_sdk.gluewheels.zip"
        "--python-modules-installer-option"       = "--no-index"
      } : {})
    }
  }

  assert {
    condition = alltrue([
      for stage, job in aws_glue_job.phase2 :
      job.glue_version == "5.0" &&
      one(job.command).python_version == "3" &&
      one(job.command).name == "glueetl" &&
      job.worker_type == "G.1X" && job.number_of_workers == 2 &&
      job.timeout == 15 && job.max_retries == 0 &&
      one(job.execution_property).max_concurrent_runs == 1 &&
      !job.job_run_queuing_enabled &&
      job.role_arn == var.phase2_jobs[stage].role_arn &&
      length(job.default_arguments) == 0 &&
      job.non_overridable_arguments == merge(var.silver_gold_arguments[stage], tomap({
        "--scriptLocation"      = "s3://ceiba-retail-lakehouse-dev-123456789012/${var.phase2_jobs[stage].script_key}"
        "--job-language"        = "python"
        "--job-bookmark-option" = "job-bookmark-disable"
        "--enable-spark-ui"     = "false"
        "--extra-py-files"      = "s3://ceiba-retail-lakehouse-dev-123456789012/${var.phase2_jobs[stage].zip_key}"
        "--TempDir"             = "s3://ceiba-retail-lakehouse-dev-123456789012/artifacts/temp/${stage}/"
      })) &&
      one(job.command).script_location == job.non_overridable_arguments["--scriptLocation"]
    ])
    error_message = "Both jobs must run the reviewed Glue configuration and leave per-run arguments out of the protected map."
  }
}

run "silver_bucket_protection" {
  command = plan

  module {
    source = "./modules/storage"
  }

  variables {
    name_prefix = "ceiba-retail-lakehouse-dev"
    account_id  = "123456789012"
    silver_protection = {
      input_keys         = ["bronze/manifests/historical/approved.json"]
      publisher_role_arn = "arn:aws:iam::123456789012:role/silver-publisher"
      approver_role_arn  = "arn:aws:iam::123456789012:role/silver-approver"
      execution_role_arn = "arn:aws:iam::123456789012:role/silver-executor"
    }
  }

  override_resource {
    target          = aws_s3_bucket.lakehouse
    override_during = plan
    values          = { arn = "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012" }
  }

  assert {
    condition = (
      toset([for s in data.aws_iam_policy_document.lakehouse.statement : s.sid]) == toset([
        "DenyInsecureTransport", "RequireSilverCreateOnly", "RestrictSilverApprovalWriter",
        "RestrictSilverInputWriter", "RestrictSilverWorkWriter", "ProtectSilverReferencesFromDeletion",
      ]) &&
      alltrue([
        for s in data.aws_iam_policy_document.lakehouse.statement :
        s.effect == "Deny" &&
        alltrue([for arn in s.resources : !strcontains(arn, "/landing/") && !strcontains(arn, "/gold/")]) &&
        (s.sid == "RestrictSilverInputWriter" ? (
          one(s.condition).variable == "aws:PrincipalArn" &&
          one(s.condition).test == "ArnNotEquals" &&
          toset(one(s.condition).values) == toset([var.silver_protection.publisher_role_arn]) &&
          toset(s.resources) == toset([
            "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/bronze/manifests/historical/approved.json",
            "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/manifests/silver-input/*.json",
          ])
        ) : true) &&
        (s.sid == "RequireSilverCreateOnly" ? (
          toset(s.actions) == toset(["s3:PutObject"]) &&
          one(s.condition).test == "StringNotEquals" &&
          one(s.condition).variable == "s3:if-none-match" &&
          toset(one(s.condition).values) == toset(["*"]) &&
          !contains(s.resources, "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/silver/_staging/*")
        ) : true)
      ])
    )
    error_message = "Require create-only release documents without blocking Silver's versioned CopyObject staging."
  }
}

run "protect_third_release_before_activation" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    silver_candidate_revision   = "cccccccccccccccccccccccccccccccccccccccc"
    silver_release_versions = {
      revision          = "80c90428241eb146f3c797a2d08875240d6957e4"
      script_version_id = "test-previous-script-version"
      zip_version_id    = "test-previous-library-version"
    }
  }

  assert {
    condition = (
      local.silver_active_revision == "80c90428241eb146f3c797a2d08875240d6957e4" &&
      local.silver_release_jobs.silver.workers == 2 &&
      local.silver_release_jobs.silver.timeout_minutes == 15 &&
      !local.silver_recovery_active &&
      length(local.silver_protected_artifacts) == 10 &&
      length(local.silver_quarantine) == 3 &&
      local.silver_operator_artifacts == [
        for name in local.silver_release_filenames :
        "artifacts/silver/cccccccccccccccccccccccccccccccccccccccc/${name}"
      ]
    )
    error_message = "Protection must include the three revisions while leaving the installed Silver release operational."
  }
}

run "reject_candidate_activation_missing_hashes" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    silver_candidate_revision   = "cccccccccccccccccccccccccccccccccccccccc"
    silver_release_versions = {
      revision          = "cccccccccccccccccccccccccccccccccccccccc"
      script_version_id = "test-script-version"
      zip_version_id    = "test-library-version"
    }
  }

  expect_failures = [var.silver_release_versions]
}

run "activate_third_release_with_scoped_events" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    silver_candidate_revision   = "cccccccccccccccccccccccccccccccccccccccc"
    silver_release_versions = {
      revision          = "cccccccccccccccccccccccccccccccccccccccc"
      script_version_id = "test-script-version"
      zip_version_id    = "test-library-version"
      script_sha256     = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
      zip_sha256        = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
    }
  }

  override_resource {
    target          = module.storage.aws_s3_bucket.lakehouse
    override_during = plan
    values          = { arn = "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012" }
  }

  override_resource {
    target          = aws_dynamodb_table.publication_control["silver"]
    override_during = plan
    values          = { arn = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-silver-control" }
  }

  override_resource {
    target          = aws_dynamodb_table.etl_batches
    override_during = plan
    values          = { arn = "arn:aws:dynamodb:us-east-2:123456789012:table/ceiba-retail-lakehouse-dev-etl-batches" }
  }

  assert {
    condition = (
      local.silver_recovery_active &&
      local.silver_release_jobs.silver.worker_type == "G.1X" &&
      local.silver_release_jobs.silver.workers == 4 &&
      local.silver_release_jobs.silver.timeout_minutes == 30 &&
      local.silver_release_jobs.silver.artifact_approval.script_version_id == "test-script-version" &&
      local.silver_release_jobs.silver.artifact_approval.zip_version_id == "test-library-version" &&
      length(local.silver_protected_artifacts) == 10 &&
      one([
        for statement in jsondecode(aws_iam_role_policy.silver_gold["silver"].policy).Statement :
        statement.Resource if statement.Sid == "WriteSilverSparkEvents"
      ]) == "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/artifacts/spark-events/silver/cccccccccccccccccccccccccccccccccccccccc/*" &&
      toset(keys(local.silver_gold_jobs)) == toset(["silver"])
    )
    error_message = "Only Silver may use the third-attempt worker profile and the revision-scoped event path."
  }
}

run "preprotect_candidate_with_nonbootstrap_active_silver" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    silver_candidate_revision   = "cccccccccccccccccccccccccccccccccccccccc"
    silver_release_versions = {
      revision          = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
      script_version_id = "reviewed-script-version"
      zip_version_id    = "reviewed-library-version"
      script_sha256     = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
      zip_sha256        = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
    }
  }

  assert {
    condition = (
      local.silver_active_revision == var.silver_release_versions.revision &&
      local.silver_release_jobs.silver.artifact_approval.script_version_id == "reviewed-script-version" &&
      local.silver_release_jobs.silver.artifact_approval.zip_sha256 == var.silver_release_versions.zip_sha256 &&
      alltrue([for revision in [var.silver_release_versions.revision, var.silver_candidate_revision] :
        contains(local.silver_operator_objects.approver.create, local.silver_approval[revision]) &&
        contains(local.silver_operator_objects.publisher.create, local.silver_quarantine[revision]) &&
        alltrue([for name in local.silver_release_filenames :
          contains(local.silver_protected_artifacts, "artifacts/silver/${revision}/${name}") &&
          contains(local.silver_operator_objects.invoker.version, "artifacts/silver/${revision}/${name}")
        ])
      ])
    )
    error_message = "Preprotection must preserve the active artifact versions and authorize both reviewed Silver revisions."
  }
}

run "retain_previous_silver_after_activation" {
  command = plan

  variables {
    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    silver_candidate_revision   = "cccccccccccccccccccccccccccccccccccccccc"
    silver_retained_revisions   = ["bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"]
    silver_release_versions = {
      revision          = "cccccccccccccccccccccccccccccccccccccccc"
      script_version_id = "new-script-version"
      zip_version_id    = "new-library-version"
      script_sha256     = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
      zip_sha256        = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
    }
  }

  assert {
    condition = (
      local.silver_active_revision == var.silver_candidate_revision &&
      length(local.silver_known_revisions) == 4 &&
      alltrue([for name in local.silver_release_filenames :
        contains(local.silver_protected_artifacts, "artifacts/silver/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/${name}")
      ]) &&
      local.silver_quarantine[one(var.silver_retained_revisions)] == "manifests/authorizations/silver-empty-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.json"
    )
    error_message = "Switching Silver must retain the previous committed release and quarantine binding."
  }
}
