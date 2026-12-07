mock_provider "aws" {
  mock_resource "aws_api_gateway_rest_api" {
    override_during = plan
    defaults = {
      id            = "api123abcd"
      execution_arn = "arn:aws:execute-api:us-east-2:123456789012:api123abcd"
    }
  }

  mock_resource "aws_api_gateway_deployment" {
    override_during = plan
    defaults        = { id = "mockdeployment" }
  }

  mock_resource "aws_api_gateway_stage" {
    override_during = plan
    defaults        = { invoke_url = "https://api123abcd.execute-api.us-east-2.amazonaws.com/dev" }
  }

  mock_resource "aws_cloudwatch_log_group" {
    override_during = plan
    defaults        = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:/aws/apigateway/ceiba-retail-lakehouse-dev-rest-api/dev/access:*" }
  }
}

variables {
  name                = "ceiba-retail-lakehouse-dev-rest-api"
  lambda_function_arn = "arn:aws:lambda:us-east-2:123456789012:function:ceiba-retail-lakehouse-dev-api"
  lambda_invoke_arn   = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:123456789012:function:ceiba-retail-lakehouse-dev-api/invocations"
}

run "health_only" {
  command = plan
  module {
    source = "./modules/api-gateway"
  }

  assert {
    condition = (
      one(one(aws_api_gateway_rest_api.this.endpoint_configuration).types) == "REGIONAL" &&
      aws_api_gateway_rest_api.this.put_rest_api_mode == "overwrite" &&
      aws_api_gateway_rest_api.this.fail_on_warnings &&
      toset(keys(jsondecode(aws_api_gateway_rest_api.this.body).paths)) == toset(["/health"]) &&
      toset(keys(jsondecode(aws_api_gateway_rest_api.this.body).paths["/health"])) == toset(["get"]) &&
      length(jsondecode(aws_api_gateway_rest_api.this.body).paths["/health"].get.security) == 0
    )
    error_message = "The API must be regional with exactly one public GET /health operation and a strict authoritative import."
  }

  assert {
    condition     = jsondecode(aws_api_gateway_rest_api.this.body).paths["/health"].get["x-amazon-apigateway-integration"] == { type = "aws_proxy", httpMethod = "POST", uri = var.lambda_invoke_arn }
    error_message = "The REST Lambda proxy must use POST internally with the existing invoke ARN."
  }

  assert {
    condition = (
      toset(keys(aws_lambda_permission.route)) == toset(["/health"]) &&
      aws_lambda_permission.route["/health"].function_name == var.lambda_function_arn &&
      aws_lambda_permission.route["/health"].principal == "apigateway.amazonaws.com" &&
      aws_lambda_permission.route["/health"].action == "lambda:InvokeFunction" &&
      aws_lambda_permission.route["/health"].source_arn == "arn:aws:execute-api:us-east-2:123456789012:api123abcd/dev/GET/health"
    )
    error_message = "Only this API's dev GET /health may invoke the existing Lambda."
  }

  assert {
    condition = (
      aws_api_gateway_deployment.this.triggers == tomap({ contract = sha256(aws_api_gateway_rest_api.this.body) }) &&
      aws_api_gateway_stage.dev.deployment_id == aws_api_gateway_deployment.this.id &&
      aws_api_gateway_stage.dev.stage_name == "dev" &&
      aws_api_gateway_method_settings.dev.stage_name == aws_api_gateway_stage.dev.stage_name &&
      aws_api_gateway_method_settings.dev.method_path == "*/*" &&
      one(aws_api_gateway_method_settings.dev.settings).throttling_rate_limit == 2 &&
      one(aws_api_gateway_method_settings.dev.settings).throttling_burst_limit == 5 &&
      !one(aws_api_gateway_method_settings.dev.settings).caching_enabled &&
      !one(aws_api_gateway_method_settings.dev.settings).metrics_enabled &&
      !one(aws_api_gateway_method_settings.dev.settings).data_trace_enabled &&
      one(aws_api_gateway_method_settings.dev.settings).logging_level == "OFF" &&
      !aws_api_gateway_stage.dev.cache_cluster_enabled &&
      !aws_api_gateway_stage.dev.xray_tracing_enabled &&
      length(aws_api_gateway_stage.dev.access_log_settings) == 0 &&
      length(aws_cloudwatch_log_group.access) == 0
    )
    error_message = "The dev stage must use the hashed deployment, throttling 2/5 and no cache, detailed metrics, tracing or logs by default."
  }

  assert {
    condition = output.deployment == {
      api_id                    = "api123abcd"
      stage                     = "dev"
      base_url                  = aws_api_gateway_stage.dev.invoke_url
      health_url                = "${aws_api_gateway_stage.dev.invoke_url}/health"
      analytical_routes_enabled = false
    }
    error_message = "Outputs must expose the deployed API and show that analytics are disabled."
  }
}

