"""Read-only publication gates for the September Standard workflow."""

import base64
import gzip
import json
import time
from os import environ

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from orchestration.landing import (
    CLIENT,
    MAX_GATE_BYTES,
    exact,
    gate_document,
    gate_path,
)
from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.bronze.incremental_reader import LandingReference
from pipelines.common.control_store import ControlStore
from pipelines.common.glue_runtime import RuntimeConfig
from pipelines.common.publication_identity import (
    build_identity,
    publication_fingerprint,
)
from pipelines.gold.distributed_execution import read_silver
from pipelines.gold.invoker import verify_invocation
from pipelines.gold.loader import WAREHOUSE_MODEL_VERSION
from pipelines.gold.materialization import PHYSICAL_VERSION, verify_physical
from pipelines.gold.publication_manifest import read_gold
from pipelines.ingestion.september_contract import SEPTEMBER
from pipelines.silver.bronze_reader import read_bronze_publication
from pipelines.silver.execution import read_current
from pipelines.silver.input_contract import validate_silver_input
from pipelines.silver.input_loader import read_reference
from pipelines.silver.invoker import require_empty_quarantine, verify_approval
from pipelines.silver.s3_outputs import inventory_objects
from scripts.catalog_silver_gold_athena import build_plan, verify_catalog, verify_seals

REF_FIELDS = "manifest_key manifest_version_id manifest_sha256"
STAGES = ("bronze", "silver", "gold")


def workflow_config(encoded):
    return json.loads(gzip.decompress(base64.b64decode(encoded)))


def reference(item):
    return {field: item[field] for field in REF_FIELDS.split()}


def approval_args(doc):
    ref = exact(doc, "version_id sha256")
    validate_version_id(ref["version_id"])
    return {
        "approval_version_id": ref["version_id"],
        "approval_sha256": ref["sha256"],
    }


def silver_input(settings, context):
    return validate_silver_input(
        {
            "schema_version": "2.0.0",
            "stage": "silver-input",
            "sources": {
                **settings["previous_sources"],
                "03": context["bronze"]["value"]["reference"],
            },
            "quarantine_authorization": settings["quarantine"],
            "september_approval_sha256": context["authorization_sha256"],
        }
    )


def runtime(settings, stage, ref):
    binding = settings[stage]
    return RuntimeConfig(
        stage,
        binding["job"],
        settings["bucket"],
        settings["owner"],
        binding["execution"],
        binding["table"],
        **exact(ref, REF_FIELDS),
        artifact_revision=binding["revision"],
    )


