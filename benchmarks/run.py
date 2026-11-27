"""Provision virtual balances, run isolated profiles, and save measured results."""

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psutil
import requests

ROOT = Path(__file__).resolve().parents[1]


def call(client, origin, path, *, method="GET", headers=None, body=None):
    response = client.request(
        method,
        origin + "/api/v1" + path,
        headers={**(headers or {}), "Idempotency-Key": uuid4().hex},
        json=body,
        timeout=40,
    )
    response.raise_for_status()
    return response.json()


def prepare(client, origin, headers, count):
    def account(name):
        return call(
            client,
            origin,
            "/accounts",
            method="POST",
            headers=headers,
            body={"name": name, "identifier": "bench-" + uuid4().hex},
        )["id"]

    def deposit(id):
        call(
            client,
            origin,
            "/deposits",
            method="POST",
            headers=headers,
            body={"account_id": id, "amount": "10000000"},
        )

    def pair(index):
        with requests.Session() as session:
            session.cookies.update(client.cookies)
            result = []
            for suffix in ("a", "b"):
                name = f"Benchmark {index} {suffix}"
                id = call(
                    session,
                    origin,
                    "/accounts",
                    method="POST",
                    headers=headers,
                    body={"name": name, "identifier": "bench-" + uuid4().hex},
                )["id"]
                call(
                    session,
                    origin,
                    "/deposits",
                    method="POST",
                    headers=headers,
                    body={"account_id": id, "amount": "10000000"},
                )
                result.append(id)
            return result

    if count == 1:
        result = [account("Hot payer"), account("Hot counterparty")]
        for id in result:
            deposit(id)
        return [result]
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(pair, range(count)))


def docker(*args):
    completed = subprocess.run(
        ["docker", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def profile(args, client, headers, users, kind, folder):
    pairs = prepare(client, args.origin, headers, users if kind == "independent" else 1)

    def diagnostics():
        return call(client, args.origin, "/system/diagnostics")

    before = diagnostics()
    prefix = folder / f"{kind}-{users}"
    env = {
        **os.environ,
        "PPE_BENCH_PAIRS": json.dumps(pairs),
        "PPE_BENCH_HEADERS": json.dumps(
            {**headers, "Cookie": "ppe_session=" + client.cookies["ppe_session"]}
        ),
        "PPE_BENCH_FINAL": str(prefix.with_suffix(".json")),
    }
    command = [
        sys.executable,
        "-m",
        "locust",
        "-f",
        str(ROOT / "benchmarks/locustfile.py"),
        "--headless",
        "--host",
        args.origin,
        "--users",
        str(users),
        "--spawn-rate",
        str(users),
        "--run-time",
        f"{args.seconds}s",
        "--stop-timeout",
        "10",
        "--csv",
        str(prefix),
        "--exit-code-on-error",
        "0",
    ]
    measurements = []
    psutil.cpu_percent()
    started = time.monotonic()
    with prefix.with_suffix(".log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                measurements.append(
                    {
                        **diagnostics(),
                        "cpu_percent": psutil.cpu_percent(),
                        "ram_bytes": psutil.virtual_memory().used,
                    }
                )
                time.sleep(0.75)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()
        if process.returncode:
            raise RuntimeError(f"Locust exited {process.returncode}. See {prefix}.log")
    elapsed = time.monotonic() - started
    after = diagnostics()
    report = call(client, args.origin, "/reconciliation/run", method="POST", headers=headers)
    final = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
    requests_count = final["requests"]
    rejected = final["business_rejections"]
    failures = final["infrastructure_failures"]
    posted = after["posted_transactions"] - before["posted_transactions"]
    result = {
        "profile": kind,
        "users": users,
        "configured_seconds": args.seconds,
        **final,
        "sample_window_seconds": round(elapsed, 2),
        "committed_transactions": posted,
        "committed_per_sample_second": round(posted / elapsed, 2),
        "infrastructure_error_rate": failures / max(requests_count, 1),
        "business_rejection_rate": rejected / max(requests_count, 1),
        "deadlocks": after["deadlocks"] - before["deadlocks"],
        "peak_sampled_connections": max(m["numbackends"] for m in measurements + [after]),
        "peak_sampled_lock_waiters": max(m["lock_waiters"] for m in measurements + [after]),
        "longest_sampled_lock_wait_seconds": max(
            m["longest_lock_wait_seconds"] for m in measurements + [after]
        ),
        "mean_sampled_host_cpu_percent": round(
            sum(m["cpu_percent"] for m in measurements) / max(len(measurements), 1), 2
        ),
        "peak_sampled_host_ram_bytes": max(
            [m["ram_bytes"] for m in measurements] or [psutil.virtual_memory().used]
        ),
        "reconciliation": report,
    }
    print(json.dumps(result), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default="http://localhost:8787")
    parser.add_argument("--users", type=int, nargs="+", default=[10, 50, 100])
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks" / "latest")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    containers = docker("compose", "ps", "-q", "backend", "postgres").splitlines()
    system = {
        "host": platform.platform(),
        "logical_cpu": psutil.cpu_count(),
        "host_ram_bytes": psutil.virtual_memory().total,
        "docker_engine": docker("info", "--format", "{{json .NCPU}} {{json .MemTotal}}"),
        "backend_instances": os.environ.get("PPE_BENCH_BACKEND_INSTANCES", "1"),
        "postgresql": docker(
            "compose",
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "ppe_owner",
            "-d",
            "ppe",
            "-Atc",
            "SELECT version(); SHOW max_connections; SHOW shared_buffers;",
        ),
    }
    with requests.Session() as client:
        session = call(
            client,
            args.origin,
            "/auth/login",
            method="POST",
            headers={"Origin": args.origin},
            body={
                "username": os.getenv("DEMO_USERNAME", "demo"),
                "password": os.environ["DEMO_PASSWORD"],
            },
        )
        headers = {"Origin": args.origin, "X-CSRF-Token": session["csrf"]}
        rows = []
        for users in args.users:
            for kind in ("independent", "hot"):
                result = profile(args, client, headers, users, kind, args.output)
                result["docker_stats_after"] = (
                    docker(
                        "stats",
                        "--no-stream",
                        "--format",
                        "{{.Name}} {{.CPUPerc}} {{.MemUsage}}",
                        *containers,
                    )
                    if containers
                    else ""
                )
                rows.append(result)
                (args.output / "results.json").write_text(
                    json.dumps({"environment": system, "profiles": rows}, indent=2),
                    encoding="utf-8",
                )
                if result["reconciliation"]["status"] != "passed":
                    raise RuntimeError(f"Reconciliation detected issues in {kind}-{users}")


if __name__ == "__main__":
    main()
