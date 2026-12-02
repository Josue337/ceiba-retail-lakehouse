"""Check a reviewed Silver Terraform plan and simulate its identity policies."""

import argparse
import json
import sys
from collections import defaultdict

import boto3
from silver_release_ops import (
    ARTIFACTS,
    BRONZE,
    INVENTORY_KEY,
    JOB,
    LEGACY_REVISION,
    REGION,
    REVISION,
    SILVER,
    artifact_key,
    event_prefix,
    require,
    require_candidate_revision,
)

INLINE = 'aws_iam_role_policy.silver_gold["silver"]'
INPUTS = 'aws_iam_policy.silver_input["silver"]'
BUCKET_POLICY = "module.storage.aws_s3_bucket_policy.lakehouse"
GLUE_JOB = 'module.glue.aws_glue_job.phase2["silver"]'
LEGACY_SDK = "ceiba_silver_sdk.gluewheels.zip"
ALLOWED_CHANGES = {
    INLINE: ["create"],
    INPUTS: ["create"],
    'aws_iam_role.silver_gold["silver"]': ["create"],
    'aws_cloudwatch_log_group.silver_gold["silver/error"]': ["create"],
    'aws_cloudwatch_log_group.silver_gold["silver/output"]': ["create"],
    'aws_iam_role_policy_attachment.silver_input["silver"]': ["create"],
    GLUE_JOB: ["create"],
}
OPERATORS = ("publisher", "approver", "invoker")
OPERATOR_CHANGES = {
    BUCKET_POLICY: ["update"],
    **{
        f'aws_iam_{resource}.silver_operator["{role}"]': ["create"]
        for role in OPERATORS
        for resource in ("role", "role_policy")
    },
}


def review_plan(plan, allowed_changes):
    changes = {}
    for resource in plan["resource_changes"]:
        if resource["mode"] != "managed":
            continue
        address = resource["address"]
        change = resource["change"]
        if change["actions"] == ["no-op"]:
            continue
        require(
            allowed_changes.get(address) == change["actions"],
            f"Unexpected Terraform change: {address} {change['actions']}",
        )
        changes[address] = change["after"]

    require(set(changes) == set(allowed_changes), "Incomplete Silver plan")
    return changes


def statement_map(policy):
    document = json.loads(policy)
    statements = document.pop("Statement")
    return document, {entry["Sid"]: entry for entry in statements}


def review_policy(change, update_paths, *, additions=None):
    before, old = statement_map(change["before"]["policy"])
    after, new = statement_map(change["after"]["policy"])
    for sid, expected in (additions or {}).items():
        require(new.pop(sid, None) == expected, f"Unexpected event log IAM: {sid}")
    require(before == after and old.keys() == new.keys(), "Unexpected policy structure")
    for sid, previous in old.items():
        planned = new[sid]
        require(
            {k: v for k, v in previous.items() if k != "Resource"}
            == {k: v for k, v in planned.items() if k != "Resource"},
            f"Unexpected policy controls for {sid}",
        )
        previous_paths = previous["Resource"]
        planned_paths = planned["Resource"]
        if isinstance(previous_paths, str):
            previous_paths = [previous_paths]
        if isinstance(planned_paths, str):
            planned_paths = [planned_paths]
        require(
            set(planned_paths) == update_paths(sid, set(previous_paths)),
            f"Unexpected policy resource scope for {sid}",
        )