class Verifier:
    def __init__(self, s3, glue, ddb, bronze_table, cfg, *, clock=time.time):
        self.s3, self.glue, self.bronze_table = s3, glue, bronze_table
        self.cfg, self.clock = cfg, clock
        self.bucket = {"Bucket": cfg["bucket"], "ExpectedBucketOwner": cfg["owner"]}
        self.stores = {
            stage: ControlStore(ddb, cfg[stage]["table"], stage=stage)
            for stage in ("silver", "gold")
        }

    def gate(self, execution, stage, fields):
        key = gate_path(execution, stage)
        listing = self.s3.list_objects_v2(**self.bucket, Prefix=key, MaxKeys=1)
        if not any(obj["Key"] == key for obj in listing.get("Contents", [])):
            return None
        response = self.s3.get_object(**self.bucket, Key=key)
        with response["Body"] as stream:
            validate_version_id(response.get("VersionId"))
            size = response["ContentLength"]
            if (
                response.get("ServerSideEncryption") != "AES256"
                or not 0 < size <= MAX_GATE_BYTES
            ):
                raise ValueError("Invalid workflow gate object")
            raw = stream.read(MAX_GATE_BYTES + 1)
        if len(raw) != size:
            raise ValueError("Incomplete workflow gate object")
        return gate_document(
            raw, execution, self.cfg["revision"], stage, fields, now=self.clock()
        )

    def bronze(self, context):
        item = self.bronze_table.get_item(
            Key={"batch_id": SEPTEMBER, "stage": "bronze"}, ConsistentRead=True
        ).get("Item")
        if item is None or item["status"] == "FAILED_RETRYABLE":
            return None
        landing = context["landing"]
        if item["batch_sha256"] != context["batch_sha256"] or any(
            item[f"landing_{field}"] != value for field, value in landing.items()
        ):
            raise ValueError("Bronze control differs from authorized Landing")
        if item["status"] == "IN_PROGRESS":
            return {"status": "waiting"} if item["lease_until"] > self.clock() else None
        if item["status"] != "PUBLISHED":
            raise ValueError("Bronze publication requires operator intervention")
        ref = reference(item)
        result = read_bronze_publication(
            self.s3,
            self.bronze_table,
            SEPTEMBER,
            self.cfg["bucket"],
            self.cfg["owner"],
            ref,
            september_approval_sha256=context["authorization_sha256"],
        )
        return {
            "status": "committed",
            "reference": ref,
            "rows": result["manifest"]["total_rows"],
        }

    def identity(self, stage, config):
        gold = None
        if stage == "gold":
            gold = {
                "hmac_secret_id": self.cfg["gold"]["protected"]["hmac_secret_id"],
                "hmac_secret_version_id": self.cfg["gold"]["protected"][
                    "hmac_secret_version_id"
                ],
                "timestamp_basis": "utc",
                "warehouse_model_version": WAREHOUSE_MODEL_VERSION,
            }
        return build_identity(
            config,
            expected_generation=1,
            expected_predecessor=self.cfg[stage]["predecessor"],
            gold_options=gold,
        )

    def publication(self, stage, context, config, fingerprint):
        store = self.stores[stage]
        current, _ = read_current(store)
        if (
            current["generation"] == 1
            and current["fingerprint"] == self.cfg[stage]["predecessor"]
        ):
            return None
        if current["generation"] != 2 or current["fingerprint"] != fingerprint:
            raise ValueError("Unexpected publication generation or fingerprint")
        ref = current["output_manifest"]
        if stage == "silver":
            _, body = read_silver(self.s3, config, store, ref)
            for report in body["tables"]:
                path = ref["manifest_key"].removesuffix("_published.json")
                path += f"{report['group']}/{report['table']}/"
                if inventory_objects(self.s3, config, path) != sorted(
                    report["objects"], key=lambda item: item["key"]
                ):
                    raise ValueError("Silver Parquet inventory differs")
        else:
            _, body = read_gold(self.s3, config, store, ref)
            silver = context["silver"]["value"]
            if (
                body["schema_version"] != PHYSICAL_VERSION
                or body["silver_reference"] != silver["reference"]
                or body["silver_generation"] != 2
                or body["silver_fingerprint"] != silver["fingerprint"]
            ):
                raise ValueError("Gold publication differs from verified Silver")
            verify_physical(self.s3, config, body)
        return {
            "status": "committed",
            "reference": ref,
            "generation": 2,
            "fingerprint": fingerprint,
        }

    def job_contract(self, stage):
        cfg = self.cfg[stage]
        job = self.glue.get_job(JobName=cfg["job"])["Job"]
        protected = job["NonOverridableArguments"]
        if (
            job["Command"]["ScriptLocation"] != cfg["script"]
            or protected.get("--extra-py-files") != cfg["zip"]
            or job["Timeout"] != cfg["timeout"]
            or job.get("MaxRetries", 0) != 0
            or job["ExecutionProperty"]["MaxConcurrentRuns"] != 1
            or job.get("JobRunQueuingEnabled", False)
            or any(
                protected.get(f"--{key}") != value
                for key, value in cfg["protected"].items()
            )
        ):
            raise ValueError("Glue job configuration drift")
        return protected

    def prepare(self, stage, execution, context):
        if stage == "bronze":
            published = self.bronze(context)
            if published or not context["launch_bronze"]:
                return published or {"status": "waiting"}
            landing = context["landing"]
            LandingReference(
                self.cfg["bucket"],
                SEPTEMBER,
                **landing,
                approval_sha256=context["authorization_sha256"],
            )
            args = {
                "batch-id": SEPTEMBER,
                **{field.replace("_", "-"): value for field, value in landing.items()},
                "september-approval-sha256": context["authorization_sha256"],
            }
            fingerprint = context["batch_sha256"]
            source_ref = landing
        else:
            fields = "launch approval input" if stage == "silver" else "launch approval"
            gate = self.gate(execution, stage, fields)
            if gate is None:
                return {"status": "waiting"}
            if type(gate["launch"]) is not bool:
                raise ValueError("Invalid Glue launch decision")
            source_ref = (
                gate["input"]
                if stage == "silver"
                else context["silver"]["value"]["reference"]
            )
            if stage == "silver" and source_ref["manifest_key"] != (
                f"manifests/silver-input/{source_ref['manifest_sha256']}.json"
            ):
                raise ValueError("Silver input must use its content-addressed key")
            config = runtime(self.cfg, stage, source_ref)
            identity = self.identity(stage, config)
            fingerprint = publication_fingerprint(identity)
            if stage == "silver":
                manifest = read_reference(
                    self.s3,
                    config,
                    config.manifest_key,
                    config.manifest_version_id,
                    config.manifest_sha256,
                )
                expected = silver_input(self.cfg, context)
                if manifest != expected:
                    raise ValueError("Silver input differs from verified sources")
                quarantine = expected["quarantine_authorization"]
                require_empty_quarantine(
                    read_reference(
                        self.s3,
                        config,
                        quarantine["key"],
                        quarantine["version_id"],
                        quarantine["sha256"],
                    )
                )
            published = self.publication(stage, context, config, fingerprint)
            if published or not gate["launch"]:
                return published or {"status": "waiting"}
            args = approval_args(gate["approval"])
            protected = self.cfg[stage]["protected"]
            verify = verify_approval if stage == "silver" else verify_invocation
            approved = verify(
                self.s3,
                config,
                {**protected, **args},
                config.artifact_revision,
                clock=self.clock,
            )
            if approved != (identity if stage == "silver" else (identity, None)):
                raise ValueError(
                    "Approval does not authorize this differential generation"
                )
            args.update(
                execution_id=config.execution_id,
                **{f"input_{key}": value for key, value in source_ref.items()},
            )
        arguments = {f"--{key}": value for key, value in args.items()}
        if self.job_contract(stage).keys() & arguments.keys():
            raise ValueError("Glue protected argument collision")
        return {
            "status": "ready",
            "arguments": arguments,
            "source": source_ref,
            "fingerprint": fingerprint,
        }

    def verify(self, stage, context):
        if stage == "bronze":
            result = self.bronze(context)
        else:
            plan = context[stage]["value"]
            config = runtime(self.cfg, stage, plan["source"])
            result = self.publication(stage, context, config, plan["fingerprint"])
        if result is None or result["status"] != "committed":
            raise ValueError("Glue completion without a committed publication")
        return result

    def poll(self, stage, context):
        run = self.glue.get_job_run(
            JobName=self.cfg[stage]["job"],
            RunId=context["job"]["id"],
            PredecessorsIncluded=False,
        )["JobRun"]
        if run["Id"] != context["job"]["id"]:
            raise ValueError("Unexpected Glue run")
        state = run["JobRunState"]
        if state in {"STARTING", "WAITING", "RUNNING", "STOPPING"}:
            return {"status": "waiting"}
        if state in {"SUCCEEDED", "STOPPED", "FAILED", "TIMEOUT", "ERROR", "EXPIRED"}:
            return {"status": "terminal", "glue_status": state}
        raise ValueError("Unexpected Glue run state")

    def final(self, execution, context):
        gate = self.gate(execution, "final", "silver gold receipt reconciled")
        if gate is None:
            return {"status": "waiting"}
        silver, gold = (context[stage]["value"] for stage in ("silver", "gold"))
        if (
            gate["silver"] != silver["reference"]
            or gate["gold"] != gold["reference"]
            or gate["receipt"]
            != {
                "generation": 2,
                "fingerprint": gold["fingerprint"],
                "reference": gold["reference"],
            }
        ):
            raise ValueError("Operator receipt attestation differs from verified Gold")
        config = runtime(self.cfg, "gold", silver["reference"])
        plan = build_plan(
            self.s3,
            config,
            self.stores["silver"],
            self.stores["gold"],
            silver["reference"],
            gold["reference"],
            None,
        )
        reconciled = gate["reconciled"]
        if reconciled != plan["rows"] or any(
            type(count) is not int for count in reconciled.values()
        ):
            raise ValueError("Operator counts differ from the publication")
        verify_seals(self.s3, config, plan)
        verify_catalog(self.glue, config.bucket_owner, plan)
        return {
            "status": "complete",
            "database": plan["database"],
            "generation": 2,
            "references": plan["references"],
            "silver_tables": 17,
            "gold_tables": 12,
        }


def handler(event, _context):
    try:
        exact(event, "action stage execution context")
        action, stage, run, context = (
            event["action"],
            event["stage"],
            event["execution"],
            event["context"],
        )
        if stage not in (*STAGES, "final"):
            raise ValueError("Unknown workflow stage")
        cfg = workflow_config(environ["WORKFLOW"])
        service = Verifier(
            boto3.client("s3", config=CLIENT),
            boto3.client("glue", config=CLIENT),
            boto3.client("dynamodb", config=CLIENT),
            boto3.resource("dynamodb", config=CLIENT).Table(cfg["bronze"]["table"]),
            cfg,
        )
        if action == stage == "final":
            return service.final(run, context)
        if stage in STAGES:
            if action == "prepare":
                return service.prepare(stage, run, context)
            if action == "verify":
                return service.verify(stage, context)
            if action == "poll":
                return service.poll(stage, context)
        raise ValueError("Unknown workflow action")
    except (ValueError, KeyError, TypeError, BotoCoreError, ClientError):
        raise RuntimeError("September workflow verification failed") from None
