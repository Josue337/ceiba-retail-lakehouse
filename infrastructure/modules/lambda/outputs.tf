output "deployment" {
  description = "Backend Lambda integration metadata and the approved ZIP digest."
  value = {
    function_name   = aws_lambda_function.api.function_name
    function_arn    = aws_lambda_function.api.arn
    invoke_arn      = aws_lambda_function.api.invoke_arn
    role_name       = aws_iam_role.api.name
    log_group_name  = aws_cloudwatch_log_group.api.name
    artifact_sha256 = var.artifact.sha256
  }
}