def review_recovery(plan, phase, owner):
    operators = {f'aws_iam_role_policy.silver_operator["{role}"]' for role in OPERATORS}
    addresses = (
        operators | {BUCKET_POLICY}
        if phase == "protect"
        else {INLINE, INPUTS, GLUE_JOB}
    )
    review_plan(plan, dict.fromkeys(addresses, ["update"]))
    changes = {
        resource["address"]: resource["change"]
        for resource in plan["resource_changes"]
        if resource["address"] in addresses
    }
    bucket = f"arn:aws:s3:::{JOB.removesuffix('-silver')}-{owner}"
    legacy_sdk_arn = f"{bucket}/artifacts/silver/{LEGACY_REVISION}/{LEGACY_SDK}"

    def use_corrected_revision(sid, paths):
        return {
            path.replace(LEGACY_REVISION, REVISION) for path in paths - {legacy_sdk_arn}
        }

    if phase == "protect":
        additions = {
            f"{bucket}/{key}"
            for key in (
                *(artifact_key(name) for name in ARTIFACTS),
                f"manifests/authorizations/silver-empty-{REVISION}.json",
            )
        }
        guarded = {
            "RequireSilverCreateOnly",
            "RestrictSilverInputWriter",
            "ProtectSilverReferencesFromDeletion",
        }

        def protect_both(sid, paths):
            return paths | additions if sid in guarded else paths

        review_policy(changes[BUCKET_POLICY], protect_both)
        for address in operators:
            review_policy(changes[address], use_corrected_revision)
    else:
        for address in (INLINE, INPUTS):
            review_policy(changes[address], use_corrected_revision)
        before = changes[GLUE_JOB]["before"]
        after = changes[GLUE_JOB]["after"]
        arguments = before["non_overridable_arguments"]
        installer = {"--additional-python-modules", "--python-modules-installer-option"}
        require(installer <= arguments.keys(), "Expected the legacy SDK installer")
        expected = {
            key: value.replace(LEGACY_REVISION, REVISION)
            for key, value in arguments.items()
            if key not in installer
        }
        command = before["command"][0]
        require(
            after["non_overridable_arguments"] == expected
            and after["command"]
            == [{**command, "script_location": expected["--scriptLocation"]}]
            and {
                k: v
                for k, v in before.items()
                if k not in {"command", "non_overridable_arguments"}
            }
            == {
                k: v
                for k, v in after.items()
                if k not in {"command", "non_overridable_arguments"}
            },
            "Unexpected Glue configuration changes",
        )
    print(f"Silver recovery {phase}: {len(addresses)} in-place updates verified")


def review_timeout_recovery(plan, phase, owner, revision):
    operators = {f'aws_iam_role_policy.silver_operator["{role}"]' for role in OPERATORS}
    addresses = (
        operators | {BUCKET_POLICY}
        if phase == "protect"
        else {INLINE, INPUTS, GLUE_JOB}
    )
    review_plan(plan, dict.fromkeys(addresses, ["update"]))
    changes = {
        resource["address"]: resource["change"]
        for resource in plan["resource_changes"]
        if resource["address"] in addresses
    }
    bucket = f"{JOB.removesuffix('-silver')}-{owner}"
    arn = f"arn:aws:s3:::{bucket}"

    def replace_revision(sid, paths):
        return {path.replace(REVISION, revision) for path in paths}

    if phase == "protect":
        guarded = {
            "RequireSilverCreateOnly",
            "RestrictSilverInputWriter",
            "ProtectSilverReferencesFromDeletion",
        }
        new_paths = {f"{arn}/{artifact_key(name, revision)}" for name in ARTIFACTS} | {
            f"{arn}/manifests/authorizations/silver-empty-{revision}.json"
        }

        def extend_protection(sid, paths):
            return paths | new_paths if sid in guarded else paths

        review_policy(changes[BUCKET_POLICY], extend_protection)
        for address in operators:
            review_policy(changes[address], replace_revision)
    else:
        prefix = event_prefix(revision)
        review_policy(
            changes[INLINE],
            replace_revision,
            additions={
                "ListSilverSparkEvents": {
                    "Sid": "ListSilverSparkEvents",
                    "Effect": "Allow",
                    "Action": "s3:ListBucket",
                    "Resource": arn,
                    "Condition": {
                        "StringLike": {"s3:prefix": [prefix.rstrip("/"), f"{prefix}*"]}
                    },
                },
                "WriteSilverSparkEvents": {
                    "Sid": "WriteSilverSparkEvents",
                    "Effect": "Allow",
                    "Action": [
                        "s3:PutObject",
                        "s3:GetObject",
                        "s3:AbortMultipartUpload",
                    ],
                    "Resource": f"{arn}/{prefix}*",
                },
            },
        )
        review_policy(changes[INPUTS], replace_revision)
        before, after = changes[GLUE_JOB]["before"], changes[GLUE_JOB]["after"]
        args = before["non_overridable_arguments"]
        require(
            args.get("--artifact_revision") == REVISION
            and "--additional-python-modules" not in args
            and "--python-modules-installer-option" not in args,
            "Expected the deployed native-SDK bootstrap revision",
        )
        new_args = {
            key: value.replace(REVISION, revision) for key, value in args.items()
        }
        new_args["--enable-spark-ui"] = "true"
        new_args["--spark-event-logs-path"] = f"s3://{bucket}/{prefix}"
        require(
            after
            == {
                **before,
                "non_overridable_arguments": new_args,
                "number_of_workers": 4,
                "timeout": 30,
                "command": [
                    {
                        **before["command"][0],
                        "script_location": new_args["--scriptLocation"],
                    }
                ],
            },
            "Unexpected Glue recovery configuration",
        )
    print(
        f"Silver timeout recovery {phase}: {len(addresses)} in-place updates verified"
    )


