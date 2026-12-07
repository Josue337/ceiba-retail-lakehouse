mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }

  mock_data "aws_iam_openid_connect_provider" {
    defaults = { client_id_list = ["https://vercel.com/ceiba-retail"] }
  }

  mock_resource "aws_api_gateway_rest_api" {
    override_during = plan
    defaults = {
      id            = "y7s7070fsb"
      execution_arn = "arn:aws:execute-api:us-east-2:123456789012:y7s7070fsb"
    }
  }


}

variables {
  budget_alert_email = "terraform-test@example.invalid"
  emrfs_diagnostic   = { phase = "capture" }
  backend_lambda     = { enabled = true, d234_release = true }
  backend_rest_api   = { enabled = true, analytical_routes_enabled = true }
}

run "disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(aws_iam_openid_connect_provider.vercel) == 0 &&
      length(data.aws_iam_openid_connect_provider.vercel) == 0 &&
      length(aws_iam_role.vercel_frontend) == 0 &&
      length(aws_iam_role_policy.vercel_frontend) == 0 &&
      output.vercel_frontend_role_arn == null
    )
    error_message = "Vercel federation and permissions must be opt-in."
  }
}

run "production_federation_and_exact_invocation_policy" {
  command = plan

  override_resource {
    target          = aws_iam_role.vercel_frontend[0]
    override_during = plan
    values          = { arn = "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-vercel-frontend" }
  }

  variables {
    backend_vercel_oidc = "create"
  }

  assert {
    condition = (
      length(data.aws_iam_openid_connect_provider.vercel) == 0 &&
      one(aws_iam_openid_connect_provider.vercel).url == "https://oidc.vercel.com/ceiba-retail" &&
      toset(one(aws_iam_openid_connect_provider.vercel).client_id_list) == toset(["https://vercel.com/ceiba-retail"]) &&
      output.vercel_frontend_role_arn == "arn:aws:iam::123456789012:role/ceiba-retail-lakehouse-dev-vercel-frontend"
    )
    error_message = "Create only the approved team provider and export the dedicated role ARN."
  }

  assert {
    condition = jsonencode(jsondecode(one(aws_iam_role.vercel_frontend).assume_role_policy)) == jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Effect    = "Allow"
        Action    = "sts:AssumeRoleWithWebIdentity"
        Principal = { Federated = "arn:aws:iam::123456789012:oidc-provider/oidc.vercel.com/ceiba-retail" }
        Condition = {
          StringEquals = {
            "oidc.vercel.com/ceiba-retail:aud" = "https://vercel.com/ceiba-retail"
            "oidc.vercel.com/ceiba-retail:sub" = "owner:ceiba-retail:project:ceiba-retail-analytics:environment:production"
          }
        }
      }]
    })
    error_message = "Trust only the exact Vercel project in Production with the team audience."
  }

  assert {
    condition = (
      one(aws_iam_role_policy.vercel_frontend).role == one(aws_iam_role.vercel_frontend).name &&
      jsonencode(jsondecode(one(aws_iam_role_policy.vercel_frontend).policy)) == jsonencode({
        Version = "2012-10-17"
        Statement = [{
          Effect = "Allow"
          Action = "execute-api:Invoke"
          Resource = [
            for path in [
              "lakehouse/status", "sales/customers", "sales/filters", "sales/geography", "sales/payments",
              "sales/products", "sales/summary", "sales/targets", "sales/temporal"
            ] : "arn:aws:execute-api:us-east-2:123456789012:y7s7070fsb/dev/GET/${path}"
          ]
        }]
      })
    )
    error_message = "Grant only the nine exact API Gateway GET resources."
  }
}

run "reuse_compatible_provider_by_arn" {
  command = plan

  variables {
    backend_vercel_oidc = "reuse"
  }

  assert {
    condition = (
      length(aws_iam_openid_connect_provider.vercel) == 0 &&
      one(data.aws_iam_openid_connect_provider.vercel).arn == "arn:aws:iam::123456789012:oidc-provider/oidc.vercel.com/ceiba-retail" &&
      one(jsondecode(one(aws_iam_role.vercel_frontend).assume_role_policy).Statement).Principal.Federated == one(data.aws_iam_openid_connect_provider.vercel).arn
    )
    error_message = "Read the compatible provider without adopting it and preserve the exact trust."
  }
}

run "reject_reuse_without_audience" {
  command = plan

  variables {
    backend_vercel_oidc = "reuse"
  }

  override_data {
    target = data.aws_iam_openid_connect_provider.vercel
    values = { client_id_list = ["https://vercel.com/otro-equipo"] }
  }

  expect_failures = [aws_iam_role.vercel_frontend]
}

run "reject_oidc_without_full_api" {
  command = plan

  variables {
    backend_vercel_oidc = "create"
    backend_rest_api    = { enabled = true, analytical_routes_enabled = true, summary_only = true }
  }

  expect_failures = [var.backend_vercel_oidc]
}
