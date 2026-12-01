variable "project_name" {
  description = "Name of the lakehouse project"
  type        = string
  default     = "ceiba-retail-lakehouse"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "Environment must be dev, test or prod."
  }
}

variable "aws_region" {
  description = "AWS deployment region"
  type        = string
  default     = "us-east-2"
}

variable "budget_limit_usd" {
  description = "Monthly AWS budget limit in USD"
  type        = number
  default     = 20

  validation {
    condition     = var.budget_limit_usd > 0 && var.budget_limit_usd <= 20
    error_message = "Budget must be greater than zero and at most 20 USD."
  }
}

variable "budget_alert_email" {
  description = "Email address for AWS budget notifications"
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@ ]+@[^@ ]+\\.[^@ ]+$", var.budget_alert_email))
    error_message = "A valid notification email is required."
  }
}

variable "phase2_glue_jobs" {
  description = "Opt-in Glue jobs and their approved artifacts, runtime arguments and capacity."
  type = map(object({
    enabled         = optional(bool, false)
    script_key      = optional(string)
    zip_key         = optional(string)
    role_arn        = optional(string)
    output_prefixes = optional(set(string), [])
    arguments       = optional(map(string), {})
    worker_type     = optional(string, "G.1X")
    workers         = optional(number, 2)
    timeout_minutes = optional(number, 15)
  }))
  default = {}

  validation {
    condition     = var.phase2_glue_jobs == null ? false : alltrue([for job in values(var.phase2_glue_jobs) : job != null])
    error_message = "phase2_glue_jobs and its job entries must not be null. Use an empty map or enabled = false to leave jobs disabled."
  }

  validation {
    condition     = var.phase2_glue_jobs == null ? true : alltrue([for name in keys(var.phase2_glue_jobs) : contains(keys(local.phase2_allowed_arguments), name)])
    error_message = "Job keys must be bronze-incremental, silver or gold."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs : !job.enabled ? true : try(
        can(regex("^artifacts/${name}/[A-Za-z0-9_.=-]+/[A-Za-z0-9_.=-]+[.]py$", job.script_key)) &&
        can(regex("^artifacts/${name}/[A-Za-z0-9_.=-]+/[A-Za-z0-9_.=-]+[.]zip$", job.zip_key)) &&
        dirname(job.script_key) == dirname(job.zip_key) &&
        !contains(split("/", job.script_key), ".") &&
        !contains(split("/", job.script_key), "..") &&
        length(job.script_key) <= 1024 && length(job.zip_key) <= 1024, false
      )
      if job != null
    ])
    error_message = "Each enabled job needs a .py script and a .zip under the same artifacts/<job>/<release>/ directory in the project bucket."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs : name == "bronze-incremental" ? (
        (!job.enabled || length(job.output_prefixes) > 0) && alltrue([
          for prefix in job.output_prefixes : try(
            can(regex("^bronze/(incremental|fuente=[A-Za-z0-9_-]+/lote=0[12])(/[A-Za-z0-9_.=-]+)*$", prefix)) &&
            !contains(split("/", prefix), ".") && !contains(split("/", prefix), ".."), false
          )
        ])
      ) : length(job.output_prefixes) == 0
      if job != null
    ])
    error_message = "Only Bronze incremental may set output_prefixes. When enabled, it requires at least one valid incremental Bronze prefix without a trailing slash."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs : name == "bronze-incremental" ? job.role_arn == null : (
        job.role_arn == null ? !job.enabled : (
          can(regex("^arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/([!-~]{1,510}/)?[A-Za-z0-9_+=,.@-]{1,64}$", job.role_arn)) &&
          !contains([
            lower(module.security.glue_role_name),
            lower(local.bronze_incremental_role_name)
          ], lower(basename(job.role_arn)))
        )
      )
      if job != null
    ])
    error_message = "Bronze incremental uses its managed role. A Silver or Gold execution role must be a valid IAM role ARN in the deployment account and distinct from both Bronze roles."
  }

  validation {
    condition     = var.phase2_glue_jobs == null ? true : alltrue([for name, job in var.phase2_glue_jobs : name == "bronze-incremental" || !job.enabled if job != null])
    error_message = "Silver and Gold must stay disabled until their execution roles, job arguments and data contracts are reviewed."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for job in values(var.phase2_glue_jobs) :
      job.worker_type == "G.1X" && job.workers == 2 &&
      job.timeout_minutes >= 1 && job.timeout_minutes <= 15 &&
      floor(job.timeout_minutes) == job.timeout_minutes
      if job != null
    ])
    error_message = "Phase 2 jobs require G.1X, exactly two workers and an integer timeout from 1 to 15 minutes."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue(flatten([
      for job in values(var.phase2_glue_jobs) : [
        for arg, value in job.arguments : can(regex("^--[A-Za-z][A-Za-z0-9_-]*$", arg)) && value != null
      ] if job != null
    ]))
    error_message = "Job argument names must begin with -- followed by a letter and contain only letters, digits, hyphens or underscores. Argument values must not be null."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs :
      alltrue([for arg in keys(job.arguments) : contains(local.phase2_allowed_arguments[name], arg)])
      if job != null && contains(keys(local.phase2_allowed_arguments), name)
    ])
    error_message = "Custom job arguments must be on the approved per-job allowlist. All three allowlists are empty for this checkpoint."
  }
}