def operator_policies(plan, owner):
    changes = review_plan(plan, OPERATOR_CHANGES)
    guard = json.loads(changes[BUCKET_POLICY]["policy"])
    require(
        {s["Sid"] for s in guard["Statement"]}
        == {
            "DenyInsecureTransport",
            "RequireSilverCreateOnly",
            "RestrictSilverInputWriter",
            "RestrictSilverApprovalWriter",
            "RestrictSilverWorkWriter",
            "ProtectSilverReferencesFromDeletion",
        },
        "Unexpected Silver bucket policy",
    )
    for statement in guard["Statement"]:
        require(
            statement["Effect"] == "Deny" and statement.pop("Principal") == "*",
            "Expected a deny-only bucket statement for all principals",
        )
    trust_arn = f"arn:aws:iam::{owner}:role/managed/AccountFullAccessRole"
    for role in OPERATORS:
        attrs = changes[f'aws_iam_role.silver_operator["{role}"]']
        require(
            attrs["name"] == f"{JOB}-{role}"
            and attrs["max_session_duration"] == 3600
            and json.loads(attrs["assume_role_policy"])["Statement"]
            == [
                {
                    "Effect": "Allow",
                    "Action": "sts:AssumeRole",
                    "Principal": {"AWS": trust_arn},
                }
            ],
            f"Unexpected trust for {role}",
        )
    return (
        {
            role: changes[f'aws_iam_role_policy.silver_operator["{role}"]']["policy"]
            for role in OPERATORS
        },
        json.dumps(guard),
    )


def context(key, value, value_type="string"):
    return {
        "ContextKeyName": key,
        "ContextKeyValues": [value],
        "ContextKeyType": value_type,
    }


def leading(value):
    return context("dynamodb:LeadingKeys", value, "stringList")


