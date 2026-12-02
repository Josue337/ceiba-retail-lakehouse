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
