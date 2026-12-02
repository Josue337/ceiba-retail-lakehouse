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
  budget_alert_email = "terraform-test@example.invalid"
  phase2_glue_jobs   = {}
  emrfs_diagnostic   = { phase = "capture" }
}

run "disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(output.silver_gold_control_tables) == 0 &&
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
    phase2_glue_jobs = {
      bronze-incremental = {
        enabled    = true
        script_key = "artifacts/bronze-incremental/approved/job.py"
        zip_key    = "artifacts/bronze-incremental/approved/library.zip"
      }
      silver = {
        enabled                  = true
        script_key               = "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/job.py"
        zip_key                  = "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/library.zip"
        historical_inventory_key = "bronze/manifests/historical/inventory.json"
        artifact_approval = {
          script_version_id = "test-script-version"
          script_sha256     = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          zip_version_id    = "test-zip-version"
          zip_sha256        = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
        }
      }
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
        length([for s in jsondecode(policy.policy).Statement : s if strcontains(jsonencode(s.Action), "dynamodb:")]) == 3 &&
        alltrue([
          for s in jsondecode(policy.policy).Statement :
          s.Effect == "Allow" && s.Resource == output.silver_gold_control_tables[stage].arn &&
          toset(s.Condition["ForAllValues:StringEquals"]["dynamodb:LeadingKeys"]) == toset([stage == "gold" ? "ceiba-retail-gold" : "ceiba-retail"]) &&
          s.Condition.Null["dynamodb:LeadingKeys"] == "false" &&
          (s.Sid == "ReadOwnControlTransactionally" ?
            (s.Action == "dynamodb:GetItem" && s.Condition["ForAnyValue:StringEquals"]["dynamodb:EnclosingOperation"] == "TransactGetItems") :
            (toset(s.Action) == toset(["dynamodb:PutItem", "dynamodb:ConditionCheckItem"]) && s.Condition["ForAnyValue:StringEquals"]["dynamodb:EnclosingOperation"] == "TransactWriteItems")
          )
          if contains(["ReadOwnControlTransactionally", "WriteOwnControlTransactionally"], s.Sid)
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
        "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/silver/runs/execution_id=????????????????????????????????/_published.json",
        "arn:aws:s3:::ceiba-retail-lakehouse-dev-123456789012/silver/runs/execution_id=????????????????????????????????/*.parquet",
      ]) &&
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
          "bronze/manifests/historical/inventory.json",
          "manifests/silver-input/*.json",
          "manifests/authorizations/*.json",
          "manifests/silver-approvals/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/*.json",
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
      for stage in ["silver", "gold"] : stage => {
        "--bucket"                 = "ceiba-retail-lakehouse-dev-123456789012"
        "--bucket_owner"           = "123456789012"
        "--etl_control_table"      = "ceiba-retail-lakehouse-dev-${stage}-control"
        "--artifact_revision"      = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        "--custom-logGroup-prefix" = "/aws-glue/jobs/ceiba-retail-lakehouse-dev-${stage}"
      }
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
