locals {
  stage_name  = "dev"
  http_method = "GET"
  route_requires_iam = merge({ "/health" = false }, var.analytical_routes_enabled ? {
    "/sales/summary" = true
    } : {}, var.analytical_routes_enabled && !var.summary_only ? {
    "/sales/temporal"   = true
    "/sales/geography"  = true
    "/sales/customers"  = true
    "/sales/products"   = true
    "/sales/payments"   = true
    "/sales/targets"    = true
    "/sales/filters"    = true
    "/lakehouse/status" = true
  } : {})

  openapi = merge({
    openapi = "3.0.1"
    info    = { title = var.name, version = "1.0.0" }
    paths = {
      for path, requires_iam in local.route_requires_iam : path => {
        (lower(local.http_method)) = {
          security = requires_iam ? [{ sigv4 = [] }] : []
          responses = {
            "200" = { description = "Successful response" }
            "400" = { description = "Invalid request" }
            "503" = { description = "Service unavailable" }
          }
          "x-amazon-apigateway-integration" = {
            type       = "aws_proxy"
            httpMethod = "POST"
            uri        = var.lambda_invoke_arn
          }
        }
      }
    }
    }, var.analytical_routes_enabled ? {
    components = {
      securitySchemes = {
        sigv4 = {
          type                           = "apiKey"
          name                           = "Authorization"
          in                             = "header"
          "x-amazon-apigateway-authtype" = "awsSigv4"
        }
      }
    }
  } : {})
}

resource "aws_api_gateway_rest_api" "this" {
  name              = var.name
  body              = jsonencode(local.openapi)
  put_rest_api_mode = "overwrite"
  fail_on_warnings  = true

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

resource "aws_api_gateway_deployment" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id

  triggers = {
    contract = sha256(aws_api_gateway_rest_api.this.body)
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "access" {
  count = var.access_logs_enabled ? 1 : 0

  name              = "/aws/apigateway/${var.name}/${local.stage_name}/access"
  retention_in_days = 14
}

resource "aws_api_gateway_stage" "dev" {
  rest_api_id           = aws_api_gateway_rest_api.this.id
  deployment_id         = aws_api_gateway_deployment.this.id
  stage_name            = local.stage_name
  cache_cluster_enabled = false
  xray_tracing_enabled  = false

  dynamic "access_log_settings" {
    for_each = aws_cloudwatch_log_group.access

    content {
      destination_arn = trimsuffix(access_log_settings.value.arn, ":*")
      format = jsonencode({
        requestId         = "$context.extendedRequestId"
        method            = "$context.httpMethod"
        route             = "$context.resourcePath"
        status            = "$context.status"
        latencyMs         = "$context.responseLatency"
        integrationStatus = "$context.integration.integrationStatus"
      })
    }
  }
}

resource "aws_api_gateway_method_settings" "dev" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.dev.stage_name
  method_path = "*/*"

  settings {
    throttling_rate_limit  = 2
    throttling_burst_limit = 5
    caching_enabled        = false
    metrics_enabled        = false
    logging_level          = "OFF"
    data_trace_enabled     = false
  }
}

resource "aws_lambda_permission" "route" {
  for_each = local.route_requires_iam

  statement_id  = "AllowRestApi-${aws_api_gateway_rest_api.this.id}-${local.stage_name}-${local.http_method}-${replace(trimprefix(each.key, "/"), "/", "-")}"
  action        = "lambda:InvokeFunction"
  function_name = var.lambda_function_arn
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.this.execution_arn}/${local.stage_name}/${local.http_method}${each.key}"

  # On first creation, grant invocation only after the stage has throttling.
  depends_on = [aws_api_gateway_method_settings.dev]
}
