"""Static checks for the AWS surface added by the optional Lambda module."""

import re
from pathlib import Path

INFRA = Path(__file__).resolve().parents[2] / "infrastructure"


def test_backend_lambda_declares_only_its_private_resources():
    sources = [INFRA / "backend-lambda.tf", *(INFRA / "modules/lambda").glob("*.tf")]
    configuration = "\n".join(source.read_text() for source in sources)

    assert sorted(re.findall(r'^resource "([^"]+)"', configuration, re.M)) == [
        "aws_cloudwatch_log_group",
        "aws_iam_role",
        "aws_iam_role_policy",
        "aws_lambda_function",
    ]
    assert not re.search(r'^data\s+"', configuration, re.M)
    assert re.findall(r'^module "([^"]+)"', configuration, re.M) == ["backend_lambda"]


def test_root_passes_only_the_existing_api_secret_arn():
    root = (INFRA / "backend-lambda.tf").read_text()
    assert re.findall(r"module\.security\.[\w]+", root) == [
        "module.security.neon_dw_api_secret_arn",
    ]
