mock_provider "aws" {
  override_during = plan
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::ceiba-synthetic" }
  }
}

run "compact_policy_preserves_deny_predicates" {
  command = plan
  module {
    source = "./modules/storage"
  }

  variables {
    name_prefix = "ceiba-synthetic"
    account_id  = "123456789012"
    silver_protection = {
      input_keys = [
        "artifacts/silver/previous/release.json",
        "artifacts/silver/candidate/release.json",
        "manifests/silver-input/????????????????????????????????????????????????????????????????.json",
      ]
      publisher_role_arn = "arn:aws:iam::123456789012:role/silver-publisher"
      approver_role_arn  = "arn:aws:iam::123456789012:role/silver-approver"
      execution_role_arn = "arn:aws:iam::123456789012:role/silver-executor"
    }
    gold_protection = {
      artifact_keys      = ["artifacts/gold/previous/release.json", "artifacts/gold/candidate/release.json"]
      approval_keys      = ["manifests/gold-approvals/previous/????????????????????????????????.json"]
      publisher_role_arn = "arn:aws:iam::123456789012:role/gold-publisher"
      approver_role_arn  = "arn:aws:iam::123456789012:role/gold-approver"
      execution_role_arn = "arn:aws:iam::123456789012:role/gold-executor"
    }
    september_protection = {
      gates       = ["manifests/september-workflow/????????????????????????????????/start.json"]
      reception   = ["reception/september/????????????????????????????????/source.csv"]
      intake_keys = ["landing/incremental/lote=03/source.csv"]
      gate_writer = "arn:aws:iam::123456789012:role/september-approver"
    }
    athena_sealed_paths = [
      "silver/runs/execution_id=11111111111111111111111111111111/",
      "gold/runs/execution_id=22222222222222222222222222222222/data/",
    ]
  }

  assert {
    condition = (
      length(local.compact_publication_statements) < length(data.aws_iam_policy_document.lakehouse.statement) &&
      alltrue([for s in local.compact_publication_statements : s.Effect == "Deny" && s.Principal == "*"]) &&
      alltrue(flatten([for predicate, original in local.publication_denies : [
        for arn in distinct(flatten([for statement in original : tolist(statement.resources)])) :
        anytrue([for statement in local.compact_publication_statements : (
          jsonencode(merge(jsondecode(predicate), { Condition = try(statement.Condition, {}) })) == predicate &&
          toset(statement.Action) == toset(jsondecode(predicate).Action) &&
          (contains(statement.Resource, arn) ||
            startswith(arn, "arn:aws:s3:::ceiba-synthetic/manifests/silver-input/") && endswith(arn, ".json") &&
            contains(statement.Resource, "arn:aws:s3:::ceiba-synthetic/manifests/silver-input/*.json") ||
            arn == "arn:aws:s3:::ceiba-synthetic/silver/runs/*/_published.json" &&
            contains(statement.Resource, "arn:aws:s3:::ceiba-synthetic/silver/runs/*")
          )
        )])
      ]])) &&
      alltrue([for statement in local.compact_publication_statements : alltrue([
        for arn in statement.Resource : contains(flatten([
          for original in local.publication_denies[jsonencode({
            Effect    = statement.Effect
            Principal = statement.Principal
            Action    = statement.Action
            Condition = try(statement.Condition, {})
          })] : tolist(original.resources)
        ]), arn)
      ])])
    )
    error_message = "Each explicit denial must retain its exact predicate and resource coverage without adding new resources."
  }

  assert {
    condition = (
      toset(one([for s in local.compact_publication_statements : s if try(s.Sid, "") == "SealAthenaPublicationPaths"]).Resource) == toset([
        for path in var.athena_sealed_paths : "arn:aws:s3:::ceiba-synthetic/${path}*"
      ]) &&
      aws_s3_bucket_policy.lakehouse.policy == local.compact_publication_policy
    )
    error_message = "The exact compact JSON sent to S3 must preserve both G1 seal statements' resource paths."
  }
}

run "expand_only_verified_release_prefixes" {
  command = plan
  module {
    source = "./modules/storage"
  }

  variables {
    name_prefix = "ceiba-synthetic"
    account_id  = "123456789012"
    release_only_prefixes = [
      "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/",
      "artifacts/gold/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/",
    ]
    silver_protection = {
      input_keys = [
        "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/ceiba_silver_job.py",
        "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/release.json",
        "artifacts/silver/cccccccccccccccccccccccccccccccccccccccc/release.json",
        "manifests/authorizations/silver-empty-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.json",
      ]
      publisher_role_arn = "arn:aws:iam::123456789012:role/silver-publisher"
      approver_role_arn  = "arn:aws:iam::123456789012:role/silver-approver"
      execution_role_arn = "arn:aws:iam::123456789012:role/silver-executor"
    }
    gold_protection = {
      artifact_keys = [
        "artifacts/gold/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/ceiba_gold_job.py",
        "artifacts/gold/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/release.json",
      ]
      approval_keys      = ["manifests/gold-approvals/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/????????????????????????????????.json"]
      publisher_role_arn = "arn:aws:iam::123456789012:role/gold-publisher"
      approver_role_arn  = "arn:aws:iam::123456789012:role/gold-approver"
      execution_role_arn = "arn:aws:iam::123456789012:role/gold-executor"
    }
    athena_sealed_paths = [
      "silver/runs/execution_id=11111111111111111111111111111111/",
      "gold/runs/execution_id=22222222222222222222222222222222/data/",
    ]
  }

  assert {
    condition = (
      toset(local.silver_input_paths) == toset([
        "artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/*",
        "artifacts/silver/cccccccccccccccccccccccccccccccccccccccc/release.json",
        "manifests/authorizations/silver-empty-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.json",
      ]) &&
      toset(local.gold_artifact_paths) == toset(["artifacts/gold/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/*"]) &&
      alltrue([for prefix in var.release_only_prefixes : toset([
        for statement in data.aws_iam_policy_document.lakehouse.statement : statement.sid
        if contains(statement.resources, "arn:aws:s3:::ceiba-synthetic/${prefix}*")
        ]) == (startswith(prefix, "artifacts/silver/") ? toset([
          "RequireSilverCreateOnly", "RestrictSilverInputWriter", "ProtectSilverReferencesFromDeletion"
          ]) : toset([
          "RequireGoldCreateOnly", "RestrictGoldArtifactWriter", "ProtectGoldReferencesFromDeletion"
      ]))])
    )
    error_message = "Expand the existing create-only, publisher and version-deletion denies only within verified release prefixes."
  }
}

run "reject_prefix_without_configured_release_keys" {
  command = plan
  module {
    source = "./modules/storage"
  }

  variables {
    name_prefix           = "ceiba-synthetic"
    account_id            = "123456789012"
    release_only_prefixes = ["artifacts/silver/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"]
  }

  expect_failures = [aws_s3_bucket_policy.lakehouse]
}
