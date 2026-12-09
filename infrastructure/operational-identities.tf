variable "operational_identity_userids" {
  description = "Reviewed AWS Login identities for operational role separation."
  type = object({
    operator = string
    approver = string
  })
  default = null

  validation {
    condition = var.operational_identity_userids == null ? true : (
      var.operational_identity_userids.operator !=
      var.operational_identity_userids.approver &&
      alltrue([
        for id in values(var.operational_identity_userids) :
        can(regex("^AROA[A-Z0-9]+:[A-Za-z0-9+=,.@_-]+$", id))
      ])
    )
    error_message = "Provide two distinct verified AWS identities."
  }
}

resource "aws_iam_role" "operational_entry" {
  for_each = var.operational_identity_userids == null ? {} : {
    operator = var.operational_identity_userids.operator
    approver = var.operational_identity_userids.approver
  }

  name                 = "${local.name_prefix}-${each.key}-entry"
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "sts:AssumeRole"
      Principal = {
        AWS = local.operational_login_role_arn
      }
      Condition = {
        StringEquals = {
          "aws:userid" = each.value
        }
      }
    }]
  })
}

output "operational_entry_role_arns" {
  description = "Dedicated operational entry roles."
  value = {
    for name, role in aws_iam_role.operational_entry :
    name => role.arn
  }
}

locals {
  operational_role_arn_prefix = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/"
  operational_login_role_arn  = "${local.operational_role_arn_prefix}managed/AccountFullAccessRole"
  operational_entry_arns = {
    for name, role in aws_iam_role.operational_entry : name => "${local.operational_role_arn_prefix}${role.name}"
  }
  operational_entry_targets = {
    operator = local.september_enabled ? ["${local.operational_role_arn_prefix}${local.september_name}-operator"] : []
    approver = concat(
      var.silver_operations_enabled ? [local.silver_operator_role_arns.approver] : [],
      var.gold_operations_enabled ? [local.gold_operator_roles.approver] : [],
      local.september_enabled ? ["${local.operational_role_arn_prefix}${local.september_name}-approver"] : [],
    )
  }
}

resource "aws_iam_role_policy" "operational_entry" {
  for_each = {
    for name, role in aws_iam_role.operational_entry : name => role
    if length(local.operational_entry_targets[name]) > 0
  }

  name = "assume-authorized-operational-roles"
  role = each.value.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "AssumeAuthorizedRoles"
      Effect   = "Allow"
      Action   = "sts:AssumeRole"
      Resource = local.operational_entry_targets[each.key]
    }]
  })
}