def operator_cases(bucket, owner, role):
    s3 = f"arn:aws:s3:::{bucket}"
    ddb = f"arn:aws:dynamodb:{REGION}:{owner}:table"
    glue = f"arn:aws:glue:{REGION}:{owner}:job"
    sample = "a" * 32
    artifact = f"{s3}/{artifact_key(ARTIFACTS[0])}"
    source_keys = [
        INVENTORY_KEY,
        f"manifests/authorizations/silver-empty-{REVISION}.json",
        f"manifests/silver-input/{'a' * 64}.json",
    ]
    approval = f"{s3}/manifests/silver-approvals/{REVISION}/{sample}.json"
    output = f"{s3}/silver/runs/execution_id={sample}/_published.json"
    create = [context("s3:if-none-match", "*")]
    read = [
        leading("ceiba-retail"),
        context("dynamodb:EnclosingOperation", "TransactGetItems"),
    ]
    return [
        ("s3:GetBucketVersioning", s3, [], True),
        ("s3:ListBucket", s3, [], False),
        ("s3:PutObject", approval, create, role == "approver"),
        ("s3:PutObject", approval, [], False),
        ("s3:GetObject", approval, [], role == "approver"),
        ("s3:GetObjectVersion", approval, [], role != "publisher"),
        ("s3:DeleteObjectVersion", approval, [], False),
        ("s3:PutObject", artifact, [], False),
        ("s3:GetObject", output, [], False),
        ("s3:GetObjectVersion", output, [], role == "invoker"),
        (
            "s3:GetObjectVersion",
            output.replace("_published.json", "part.parquet"),
            [],
            False,
        ),
        (
            "s3:GetObjectVersion",
            f"{s3}/bronze/incremental/lote=03/x.parquet",
            [],
            False,
        ),
        ("s3:PutObject", f"{s3}/artifacts/silver/other/job.py", create, False),
        ("s3:PutObject", f"{s3}/bronze/manifests/historical/other.json", create, False),
        ("s3:PutObject", approval.replace(REVISION, "other"), create, False),
        ("s3:PutObject", f"{s3}/gold/runs/test/_published.json", create, False),
        *[
            ("s3:PutObject", f"{s3}/{key}", create, role == "publisher")
            for key in [*(artifact_key(name) for name in ARTIFACTS), *source_keys]
        ],
        ("s3:GetObject", artifact, [], role != "approver"),
        ("s3:GetObjectVersion", artifact, [], role != "approver"),
        *[("s3:GetObjectVersion", f"{s3}/{key}", [], True) for key in source_keys],
        ("dynamodb:GetItem", f"{ddb}/{BRONZE}", [leading("lote_01")], True),
        ("dynamodb:GetItem", f"{ddb}/{BRONZE}", [leading("lote_02")], True),
        ("dynamodb:GetItem", f"{ddb}/{BRONZE}", [leading("lote_03")], False),
        ("dynamodb:GetItem", f"{ddb}/{BRONZE}", [], False),
        ("dynamodb:GetItem", f"{ddb}/{SILVER}", read, role != "publisher"),
        ("dynamodb:GetItem", f"{ddb}/{SILVER}", [leading("ceiba-retail")], False),
        ("dynamodb:GetItem", f"{ddb}/{SILVER}", [leading("other"), read[1]], False),
        (
            "dynamodb:GetItem",
            f"{ddb}/{JOB.removesuffix('silver')}gold-control",
            read,
            False,
        ),
        ("dynamodb:PutItem", f"{ddb}/{SILVER}", read, False),
        ("dynamodb:UpdateItem", f"{ddb}/{BRONZE}", [leading("lote_01")], False),
        *[
            (f"glue:{action}", f"{glue}/{JOB}", [], role == "invoker")
            for action in ("StartJobRun", "GetJob", "GetJobRuns", "GetJobRun")
        ],
        ("glue:StartJobRun", f"{glue}/{JOB.removesuffix('silver')}gold", [], False),
        (
            "glue:StartJobRun",
            f"{glue}/{JOB.removesuffix('silver')}bronze-incremental",
            [],
            False,
        ),
        ("glue:UpdateJob", f"{glue}/{JOB}", [], False),
        ("iam:PutRolePolicy", f"arn:aws:iam::{owner}:role/{JOB}-{role}", [], False),
        ("iam:PassRole", f"arn:aws:iam::{owner}:role/{JOB}-role", [], False),
        (
            "secretsmanager:GetSecretValue",
            f"arn:aws:secretsmanager:{REGION}:{owner}:secret:example",
            [],
            False,
        ),
    ]


