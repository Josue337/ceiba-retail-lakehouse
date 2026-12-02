resource "aws_dynamodb_table" "etl_batches" {
  name         = "${local.name_prefix}-etl-batches"
  billing_mode = "PAY_PER_REQUEST"

  hash_key  = "batch_id"
  range_key = "stage"

  attribute {
    name = "batch_id"
    type = "S"
  }

  attribute {
    name = "stage"
    type = "S"
  }

  server_side_encryption {
    enabled = true
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {
    Name = "${local.name_prefix}-etl-batches"
  }
}
