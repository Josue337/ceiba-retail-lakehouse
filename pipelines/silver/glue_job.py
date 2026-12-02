"""AWS Glue 5.0 entry point for Silver."""

from pipelines.common.glue_arguments import resolve_runtime
from pipelines.silver.input_loader import load_silver_inputs


def prepare_execution(argv, s3, resolver=None):
    """Validate runtime arguments and versioned input references."""
    config = resolve_runtime(
        "silver",
        argv,
        resolver=resolver,
    )

    inputs = load_silver_inputs(s3, config)

    return config, inputs


def execute(config, s3, bronze_control, control):
    """Run with services and control from a reviewed deployment invoker."""
    from pipelines.common.glue_job import run_glue
    from pipelines.silver.distributed_execution import run_silver

    return run_glue(
        config,
        lambda spark: run_silver(spark, s3, bronze_control, config, control),
    )


def main(argv=None):
    """Keep official execution closed until its invoker and IAM are approved."""
    raise RuntimeError("Silver Glue execution has no approved deployment contract")


if __name__ == "__main__":
    main()
