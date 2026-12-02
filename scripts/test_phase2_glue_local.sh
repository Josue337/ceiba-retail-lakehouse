#!/usr/bin/env bash
# Run the synthetic integration with no Docker networking or production access.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
test_root=$(mktemp -d /tmp/ceiba-phase2-it.XXXXXX)
install -d -m 0777 "$test_root/socket" "$test_root/evidence"
test_container="ceiba-phase2-$(basename "$test_root")"
glue_image=public.ecr.aws/glue/aws-glue-libs:5
docker_local=(sudo -n docker)

echo "Evidence directory: $test_root"
"${docker_local[@]}" image inspect "$glue_image" --format '{{.Id}}'
pg_image=$("${docker_local[@]}" inspect ceiba-dw-test --format '{{.Image}}')
"${docker_local[@]}" run -d --pull=never --network=none --name "$test_container" \
  -e POSTGRES_USER=ceiba_admin -e POSTGRES_HOST_AUTH_METHOD=trust \
  -v "$test_root/socket:/ceiba-test-socket" "$pg_image" \
  -c listen_addresses= -c unix_socket_directories=/var/run/postgresql,/ceiba-test-socket

stop_test_database() {
  "${docker_local[@]}" stop "$test_container" > /dev/null || true
}
trap stop_test_database EXIT

ready=false
for attempt in {1..40}; do
  if "${docker_local[@]}" exec "$test_container" pg_isready \
    -h /ceiba-test-socket -U ceiba_admin -d postgres -q; then
    # The image also starts a temporary instance while initializing. Wait for
    # the final, PID 1 postgres before creating the test role.
    if "${docker_local[@]}" exec "$test_container" sh -c \
      'test "$(cat /proc/1/comm)" = postgres'; then
      ready=true
      break
    fi
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  echo "Synthetic PostgreSQL did not become ready: $test_container" >&2
  exit 1
fi
"${docker_local[@]}" exec "$test_container" psql -X -v ON_ERROR_STOP=1 \
  -h /ceiba-test-socket -U ceiba_admin -d postgres -c 'CREATE ROLE ceiba_api' -c 'CREATE ROLE ceiba_etl'

"${docker_local[@]}" run --rm --pull=never --network=none --memory=5g --cpus=4 \
  -e TZ=UTC -e SPARK_LOCAL_IP=127.0.0.1 \
  -e 'CEIBA_TEST_POSTGRES_DSN=host=/ceiba-test-socket dbname=postgres user=ceiba_admin' \
  -v "$PWD:/workspace:ro" -v "$test_root/socket:/ceiba-test-socket" \
  -v "$test_root/evidence:/ceiba-evidence" \
  -w /tmp --entrypoint bash "$glue_image" -ec '
    export PYTHONPATH="/workspace:/workspace/.venv/lib/python3.11/site-packages${PYTHONPATH:+:$PYTHONPATH}"
    python3 -c "import psycopg, pyspark"
    python3 -m pytest -c /workspace/pyproject.toml -p no:cacheprovider \
      --basetemp=/ceiba-evidence/pytest --junitxml=/ceiba-evidence/junit.xml \
      --with-integration -q /workspace/tests/integration/test_phase2_local.py
  ' 2>&1 | tee "$test_root/evidence/run.log"
