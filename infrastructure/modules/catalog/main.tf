locals {
  glue_database_prefix = replace(var.name_prefix, "-", "_")

  catalog_layers = toset([
    "landing",
    "bronze",
    "silver",
    "gold"
  ])
}

resource "aws_glue_catalog_database" "lakehouse" {
  for_each = local.catalog_layers

  name = "${local.glue_database_prefix}_${each.key}"

  description = "Ceiba Retail Lakehouse ${each.key} layer"

  location_uri = "s3://${var.bucket_name}/${each.key}/"

  dynamic "create_table_default_permission" {
    for_each = contains(["silver", "gold"], each.key) ? [] : [1]

    content {
      permissions = ["ALL"]

      principal {
        data_lake_principal_identifier = "IAM_ALLOWED_PRINCIPALS"
      }
    }
  }
}
