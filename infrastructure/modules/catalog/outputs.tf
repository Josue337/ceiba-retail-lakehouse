output "database_names" {
  description = "Glue database names by layer"
  value = {
    for layer, database in aws_glue_catalog_database.lakehouse :
    layer => database.name
  }
}

output "database_arns" {
  description = "Glue database ARNs by layer"
  value = {
    for layer, database in aws_glue_catalog_database.lakehouse :
    layer => database.arn
  }
}
