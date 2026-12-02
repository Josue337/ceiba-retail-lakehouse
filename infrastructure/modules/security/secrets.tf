resource "aws_secretsmanager_secret" "neon_oltp" {
  name        = "${var.project_name}/${var.environment}/neon-oltp"
  description = "Connection credentials for Neon retail OLTP"

  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "neon_dw" {
  name        = "${var.project_name}/${var.environment}/neon-dw"
  description = "Connection credentials for Neon Data Warehouse"

  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "neon_dw_api" {
  name        = "${var.project_name}/${var.environment}/neon-dw-api"
  description = "Read-only API connection credentials for Neon Data Warehouse"

  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "customer_hmac" {
  name        = "${var.project_name}/${var.environment}/customer-hmac"
  description = "Versioned HMAC key metadata for Gold customer pseudonymization"

  recovery_window_in_days = 7
}
