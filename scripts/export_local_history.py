"""Export only the isolated development database, never Neon or AWS."""

import argparse
import json
import subprocess
from pathlib import Path

CONTAINER = "ceiba-luis-local-pg"


def run(*args):
    return subprocess.check_output(args, text=True, encoding="utf-8").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError(
            "Export destination must not exist; original exports are immutable"
        )
    schema_path = Path(__file__).parents[1] / "pipelines/bronze/historical_schema.json"
    tables = json.loads(schema_path.read_text())
    # No published port and no network; access only with docker exec.
    network = run(
        "docker", "inspect", "--format", "{{.HostConfig.NetworkMode}}", CONTAINER
    )
    if network != "none":
        raise ValueError("Expected the isolated local container")
    run(
        "docker",
        "exec",
        "--user",
        "postgres",
        CONTAINER,
        "mkdir",
        "-p",
        "/tmp/ceiba-export",
    )
    counts = {}
    for table in sorted(tables):
        sql = (
            "SET TIME ZONE 'UTC'; "
            f"COPY retail.{table} TO '/tmp/ceiba-export/{table}.csv' "
            "WITH (FORMAT CSV, HEADER, NULL '\\N', ENCODING 'UTF8');"
        )
        run(
            "docker",
            "exec",
            CONTAINER,
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            "ceiba_local",
            "-c",
            sql,
        )
        count = run(
            "docker",
            "exec",
            CONTAINER,
            "psql",
            "-X",
            "-At",
            "-U",
            "postgres",
            "-d",
            "ceiba_local",
            "-c",
            f"SELECT count(*) FROM retail.{table}",
        )
        counts[table] = int(count)
        print(table, count, flush=True)
    args.output.mkdir(parents=True)
    run("docker", "cp", f"{CONTAINER}:/tmp/ceiba-export/.", str(args.output))
    (args.output / "_source_counts.json").write_text(
        json.dumps(counts, indent=2) + "\n"
    )
    print("Total:", sum(counts.values()))


if __name__ == "__main__":
    main()