def bucket_cases(bucket, owner):
    s3 = f"arn:aws:s3:::{bucket}"
    sample = "a" * 32
    artifact = f"{s3}/{artifact_key(ARTIFACTS[0])}"
    historical = f"{s3}/{INVENTORY_KEY}"
    approval = f"{s3}/manifests/silver-approvals/{REVISION}/{sample}.json"
    staging = f"{s3}/silver/_staging/execution_id={sample}/lote=01/x.parquet"
    output = f"{s3}/silver/runs/execution_id={sample}/_published.json"
    conditional = context("s3:if-none-match", "*")

    def request(action, key, role, create=None, secure="true", allowed=True):
        entries = [
            context("aws:PrincipalArn", f"arn:aws:iam::{owner}:role/{role}"),
            context("aws:SecureTransport", secure, "boolean"),
        ]
        if create:
            entries.append(create)
        return action, key, entries, allowed

    bronze = f"{JOB.removesuffix('silver')}bronze-incremental-role"
    return [
        request("s3:PutObject", artifact, f"{JOB}-publisher", conditional),
        request("s3:PutObject", historical, f"{JOB}-publisher", conditional),
        request("s3:PutObject", artifact, f"{JOB}-publisher", allowed=False),
        request(
            "s3:PutObject", artifact, f"{JOB}-publisher", conditional, "false", False
        ),
        request(
            "s3:PutObject", artifact, f"{JOB}-approver", conditional, allowed=False
        ),
        request("s3:PutObject", approval, f"{JOB}-approver", conditional),
        request(
            "s3:PutObject", approval, f"{JOB}-publisher", conditional, allowed=False
        ),
        request(
            "s3:PutObject",
            approval,
            "managed/AccountFullAccessRole",
            conditional,
            allowed=False,
        ),
        request(
            "s3:DeleteObjectVersion",
            approval,
            "managed/AccountFullAccessRole",
            allowed=False,
        ),
        request("s3:PutObject", staging, f"{JOB}-role"),
        request("s3:PutObject", staging, f"{JOB}-invoker", allowed=False),
        request("s3:PutObject", output, f"{JOB}-role", conditional),
        request("s3:PutObject", output, f"{JOB}-role", allowed=False),
        request(
            "s3:PutObject",
            f"{s3}/bronze/incremental/lote=01/runs/sample/_published.json",
            bronze,
        ),
        request(
            "s3:PutObject",
            f"{s3}/bronze/fuente=cliente/lote=historical/part.parquet",
            "existing-bronze-role",
        ),
        request(
            "s3:PutObject",
            f"{s3}/bronze/manifests/historical/other.json",
            "existing-bronze-role",
        ),
    ]


