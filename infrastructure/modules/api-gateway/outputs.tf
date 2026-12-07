output "deployment" {
  description = "Identifiers and URLs for the deployed API and the analytical routes setting."
  value = {
    api_id                    = aws_api_gateway_rest_api.this.id
    stage                     = aws_api_gateway_stage.dev.stage_name
    base_url                  = trimsuffix(aws_api_gateway_stage.dev.invoke_url, "/")
    health_url                = "${trimsuffix(aws_api_gateway_stage.dev.invoke_url, "/")}/health"
    analytical_routes_enabled = var.analytical_routes_enabled
  }

  depends_on = [aws_lambda_permission.route]
}

output "iam_invocation_arns" {
  description = "Exact execution ARNs for the IAM-protected methods."
  value = toset([
    for path, requires_iam in local.route_requires_iam :
    aws_lambda_permission.route[path].source_arn if requires_iam
  ])
}
