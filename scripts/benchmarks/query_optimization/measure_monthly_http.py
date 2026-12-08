"""Measure loopback HTTP against the real handler and synthetic warehouse."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter
from urllib.parse import urlencode
from urllib.request import urlopen

SCOPE = {
    "global": {},
    "complete_months": {"startDate": "2025-04-01", "endDate": "2026-05-31"},
    "partial_month": {"startDate": "2025-01-02", "endDate": "2025-01-20"},
}
ENDPOINTS = ("products", "payments")
ORIGIN = "http://127.0.0.1:8015"


def request(endpoint, filters, barrier=None):
    if barrier:
        barrier.wait(timeout=10)
    started = perf_counter()
    with urlopen(ORIGIN + "/sales/" + endpoint + "?" + urlencode(filters)) as response:
        payload = response.read()
        elapsed = 1000 * (perf_counter() - started)
        decoded = json.loads(payload)
        assert response.status == 200 and isinstance(decoded["summary"], dict)
        return {
            "endpoint": endpoint,
            "http_ms": round(elapsed, 2),
            "bytes": len(payload),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=("015", "016"))
    args = parser.parse_args()
    for scope, filters in SCOPE.items():
        for run in range(1, 4):
            for endpoint in ENDPOINTS:
                print(
                    json.dumps(
                        {
                            "version": args.version,
                            "scope": scope,
                            "run": run,
                            "mode": "individual",
                            **request(endpoint, filters),
                        }
                    ),
                    flush=True,
                )
            barrier = Barrier(len(ENDPOINTS))
            with ThreadPoolExecutor(len(ENDPOINTS)) as pool:
                pair = [
                    pool.submit(request, endpoint, filters, barrier)
                    for endpoint in ENDPOINTS
                ]
                for future in pair:
                    print(
                        json.dumps(
                            {
                                "version": args.version,
                                "scope": scope,
                                "run": run,
                                "mode": "concurrent",
                                **future.result(),
                            }
                        ),
                        flush=True,
                    )


if __name__ == "__main__":
    main()
