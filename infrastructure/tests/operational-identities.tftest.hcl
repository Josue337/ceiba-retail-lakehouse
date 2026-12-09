mock_provider "aws" {
  override_during = plan
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
  mock_data "aws_s3_object" {
    defaults = {
      version_id      = "synthetic-version"
      checksum_sha256 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
      content_length  = 1
    }
  }
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::ceiba-synthetic" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:synthetic" }
  }
  mock_resource "aws_lambda_function" {
    defaults = { arn = "arn:aws:lambda:us-east-2:123456789012:function:synthetic" }
  }
  mock_resource "aws_dynamodb_table" {
    defaults = { arn = "arn:aws:dynamodb:us-east-2:123456789012:table/synthetic" }
  }
}

variables {
  budget_alert_email = "terraform-test@example.invalid"
  emrfs_diagnostic   = { phase = "capture" }
}

run "disabled_by_default" {
  command = plan
  assert {
    condition = (
      length(aws_sfn_state_machine.september) == 0 &&
      length(aws_lambda_function.september) == 0 &&
      length(aws_iam_policy.september_jobs) == 0 &&
      !var.gold_monthly_aggregates_enabled
    )
    error_message = "All workflow resources and September grants must be opt-in."
  }
}

run "enabled_operational_identities" {
  command = plan

  override_resource {
    target          = aws_iam_role.operational_entry["operator"]
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-operator-entry"
    }
  }

  override_resource {
    target          = aws_iam_role.operational_entry["approver"]
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-approver-entry"
    }
  }
  variables {
    operational_identity_userids = {
      operator = "AROASYNTHETIC12345678:operator-test"
      approver = "AROASYNTHETIC12345678:approver-test"
    }

    silver_gold_control_enabled = true
    silver_operations_enabled   = true
    gold_operations_enabled     = true
    silver_candidate_revision   = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    silver_release_versions = {
      revision          = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      script_version_id = "synthetic-version"
      zip_version_id    = "synthetic-version"
      script_sha256     = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
      zip_sha256        = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
    }
    gold_bundle = {
      artifact_revision = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      artifacts = { for artifact in ["ceiba_gold_job.py", "ceiba_gold_lib.zip", "ceiba_gold.gluewheels.zip", "release.json"] :
        artifact => { checksum_sha256 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", size_bytes = 1 }
      }
    }
    gold_release = {
      artifact_versions = { for artifact in ["ceiba_gold_job.py", "ceiba_gold_lib.zip", "ceiba_gold.gluewheels.zip", "release.json"] :
        artifact => "synthetic-version"
      }
      hmac_secret_version_id      = "01234567890123456789012345678901"
      warehouse_secret_version_id = "01234567890123456789012345678902"
      timestamp_basis             = "utc"
    }
    phase2_glue_jobs = {
      bronze-incremental = {
        enabled    = true
        script_key = "artifacts/bronze-incremental/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/ceiba_bronze_incremental_job.py"
        zip_key    = "artifacts/bronze-incremental/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/ceiba_bronze_incremental_lib.zip"
      }
    }
    september_workflow = {
      revision           = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      artifact_path      = "../orchestration/__init__.py"
      artifact_sha256    = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
      operator_arn       = "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-operator-entry"
      approver_arn       = "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-approver-entry"
      silver_id          = "11111111111111111111111111111111"
      gold_id            = "22222222222222222222222222222222"
      silver_predecessor = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
      gold_predecessor   = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
      quarantine = {
        key        = "manifests/authorizations/silver-empty-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.json"
        version_id = "synthetic-version"
        sha256     = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
      }
      prior_sources = { for name, key in {
        historical = "bronze/manifests/historical/d64dd604578f68270a2915bb394eb43659e8d2d89b2363e9b4a92306a1bf5ff5.json"
        "01"       = "bronze/incremental/lote=01/runs/1fb202cde84a4da5ad02364b6fb892cf/_published.json"
        "02"       = "bronze/incremental/lote=02/runs/2312624dea264d3ea310f6e8cf762068/_published.json"
        } : name => {
        manifest_key        = key
        manifest_version_id = "synthetic-version"
        manifest_sha256     = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
      } }
    }
  }

  assert {
    condition = (
      aws_sfn_state_machine.september[0].type == "STANDARD" &&
      !aws_sfn_state_machine.september[0].logging_configuration[0].include_execution_data &&
      toset(keys(aws_lambda_function.september)) == toset(["landing", "control"]) &&
      alltrue([for function in aws_lambda_function.september : function.reserved_concurrent_executions == -1]) &&
      length(local.september_bronze_paths) == 7 &&
      length(local.september_landing_objects) == 8 &&
      local.silver_bronze_batch_ids == ["lote_01", "lote_02"] &&
      length(local.bronze_incremental_run_prefixes) == 2 &&
      local.september_gold_env == "CUSTOMER_CEIBA_SEPTEMBER_WORKFLOW=1"
    )
    error_message = "The opt-in plan must preserve the prior Bronze scope and use a Standard workflow."
  }

  assert {
    condition = alltrue([
      for stage in ["bronze", "silver", "gold"] :
      !contains(keys(local.september_definition.States["Start-${stage}"]), "Retry") &&
      local.september_definition.States["Start-${stage}"].Catch[0].Next == "Verify-${stage}"
    ])
    error_message = "An ambiguous StartJobRun must be verified without automatic restart."
  }

  assert {
    condition = (
      !strcontains(aws_iam_role_policy.september_states[0].policy, "s3:") &&
      !strcontains(aws_iam_role_policy.september_states[0].policy, "secretsmanager:") &&
      !strcontains(aws_iam_role_policy.september_control[0].policy, "s3:Put") &&
      !strcontains(aws_iam_role_policy.september_control[0].policy, "dynamodb:Put") &&
      !strcontains(aws_iam_role_policy.september_landing[0].policy, "manifests/silver-approvals") &&
      !strcontains(aws_iam_policy.september_jobs["bronze"].policy, "lote=01") &&
      !strcontains(aws_iam_policy.september_jobs["silver"].policy, "landing/incremental")
    )
    error_message = "The workflow must preserve independent approval and the seven-source September scope."
  }


  assert {
    condition = (
      toset(keys(aws_iam_role.operational_entry)) ==
      toset(["operator", "approver"])
    )
    error_message = "Exactly two operational entry roles are required."
  }

  assert {
    condition = alltrue([
      for name, role in aws_iam_role.operational_entry :
      one(jsondecode(role.assume_role_policy).Statement).Condition.StringEquals["aws:userid"] ==
      var.operational_identity_userids[name]
    ])
    error_message = "Each entry role must restrict its source identity."
  }

  assert {
    condition = alltrue([
      for name, role in aws_iam_role.operational_entry :
      one(jsondecode(role.assume_role_policy).Statement).Principal.AWS ==
      "arn:aws:iam::123456789012:role/managed/AccountFullAccessRole"
    ])
    error_message = "The entry roles must trust only the managed login role."
  }

  assert {
    condition = (
      one(jsondecode(aws_iam_role_policy.operational_entry["operator"].policy).Statement).Action ==
      "sts:AssumeRole" &&
      toset(one(jsondecode(aws_iam_role_policy.operational_entry["operator"].policy).Statement).Resource) ==
      toset([
        "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-september-operator"
      ])
    )
    error_message = "The operator entry must only assume the workflow operator."
  }

  assert {
    condition = (
      one(jsondecode(aws_iam_role_policy.operational_entry["approver"].policy).Statement).Action ==
      "sts:AssumeRole" &&
      toset(one(jsondecode(aws_iam_role_policy.operational_entry["approver"].policy).Statement).Resource) ==
      toset([
        "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-silver-approver",
        "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-gold-approver",
        "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-september-approver"
      ])
    )
    error_message = "The approver entry must only assume approval roles."
  }

  assert {
    condition = (
      one(jsondecode(aws_iam_role.silver_operator["approver"].assume_role_policy).Statement).Principal.AWS ==
      aws_iam_role.operational_entry["approver"].arn &&
      one(jsondecode(aws_iam_role.gold_operator["approver"].assume_role_policy).Statement).Principal.AWS ==
      aws_iam_role.operational_entry["approver"].arn
    )
    error_message = "Silver and Gold approvers must trust the approver entry."
  }

  assert {
    condition = alltrue([
      for name, role in aws_iam_role.september_operator :
      one(jsondecode(role.assume_role_policy).Statement).Principal.AWS ==
      aws_iam_role.operational_entry[name].arn
    ])
    error_message = "Workflow roles must trust their corresponding entry."
  }

  assert {
    condition = (
      !strcontains(aws_iam_role_policy.september_operator["approver"].policy, "states:StartExecution") &&
      !strcontains(aws_iam_role_policy.september_operator["approver"].policy, "states:StopExecution") &&
      !strcontains(aws_iam_role_policy.silver_operator["approver"].policy, "glue:StartJobRun") &&
      !strcontains(aws_iam_role_policy.gold_operator["approver"].policy, "glue:StartJobRun")
    )
    error_message = "Approvers must not start or stop pipeline processing."
  }

  assert {
    condition = (
      contains(one([
        for statement in jsondecode(aws_iam_role_policy.silver_operator["approver"].policy).Statement :
        statement.Resource if statement.Action == "s3:GetObjectVersion"
      ]), "${local.lakehouse_arn}/${local.d22_release.silver.manifest_key}") &&
      contains(one([
        for statement in jsondecode(aws_iam_role_policy.gold_operator["approver"].policy).Statement :
        statement.Resource if statement.Action == "s3:GetObjectVersion"
      ]), "${local.lakehouse_arn}/${local.gold_g1_manifest_key}")
    )
    error_message = "Approvers must be able to read versioned baseline manifests."
  }
}

run "reject_identical_identities" {
  command = plan

  variables {
    operational_identity_userids = {
      operator = "AROASYNTHETIC12345678:same-user"
      approver = "AROASYNTHETIC12345678:same-user"
    }
  }

  expect_failures = [
    var.operational_identity_userids
  ]
}
