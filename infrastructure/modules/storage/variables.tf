variable "name_prefix" {
  description = "Common resource naming prefix"
  type        = string
}

variable "account_id" {
  description = "AWS account identifier"
  type        = string
}

variable "silver_protection" {
  description = "Protect the approved Silver paths before publishing release artifacts."
  type = object({
    input_keys         = list(string)
    publisher_role_arn = string
    execution_role_arn = string
    approver_role_arn  = string
  })
  default = null
}
