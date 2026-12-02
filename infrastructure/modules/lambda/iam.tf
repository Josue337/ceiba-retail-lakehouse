resource "aws_iam_role" "api" {
  name = "${local.function_name}-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "api" {
  name = "${local.function_name}-execution"
  role = aws_iam_role.api.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadCurrentNeonApiSecret"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = var.neon_api_secret_arn
        Condition = {
          StringEqualsIfExists = { "secretsmanager:VersionStage" = "AWSCURRENT" }
          Null                 = { "secretsmanager:VersionId" = "true" }
        }
      },
      {
        Sid      = "WriteFunctionLogStreams"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${trimsuffix(aws_cloudwatch_log_group.api.arn, ":*")}:log-stream:*"
      }
    ]
  })
}
