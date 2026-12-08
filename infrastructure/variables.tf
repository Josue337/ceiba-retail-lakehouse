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

variable "silver_gold_control_enabled" {
  description = "Explicitly provision the independent Silver and Gold publication control tables."
  type        = bool
  default     = false
  nullable    = false
}

variable "silver_operations_enabled" {
  description = "Provision the D21.2 Silver operator roles and bucket protection independently of the Glue job."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.silver_operations_enabled || var.silver_gold_control_enabled
    error_message = "Silver operation requires the publication control tables."
  }
}

variable "silver_candidate_revision" {
  description = "Committed Silver candidate to protect before upload, independently of the active job."
  type        = string
  default     = null

  validation {
    condition = var.silver_candidate_revision == null ? true : (
      var.silver_operations_enabled &&
      can(regex("^[0-9a-f]{40}$", var.silver_candidate_revision)) &&
      !contains([local.silver_legacy_revision, local.silver_bootstrap_revision], var.silver_candidate_revision)
    )
    error_message = "Silver candidate protection requires the operator roles and a new lowercase Git revision."
  }
}

variable "silver_release_versions" {
  description = "Verified S3 artifact versions that activate the reviewed Silver release."
  type = object({
    revision          = optional(string)
    script_version_id = string
    zip_version_id    = string
    script_sha256     = optional(string)
    zip_sha256        = optional(string)
  })
  default = null

  validation {
    condition = var.silver_release_versions == null ? true : (
      var.silver_operations_enabled &&
      (
        contains([local.silver_legacy_revision, local.silver_bootstrap_revision], coalesce(var.silver_release_versions.revision, local.silver_legacy_revision)) ? (
          var.silver_release_versions.script_sha256 == null && var.silver_release_versions.zip_sha256 == null
          ) : (
          can(regex("^[0-9a-f]{40}$", var.silver_release_versions.revision)) &&
          alltrue([for sha in [var.silver_release_versions.script_sha256, var.silver_release_versions.zip_sha256] : can(regex("^[0-9a-f]{64}$", sha))])
        )
      ) &&
      alltrue([
        for id in [var.silver_release_versions.script_version_id, var.silver_release_versions.zip_version_id] :
        try(can(regex("^[^[:space:][:cntrl:]]+$", id)) && length(id) <= 1024 && id != "null", false)
      ])
    )
    error_message = "Silver activation requires operator roles and valid, non-null S3 VersionIds."
  }
}

variable "silver_retained_revisions" {
  description = "Previous official Silver revisions whose code and approvals remain protected after a release switch."
  type        = set(string)
  default     = []
  nullable    = false

  validation {
    condition = (var.silver_operations_enabled || length(var.silver_retained_revisions) == 0) && alltrue([
      for revision in var.silver_retained_revisions : can(regex("^[0-9a-f]{40}$", revision))
    ])
    error_message = "Retained Silver revisions require Silver operations and lowercase Git SHAs."
  }
}

variable "release_only_prefixes" {
  description = "Exact Silver and Gold revision prefixes verified and reserved exclusively for immutable release artifacts."
  type        = set(string)
  default     = []
  nullable    = false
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
    artifact_approval = optional(object({
      script_version_id = string
      script_sha256     = string
      zip_version_id    = string
      zip_sha256        = string
    }))
    historical_inventory_key    = optional(string)
    hmac_secret_version_id      = optional(string)
    warehouse_secret_version_id = optional(string)
    timestamp_basis             = optional(string)
    wheels_approval = optional(object({
      version_id = string
      sha256     = string
    }))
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
        length(job.output_prefixes) == 0 || job.output_prefixes == local.bronze_incremental_run_prefixes
      ) : length(job.output_prefixes) == 0
      if job != null
    ])
    error_message = "Omit output_prefixes or use exactly the two approved Bronze incremental run prefixes without trailing slashes. Silver and Gold must leave output_prefixes empty."
  }

  validation {
    condition     = var.phase2_glue_jobs == null ? true : alltrue([for job in values(var.phase2_glue_jobs) : job.role_arn == null if job != null])
    error_message = "Phase 2 jobs use dedicated Terraform-managed execution roles. Omit role_arn."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs : !job.enabled || name == "bronze-incremental" ? true : (
        var.silver_gold_control_enabled &&
        try(
          can(regex("^[0-9a-f]{40}$", basename(dirname(job.script_key)))) &&
          alltrue([
            for id in [job.artifact_approval.script_version_id, job.artifact_approval.zip_version_id] :
            can(regex("^[^[:space:][:cntrl:]]+$", id)) && length(id) <= 1024 && id != "null"
          ]) &&
          alltrue([
            for digest in [job.artifact_approval.script_sha256, job.artifact_approval.zip_sha256] :
            can(regex("^[0-9a-f]{64}$", digest))
          ]), false
        )
      ) if job != null
    ])
    error_message = "Silver and Gold require enabled control tables and approved script/ZIP versions and SHA-256 values under the same full Git revision."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs : (
        (name == "bronze-incremental" || !job.enabled) &&
        job.historical_inventory_key == null &&
        (name == "gold" ? (
          !job.enabled || can(regex("^[A-Za-z0-9_-]{32,64}$", job.hmac_secret_version_id))
        ) : job.hmac_secret_version_id == null) &&
        (name == "gold" ? (
          !job.enabled || try(
            can(regex("^[A-Za-z0-9_-]{32,64}$", job.warehouse_secret_version_id)) &&
            contains(["utc", "bogota_wall_clock"], job.timestamp_basis) &&
            can(regex("^[^[:space:][:cntrl:]]+$", job.wheels_approval.version_id)) &&
            length(job.wheels_approval.version_id) <= 1024 &&
            job.wheels_approval.version_id != "null" &&
            can(regex("^[0-9a-f]{64}$", job.wheels_approval.sha256)),
            false
          )
        ) : job.warehouse_secret_version_id == null && job.timestamp_basis == null && job.wheels_approval == null) &&
        (name != "bronze-incremental" || job.artifact_approval == null)
      ) if job != null
    ])
    error_message = "Activate Silver through silver_release_versions and D22 Gold through gold_release. Keep stage-specific arguments on their own job."
  }

  validation {
    condition = var.phase2_glue_jobs == null ? true : alltrue([
      for name, job in var.phase2_glue_jobs :
      job.worker_type == "G.1X" && job.workers == 2 &&
      job.timeout_minutes >= 1 && job.timeout_minutes <= 15 &&
      floor(job.timeout_minutes) == job.timeout_minutes &&
      (name == "bronze-incremental" || job.timeout_minutes == 15)
      if job != null
    ])
    error_message = "Phase 2 jobs require two G.1X workers. Timeout must be 15 minutes for Silver and Gold, or an integer from 1 to 15 for Bronze incremental."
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