run "analytical_routes_require_iam_and_exact_permissions" {
  command = plan
  module {
    source = "./modules/api-gateway"
  }

  variables {
    analytical_routes_enabled = true
  }

  assert {
    condition = (
      output.deployment.analytical_routes_enabled &&
      toset(keys(jsondecode(aws_api_gateway_rest_api.this.body).paths)) == toset([
        "/health", "/sales/summary", "/sales/temporal", "/sales/geography", "/sales/customers",
        "/sales/products", "/sales/payments", "/sales/targets", "/sales/filters", "/lakehouse/status"
      ]) &&
      jsondecode(aws_api_gateway_rest_api.this.body).components.securitySchemes.sigv4["x-amazon-apigateway-authtype"] == "awsSigv4" &&
      alltrue([
        for path, methods in jsondecode(aws_api_gateway_rest_api.this.body).paths :
        toset(keys(methods)) == toset(["get"]) &&
        jsonencode(methods.get.security) == (path == "/health" ? "[]" : "[{\"sigv4\":[]}]") &&
        methods.get["x-amazon-apigateway-integration"] == { type = "aws_proxy", httpMethod = "POST", uri = var.lambda_invoke_arn }
      ])
    )
    error_message = "The explicit opt-in must add exactly nine GET methods with IAM and Lambda proxy integration."
  }

  assert {
    condition = (
      toset(keys(aws_lambda_permission.route)) == toset(keys(jsondecode(aws_api_gateway_rest_api.this.body).paths)) &&
      alltrue([
        for path, permission in aws_lambda_permission.route :
        permission.source_arn == "arn:aws:execute-api:us-east-2:123456789012:api123abcd/dev/GET${path}" &&
        permission.principal == "apigateway.amazonaws.com" && permission.action == "lambda:InvokeFunction" &&
        permission.function_name == var.lambda_function_arn
      ]) &&
      length(toset([for permission in aws_lambda_permission.route : permission.statement_id])) == 10 &&
      aws_api_gateway_deployment.this.triggers.contract != sha256(jsonencode({
        openapi = "3.0.1"
        info    = { title = var.name, version = "1.0.0" }
        paths   = { "/health" = jsondecode(aws_api_gateway_rest_api.this.body).paths["/health"] }
      }))
    )
    error_message = "Route additions must trigger redeployment and grant one exact permission per method and path."
  }
}

run "optional_access_logs" {
  command = plan
  module {
    source = "./modules/api-gateway"
  }

  variables {
    access_logs_enabled = true
  }

  assert {
    condition = (
      one(aws_cloudwatch_log_group.access).name == "/aws/apigateway/ceiba-retail-lakehouse-dev-rest-api/dev/access" &&
      one(aws_cloudwatch_log_group.access).retention_in_days == 14 &&
      one(aws_api_gateway_stage.dev.access_log_settings).destination_arn == trimsuffix(one(aws_cloudwatch_log_group.access).arn, ":*") &&
      jsondecode(one(aws_api_gateway_stage.dev.access_log_settings).format) == {
        requestId         = "$context.extendedRequestId"
        method            = "$context.httpMethod"
        route             = "$context.resourcePath"
        status            = "$context.status"
        latencyMs         = "$context.responseLatency"
        integrationStatus = "$context.integration.integrationStatus"
      }
    )
    error_message = "Opt-in access logs must contain only operational metadata and expire in 14 days."
  }

  assert {
    condition     = toset(keys(jsondecode(aws_api_gateway_rest_api.this.body).paths)) == toset(["/health"]) && !output.deployment.analytical_routes_enabled
    error_message = "Access logging must be independent of the analytics opt-in."
  }
}

run "d22_summary_is_the_only_analytical_route" {
  command = plan

  module {
    source = "./modules/api-gateway"
  }

  variables {
    analytical_routes_enabled = true
    summary_only              = true
  }

  assert {
    condition = (
      toset(keys(aws_lambda_permission.route)) == toset(["/health", "/sales/summary"]) &&
      toset(keys(jsondecode(aws_api_gateway_rest_api.this.body).paths)) == toset(["/health", "/sales/summary"]) &&
      jsonencode(jsondecode(aws_api_gateway_rest_api.this.body).paths["/sales/summary"].get.security) == "[{\"sigv4\":[]}]" &&
      endswith(aws_lambda_permission.route["/sales/summary"].source_arn, "/dev/GET/sales/summary")
    )
    error_message = "D22 must expose only the IAM-protected GET sales summary alongside health."
  }
}
