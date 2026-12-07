mock_provider "aws" {
  override_during = plan

  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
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

variables {
  budget_alert_email          = "terraform-test@example.invalid"
  phase2_glue_jobs            = {}
  emrfs_diagnostic            = { phase = "capture" }
  silver_gold_control_enabled = true
  silver_operations_enabled   = false
  silver_release_versions     = null
  silver_candidate_revision   = null
  gold_operations_enabled     = true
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

run "protect_candidate_with_active_d22" {
  command = plan

  variables {
    gold_candidate_revision = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }

  assert {
    condition = (
      length(local.gold_artifacts) == 8 &&
      length(local.gold_approval_keys) == 2 &&
      local.gold_release_jobs.gold.script_key == "artifacts/gold/${local.d22_release.artifact_revision}/ceiba_gold_job.py" &&
      aws_iam_role.silver_gold["gold"].name == "ceiba-retail-lakehouse-dev-gold-role" &&
      aws_iam_role_policy.silver_gold["gold"].name == "ceiba-retail-lakehouse-dev-gold" &&
      contains(keys(aws_cloudwatch_log_group.silver_gold), "gold/error") &&
      contains(keys(aws_cloudwatch_log_group.silver_gold), "gold/output") &&
      contains(local.gold_operator_writes.publisher, "artifacts/gold/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/release.json")
    )
    error_message = "Candidate protection must keep D22 deployed and authorize the candidate upload."
  }
}

run "activate_candidate_and_preserve_d22" {
  command = plan

  variables {
    gold_bundle = {
      artifact_revision = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      artifacts = {
        "ceiba_gold.gluewheels.zip" = { checksum_sha256 = "dSnBUvxKcDH2SCZ0u3GR8Ck8py8ljhZAmRagz8h2hkY=", size_bytes = 4209588 }
        "ceiba_gold_job.py"         = { checksum_sha256 = "1fV/O7QMrsKqVV8U5+V2bTaqCpwak9cdHAZjtfQphhw=", size_bytes = 139 }
        "ceiba_gold_lib.zip"        = { checksum_sha256 = "LKJsdSU7PnaVzvt4ee5E31EulfTowH/ywZEqXdbOxXM=", size_bytes = 100726 }
        "release.json"              = { checksum_sha256 = "+i2yHUDicCgNkQBknTDqLNkRg12DD/OgqIZGdzCLA3g=", size_bytes = 1085 }
      }
    }
  }

  assert {
    condition = (
      aws_iam_role.silver_gold["gold"].name == "ceiba-retail-lakehouse-dev-gold-role" &&
      aws_iam_role_policy.silver_gold["gold"].name == "ceiba-retail-lakehouse-dev-gold" &&
      toset(keys(aws_cloudwatch_log_group.silver_gold)) == toset(["gold/error", "gold/output"]) &&
      local.gold_release_jobs.gold.script_key == "artifacts/gold/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/ceiba_gold_job.py" &&
      length(local.gold_artifacts) == 8 &&
      length(local.gold_approval_keys) == 2
    )
    error_message = "Activation must retain the resource keys and protect both releases."
  }
}
