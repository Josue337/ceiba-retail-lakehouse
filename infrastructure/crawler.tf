locals {
  historical_tables = toset([
    "caja",
    "canal_venta",
    "categoria",
    "cliente",
    "detalle_factura",
    "factura",
    "horario_tienda",
    "marca",
    "medio_pago",
    "pago_factura",
    "precio_producto",
    "producto",
    "tienda",
    "zona_comercial"
  ])
}

resource "aws_glue_crawler" "landing" {
  name          = "${local.name_prefix}-landing-crawler"
  description   = "Discover historical retail schemas in Landing"
  database_name = module.catalog.database_names["landing"]
  role          = module.security.glue_role_arn

  dynamic "s3_target" {
    for_each = local.historical_tables

    content {
      path = "s3://${module.storage.bucket_name}/landing/fuente=${s3_target.value}/"
    }
  }

  schema_change_policy {
    delete_behavior = "LOG"
    update_behavior = "UPDATE_IN_DATABASE"
  }

  recrawl_policy {
    recrawl_behavior = "CRAWL_EVERYTHING"
  }

  depends_on = [module.security]
}