def cases(bucket, owner, inventory):
    s3 = f"arn:aws:s3:::{bucket}"
    ddb = f"arn:aws:dynamodb:{REGION}:{owner}:table"
    silver = f"{ddb}/{SILVER}"
    bronze = f"{ddb}/{BRONZE}"
    gold = f"{ddb}/ceiba-retail-lakehouse-dev-gold-control"
    sample = "a" * 32
    output = f"{s3}/silver/runs/execution_id={sample}/operational/cliente"
    staging = f"{s3}/silver/_staging/execution_id={sample}"
    approval = f"{s3}/manifests/silver-approvals"
    log = f"arn:aws:logs:{REGION}:{owner}:log-group:/aws-glue/jobs/{JOB}/error"

    read = [
        leading("ceiba-retail"),
        context("dynamodb:EnclosingOperation", "TransactGetItems"),
    ]
    write = [
        leading("ceiba-retail"),
        context("dynamodb:EnclosingOperation", "TransactWriteItems"),
    ]
    probe = [context("s3:delimiter", "/"), context("s3:max-keys", "1", "numeric")]

    return [
        ("dynamodb:GetItem", bronze, [leading("lote_01")], True),
        ("dynamodb:GetItem", bronze, [leading("lote_02")], True),
        ("dynamodb:GetItem", bronze, [leading("lote_03")], False),
        ("dynamodb:PutItem", bronze, write, False),
        ("dynamodb:GetItem", silver, read, True),
        ("dynamodb:GetItem", silver, [leading("ceiba-retail")], False),
        ("dynamodb:PutItem", silver, write, True),
        ("dynamodb:ConditionCheckItem", silver, [leading("ceiba-retail")], True),
        ("dynamodb:ConditionCheckItem", silver, [leading("other")], False),
        ("dynamodb:ConditionCheckItem", silver, [], False),
        ("dynamodb:ConditionCheckItem", gold, [leading("ceiba-retail")], False),
        ("dynamodb:PutItem", silver, [leading("ceiba-retail")], False),
        ("dynamodb:PutItem", silver, [write[1]], False),
        ("dynamodb:PutItem", gold, write, False),
        ("s3:GetBucketVersioning", s3, [], True),
        (
            "s3:GetObject",
            f"{s3}/artifacts/silver/{REVISION}/ceiba_silver_job.py",
            [],
            True,
        ),
        (
            "s3:GetObject",
            f"{s3}/artifacts/silver/{LEGACY_REVISION}/{LEGACY_SDK}",
            [],
            False,
        ),
        ("s3:GetObjectVersion", f"{s3}/{inventory}", [], True),
        ("s3:GetObject", f"{s3}/{inventory}", [], False),
        ("s3:GetObjectVersion", f"{approval}/{REVISION}/{sample}.json", [], True),
        ("s3:GetObjectVersion", f"{approval}/other/{sample}.json", [], False),
        ("s3:PutObject", f"{approval}/{REVISION}/{sample}.json", [], False),
        ("s3:GetObjectVersion", f"{s3}/landing/lote=01/cliente.json", [], False),
        (
            "s3:GetObjectVersion",
            f"{s3}/bronze/incremental/lote=03/x.parquet",
            [],
            False,
        ),
        (
            "s3:PutObject",
            f"{s3}/bronze/fuente=cliente/lote=historical/x.parquet",
            [],
            False,
        ),
        (
            "s3:PutObject",
            f"{staging}/lote=historical/fuente=cliente/x.parquet",
            [],
            True,
        ),
        ("s3:PutObject", f"{staging}/lote=03/x.parquet", [], False),
        ("s3:PutObject", f"{output}/part-00000.parquet", [], True),
        ("s3:AbortMultipartUpload", f"{output}/part-00000.parquet", [], True),
        ("s3:DeleteObject", f"{output}/part-00000.parquet", [], False),
        ("s3:DeleteObjectVersion", f"{output}/part-00000.parquet", [], False),
        ("s3:ListBucket", s3, [context("s3:prefix", "silver/_staging/"), *probe], True),
        ("s3:ListBucket", s3, [context("s3:prefix", "silver/_staging/")], False),
        ("s3:ListBucket", s3, [context("s3:prefix", "")], False),
        (
            "s3:ListBucket",
            s3,
            [context("s3:prefix", f"silver/runs/execution_id={sample}"), *probe],
            True,
        ),
        ("logs:PutLogEvents", f"{log}:log-stream:driver", [], True),
        (
            "secretsmanager:GetSecretValue",
            f"arn:aws:secretsmanager:{REGION}:{owner}:secret:ceiba-retail-lakehouse/dev/*",
            [],
            False,
        ),
    ]


