"""Bind Silver inputs to exact Bronze publications."""

REFERENCE_FIELDS = (
    "manifest_key",
    "manifest_version_id",
    "manifest_sha256",
)


def require_publication_reference(control, expected):
    """Reject a publication different from the authorized input."""
    if not isinstance(expected, dict):
        raise ValueError("Invalid expected publication reference")

    if set(expected) != set(REFERENCE_FIELDS):
        raise ValueError("Incomplete expected publication reference")

    for field in REFERENCE_FIELDS:
        value = expected[field]

        if not isinstance(value, str) or not value:
            raise ValueError("Invalid expected publication reference")

        if control.get(field) != value:
            raise ValueError(f"Bronze publication reference mismatch: {field}")
