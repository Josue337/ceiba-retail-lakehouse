"""Secure retrieval of the customer pseudonymization key."""

import base64
import binascii

DEFAULT_SECRET_ID = "ceiba-retail-lakehouse/dev/customer-hmac"

KEY_LENGTH = 32


def decode_hmac_key(encoded):
    """Decode a canonical Base64 key without exposing its value."""
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Invalid HMAC secret format")

    try:
        key = base64.b64decode(
            encoded,
            validate=True,
        )
    except (ValueError, binascii.Error):
        raise ValueError("Invalid HMAC secret encoding") from None

    if len(key) != KEY_LENGTH:
        raise ValueError("Invalid HMAC key length")

    if base64.b64encode(key).decode("ascii") != encoded:
        raise ValueError("Noncanonical HMAC secret encoding")

    return key


def read_hmac_secret(
    secrets_client,
    secret_id=DEFAULT_SECRET_ID,
    *,
    version_id,
):
    """Retrieve an explicitly pinned secret version."""
    if not isinstance(version_id, str) or not version_id.strip():
        raise ValueError("HMAC secret version is required")

    response = secrets_client.get_secret_value(
        SecretId=secret_id,
        VersionId=version_id,
    )

    if response.get("VersionId") != version_id:
        raise ValueError("Unexpected HMAC secret version")

    return decode_hmac_key(response.get("SecretString"))
