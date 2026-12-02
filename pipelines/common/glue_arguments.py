"""Adapt AWS Glue arguments to the internal runtime contract."""

from pipelines.common.glue_runtime import (
    COMMON_ARGUMENTS,
    parse_runtime,
)

GLUE_ARGUMENTS = tuple(name.replace("-", "_") for name in COMMON_ARGUMENTS)


def resolve_runtime(stage, argv, resolver=None):
    """Resolve Glue arguments and validate runtime configuration."""
    if resolver is None:
        from awsglue.utils import getResolvedOptions

        resolver = getResolvedOptions

    resolved = resolver(
        argv,
        list(GLUE_ARGUMENTS),
    )

    internal = {name: resolved.get(name.replace("-", "_")) for name in COMMON_ARGUMENTS}

    return parse_runtime(stage, internal)
