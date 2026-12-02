"""Glue 5.0 entrypoint for Gold. Official invocation remains gated."""

from pipelines.common.glue_arguments import resolve_runtime


def prepare_execution(argv, resolver=None):
    return resolve_runtime("gold", argv, resolver=resolver)


def execute(config, s3, secrets_client, connection, silver_store, control):
    """Run with services and control from a reviewed deployment invoker."""
    from pipelines.common.glue_job import run_glue
    from pipelines.gold.distributed_execution import run_gold

    return run_glue(
        config,
        lambda spark: run_gold(
            spark, s3, secrets_client, connection, config, silver_store, control
        ),
    )


def main(argv=None):
    """Fail before contacting services until the deployment contract is approved."""
    raise RuntimeError("Gold Glue execution has no approved deployment contract")


if __name__ == "__main__":
    main()