def verify_cases(simulate, policies, checks, denied="implicitDeny"):
    groups = defaultdict(dict)
    for action, resource, entries, allowed in checks:
        groups[action, json.dumps(entries)][resource] = allowed
    for (action, entries), expected in groups.items():
        contexts = json.loads(entries)

        if "PolicySourceArn" in policies:
            existing = {entry["ContextKeyName"] for entry in contexts}
            principal = policies["PolicySourceArn"]
            account = principal.split(":")[4]

            defaults = [
                context("aws:SecureTransport", "true", "boolean"),
                context("aws:PrincipalArn", principal),
                context("aws:RequestedRegion", REGION),
                context("aws:PrincipalAccount", account),
            ]

            contexts.extend(
                entry for entry in defaults if entry["ContextKeyName"] not in existing
            )

        result = simulate(
            **policies,
            ActionNames=[action],
            ResourceArns=list(expected),
            ContextEntries=contexts,
        )
        evaluations = []
        for evaluation in result["EvaluationResults"]:
            require(
                evaluation["EvalActionName"] == action,
                f"Unexpected simulated action: {evaluation['EvalActionName']}",
            )
            details = evaluation.get("ResourceSpecificResults")
            if details:
                evaluations.extend(details)
            else:
                evaluations.append(evaluation)
        require(
            {evaluation["EvalResourceName"] for evaluation in evaluations}
            == set(expected)
            and len(evaluations) == len(expected),
            f"Unexpected resources in {action} simulation",
        )
        for evaluation in evaluations:
            resource = evaluation["EvalResourceName"]
            decision = (
                evaluation.get("EvalResourceDecision") or evaluation["EvalDecision"]
            )
            allowed = expected[resource]
            require(
                decision == ("allowed" if allowed else denied)
                and (not allowed or not evaluation.get("MissingContextValues")),
                f"{action} {resource}: {decision}, expected allow={allowed}",
            )


def simulate_operators(client, plan, owner, bucket):
    if plan is None:
        simulate = client.simulate_principal_policy
    else:
        simulate = client.simulate_custom_policy
        planned, guard = operator_policies(plan, owner)
    for role in OPERATORS:
        if plan is None:
            policy = {"PolicySourceArn": f"arn:aws:iam::{owner}:role/{JOB}-{role}"}
        else:
            policy = {"PolicyInputList": [planned[role]]}
        checks = operator_cases(bucket, owner, role)
        verify_cases(simulate, policy, checks)
        print(f"{role}: {len(checks)} IAM identity-policy simulations passed")
    if plan is not None:
        # Every bucket statement has a wildcard principal and only denies.
        # Supply the role ARN and apply the same deny conditions to a baseline allow.
        baseline = json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": ["s3:PutObject", "s3:DeleteObjectVersion"],
                        "Resource": f"arn:aws:s3:::{bucket}/*",
                    }
                ],
            }
        )
        checks = bucket_cases(bucket, owner)
        verify_cases(
            simulate,
            {"PolicyInputList": [baseline, guard]},
            checks,
            denied="explicitDeny",
        )
        print(f"{len(checks)} S3 bucket-condition simulations passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile")
    parser.add_argument("--owner", required=True)
    parser.add_argument("--revision")
    parser.add_argument("--operators", action="store_true")
    parser.add_argument("--deployed", action="store_true")
    parser.add_argument("--review-recovery", choices=("protect", "activate"))
    args = parser.parse_args()
    if args.review_recovery:
        require(not (args.deployed or args.operators), "Use a saved recovery plan")
        plan = json.load(sys.stdin)
        if args.revision:
            require_candidate_revision(args.revision)
            review_timeout_recovery(
                plan, args.review_recovery, args.owner, args.revision
            )
        else:
            review_recovery(plan, args.review_recovery, args.owner)
        return
    require(args.profile, "Specify the AWS profile for IAM simulation")
    plan = None if args.deployed else json.load(sys.stdin)
    bucket = f"ceiba-retail-lakehouse-dev-{args.owner}"
    client = boto3.Session(profile_name=args.profile, region_name=REGION).client("iam")
    if args.operators:
        simulate_operators(client, plan, args.owner, bucket)
        return
    if plan is None:
        simulate = client.simulate_principal_policy
        policies = {"PolicySourceArn": f"arn:aws:iam::{args.owner}:role/{JOB}-role"}
    else:
        simulate = client.simulate_custom_policy
        changes = review_plan(plan, ALLOWED_CHANGES)
        policies = {
            "PolicyInputList": [
                changes[address]["policy"] for address in (INLINE, INPUTS)
            ]
        }
    checks = cases(bucket, args.owner, INVENTORY_KEY)
    verify_cases(simulate, policies, checks)
    print(f"{len(checks)} Glue execution-role simulations passed")


if __name__ == "__main__":
    main()
