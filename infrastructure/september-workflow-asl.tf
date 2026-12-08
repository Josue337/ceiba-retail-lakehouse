locals {
  september_flow_stages    = { bronze = "silver", silver = "gold", gold = "catalog" }
  september_lambda_task    = "arn:aws:states:::lambda:invoke"
  september_lambda_failure = [{ ErrorEquals = ["States.ALL"], ResultPath = null, Next = "InterventionRequired" }]
  september_read_retry = [{
    ErrorEquals     = ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"]
    IntervalSeconds = 2
    BackoffRate     = 2
    MaxAttempts     = 2
  }]
  september_coordinator_task = {
    Type           = "Task"
    Resource       = local.september_lambda_task
    TimeoutSeconds = 310
    ResultSelector = { "value.$" = "$.Payload" }
    Retry          = local.september_read_retry
    Catch          = local.september_lambda_failure
  }
  september_stage_states = [
    for stage, next in local.september_flow_stages : {
      "Prepare-${stage}" = merge(local.september_coordinator_task, {
        Parameters = {
          FunctionName = try(aws_lambda_function.september["control"].arn, null)
          Payload = {
            action        = "prepare"
            stage         = stage
            "execution.$" = "$$.Execution.Name"
            "context.$"   = "$"
          }
        }
        ResultPath = "$.${stage}"
        Next       = "Decide-${stage}"
      })
      "Decide-${stage}" = {
        Type = "Choice"
        Choices = [
          { Variable = "$.${stage}.value.status", StringEquals = "waiting", Next = "Wait-${stage}" },
          { Variable = "$.${stage}.value.status", StringEquals = "committed", Next = next == "catalog" ? "VerifyCatalog" : "Prepare-${next}" },
          { Variable = "$.${stage}.value.status", StringEquals = "ready", Next = "Start-${stage}" },
        ]
        Default = "InterventionRequired"
      }
      "Wait-${stage}" = { Type = "Wait", Seconds = 30, Next = "Prepare-${stage}" }
      "Start-${stage}" = {
        Type           = "Task"
        Resource       = "arn:aws:states:::aws-sdk:glue:startJobRun"
        TimeoutSeconds = 60
        Parameters = {
          JobName       = local.september_jobs[stage]
          "Arguments.$" = "$.${stage}.value.arguments"
        }
        ResultSelector = { "id.$" = "$.JobRunId" }
        ResultPath     = "$.job"
        Next           = "WaitJob-${stage}"
        Catch          = [{ ErrorEquals = ["States.ALL"], ResultPath = null, Next = "Verify-${stage}" }]
      }
      "WaitJob-${stage}" = { Type = "Wait", Seconds = 30, Next = "Poll-${stage}" }
      "Poll-${stage}" = merge(local.september_coordinator_task, {
        Parameters = {
          FunctionName = try(aws_lambda_function.september["control"].arn, null)
          Payload = {
            action        = "poll"
            stage         = stage
            "execution.$" = "$$.Execution.Name"
            "context.$"   = "$"
          }
        }
        ResultPath = "$.poll"
        Next       = "JobTerminal-${stage}"
      })
      "JobTerminal-${stage}" = {
        Type = "Choice"
        Choices = [
          { Variable = "$.poll.value.status", StringEquals = "waiting", Next = "WaitJob-${stage}" },
          { Variable = "$.poll.value.status", StringEquals = "terminal", Next = "Verify-${stage}" },
        ]
        Default = "InterventionRequired"
      }
      "Verify-${stage}" = merge(local.september_coordinator_task, {
        Parameters = {
          FunctionName = try(aws_lambda_function.september["control"].arn, null)
          Payload = {
            action        = "verify"
            stage         = stage
            "execution.$" = "$$.Execution.Name"
            "context.$"   = "$"
          }
        }
        ResultPath = "$.${stage}"
        Next       = next == "catalog" ? "VerifyCatalog" : "Prepare-${next}"
      })
    }
  ]
  september_definition = {
    StartAt        = "PublishLanding"
    TimeoutSeconds = 10800
    States = merge({
      PublishLanding = {
        Type           = "Task"
        Resource       = local.september_lambda_task
        TimeoutSeconds = 900
        Parameters = {
          FunctionName = try(aws_lambda_function.september["landing"].arn, null)
          Payload = {
            "execution.$" = "$$.Execution.Name"
            "request.$"   = "$"
          }
        }
        OutputPath = "$.Payload"
        Catch      = local.september_lambda_failure
        Next       = "Prepare-bronze"
      }
      VerifyCatalog = merge(local.september_coordinator_task, {
        Parameters = {
          FunctionName = try(aws_lambda_function.september["control"].arn, null)
          Payload = {
            action        = "final"
            stage         = "final"
            "execution.$" = "$$.Execution.Name"
            "context.$"   = "$"
          }
        }
        ResultPath = "$.catalog"
        Next       = "DecideCatalog"
      })
      DecideCatalog = {
        Type = "Choice"
        Choices = [
          { Variable = "$.catalog.value.status", StringEquals = "waiting", Next = "WaitCatalog" },
          { Variable = "$.catalog.value.status", StringEquals = "complete", Next = "PublicationComplete" },
        ]
        Default = "InterventionRequired"
      }
      WaitCatalog = { Type = "Wait", Seconds = 30, Next = "VerifyCatalog" }
      PublicationComplete = {
        Type       = "Pass"
        OutputPath = "$.catalog.value"
        End        = true
      }
      InterventionRequired = {
        Type  = "Fail"
        Error = "SeptemberInterventionRequired"
        Cause = "Inspect committed controls and the failed stage before any authorized recovery."
      }
    }, local.september_stage_states...)
  }
}
