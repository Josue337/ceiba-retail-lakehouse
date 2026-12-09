#!/usr/bin/env bash
set -euo pipefail

container=ceiba-dw-perf
mode=${1:-duration}
duration=${2:-300}
[[ $mode == duration || $mode == until-eof ]]
[[ $duration =~ ^[1-9][0-9]*$ ]]

[[ $(docker inspect \
    --format '{{.State.Running}} {{.HostConfig.NetworkMode}}' \
    "$container") == "true none" ]]

# Bound the monitor inside Docker even if its client disappears.
status=0
docker exec -i -u postgres "$container" timeout --kill-after=2 "${duration}s" \
    bash -c '
    set -eu
    trap "exit 0" TERM INT HUP PIPE
    directory=$PGDATA/base/pgsql_tmp
    [[ -d $directory && -r $directory && -x $directory ]]
    printf "timestamp,files,bytes\n"
    while true; do
        timestamp=$(date +%s.%N)
        # PostgreSQL may delete a sort file during the directory traversal.
        values=$(
            find "$directory" -ignore_readdir_race -maxdepth 1 \
                -type f -printf "%s\n" |
            awk "{n++; total+=\$1}
                 END {printf \"%d,%.0f\", n, total}"
        )
        printf "%s,%s\n" "$timestamp" "$values"
        if [[ $1 == until-eof ]]; then
            read_status=0
            IFS= read -r -t 0.05 || read_status=$?
            [[ $read_status != 1 ]] || exit 0
        else
            sleep 0.05
        fi
    done
' monthly-temp-monitor "$mode" || status=$?
if [[ $mode == duration && $status == 124 ]]; then
    exit 0
fi
exit "$status"
