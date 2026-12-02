import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INFRA = ROOT / "infrastructure"


def test_customer_hmac_metadata_only():
    secrets = (INFRA / "modules/security/secrets.tf").read_text()

    secret = secrets.split(
        'resource "aws_secretsmanager_secret" "customer_hmac" {',
        1,
    )[1].split("\n}", 1)[0]

    assert (
        'name        = "${var.project_name}/${var.environment}/customer-hmac"' in secret
    )
    assert "recovery_window_in_days = 7" in secret

    for path in INFRA.rglob("*.tf"):
        if ".terraform" in path.parts:
            continue

        source = path.read_text()

        assert not re.search(
            r'resource\s+"aws_secretsmanager_secret_version"',
            source,
        ), path

        assert not re.search(
            r'resource\s+"aws_secretsmanager_secret_rotation"',
            source,
        ), path


def test_customer_hmac_outputs():
    outputs = (INFRA / "modules/security/outputs.tf").read_text()

    root_outputs = (INFRA / "outputs.tf").read_text()

    assert "value       = aws_secretsmanager_secret.customer_hmac.arn" in outputs

    assert "value       = module.security.customer_hmac_secret_arn" in root_outputs


def test_existing_roles_do_not_reference_hmac():
    paths = [
        INFRA / "modules/security/iam.tf",
        INFRA / "modules/security/bronze-incremental.tf",
        INFRA / "backend-lambda.tf",
        INFRA / "modules/lambda/iam.tf",
        INFRA / "emrfs-diagnostic.tf",
    ]

    for path in paths:
        source = path.read_text()

        assert "customer_hmac_secret_arn" not in source, path
        assert "customer-hmac" not in source, path
