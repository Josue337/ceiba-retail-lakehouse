variable "backend_vercel_oidc" {
  description = "Enable the production Vercel caller by creating or explicitly reusing its team OIDC provider."
  type        = string
  default     = "disabled"
  nullable    = false

  validation {
    condition     = contains(["disabled", "create", "reuse"], var.backend_vercel_oidc)
    error_message = "Select disabled, create, or reuse for the Vercel OIDC provider."
  }

  validation {
    condition = var.backend_vercel_oidc == "disabled" || (
      var.backend_rest_api.enabled && var.backend_rest_api.analytical_routes_enabled &&
      !var.backend_rest_api.summary_only
    )
    error_message = "Vercel OIDC requires the REST API with all analytical routes enabled."
  }
}

locals {
  vercel_oidc_host_path    = "oidc.vercel.com/ceiba-retail"
  vercel_oidc_issuer       = "https://${local.vercel_oidc_host_path}"
  vercel_oidc_audience     = "https://vercel.com/ceiba-retail"
  vercel_oidc_subject      = "owner:ceiba-retail:project:ceiba-retail-analytics:environment:production"
  vercel_oidc_provider_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:oidc-provider/${local.vercel_oidc_host_path}"
}

data "aws_iam_openid_connect_provider" "vercel" {
  count = var.backend_vercel_oidc == "reuse" ? 1 : 0
  arn   = local.vercel_oidc_provider_arn
}

resource "aws_iam_openid_connect_provider" "vercel" {
  count          = var.backend_vercel_oidc == "create" ? 1 : 0
  url            = local.vercel_oidc_issuer
  client_id_list = [local.vercel_oidc_audience]
}

resource "aws_iam_role" "vercel_frontend" {
  count = var.backend_vercel_oidc == "disabled" ? 0 : 1
  name  = "${local.name_prefix}-vercel-frontend"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "sts:AssumeRoleWithWebIdentity"
      Principal = {
        Federated = local.vercel_oidc_provider_arn
      }
      Condition = {
        StringEquals = {
          ("${local.vercel_oidc_host_path}:aud") = local.vercel_oidc_audience
          ("${local.vercel_oidc_host_path}:sub") = local.vercel_oidc_subject
        }
      }
    }]
  })

  depends_on = [aws_iam_openid_connect_provider.vercel]

  lifecycle {
    precondition {
      condition = alltrue([
        for provider in data.aws_iam_openid_connect_provider.vercel :
        contains(provider.client_id_list, local.vercel_oidc_audience)
      ])
      error_message = "The existing Vercel team OIDC provider must already accept the approved audience."
    }
  }
}

resource "aws_iam_role_policy" "vercel_frontend" {
  count = length(aws_iam_role.vercel_frontend)
  name  = "invoke-ceiba-retail-api"
  role  = aws_iam_role.vercel_frontend[count.index].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "execute-api:Invoke"
      Resource = sort(tolist(module.backend_rest_api[0].iam_invocation_arns))
    }]
  })
}

output "vercel_frontend_role_arn" {
  description = "Role ARN for the Vercel production AWS_ROLE_ARN, or null when disabled."
  value       = one(aws_iam_role.vercel_frontend[*].arn)
}
