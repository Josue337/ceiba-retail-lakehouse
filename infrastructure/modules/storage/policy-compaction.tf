locals {
  # Build the compact policy from the same statements used for the existing policy.
  # Group by the complete deny predicate before taking the union of its resources.
  publication_denies = {
    for statement in data.aws_iam_policy_document.lakehouse.statement : jsonencode({
      Effect    = statement.effect
      Action    = sort(tolist(statement.actions))
      Principal = one(one(statement.principals).identifiers)
      Condition = { for test in distinct([for condition in statement.condition : condition.test]) : test => {
        for condition in statement.condition : condition.variable => condition.values if condition.test == test
      } }
    }) => statement...
  }
  compact_publication_statements = [for predicate, statements in local.publication_denies : merge(
    { for key, value in jsondecode(predicate) : key => value if key != "Condition" || length(value) > 0 },
    length(statements) == 1 ? { Sid = one(statements).sid } : {},
    {
      Resource = [for arn in sort(distinct(flatten([for statement in statements : tolist(statement.resources)]))) : arn if !(
        startswith(arn, "${aws_s3_bucket.lakehouse.arn}/manifests/silver-input/") && endswith(arn, ".json") &&
        arn != "${aws_s3_bucket.lakehouse.arn}/manifests/silver-input/*.json" &&
        contains(flatten([for statement in statements : tolist(statement.resources)]), "${aws_s3_bucket.lakehouse.arn}/manifests/silver-input/*.json") ||
        arn == "${aws_s3_bucket.lakehouse.arn}/silver/runs/*/_published.json" &&
        contains(flatten([for statement in statements : tolist(statement.resources)]), "${aws_s3_bucket.lakehouse.arn}/silver/runs/*")
      )]
    }
  )]
  compact_publication_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.compact_publication_statements
  })
  # Base64 length gives the UTF-8 byte count even if keys contain Unicode.
  compact_policy_base64 = base64encode(local.compact_publication_policy)
  compact_publication_policy_bytes = length(local.compact_policy_base64) * 3 / 4 - (
    endswith(local.compact_policy_base64, "==") ? 2 : endswith(local.compact_policy_base64, "=") ? 1 : 0
  )
}
