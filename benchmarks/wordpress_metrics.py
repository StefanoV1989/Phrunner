#!/usr/bin/env python3
"""Same-host WordPress timing and full service-stack accounting.

The caller launches and qualifies one arm at a time. Point each role at the
dedicated cgroup v2 scopes for that arm, never at the host or load generator.
The database is reported separately and in the combined total.
"""
from pathlib import Path
from statistics import median
from threading import Event, Thread
from urllib.parse import urlsplit
import re
import subprocess
import tempfile
import time

MIB = 1024 * 1024
LUA = r"""
local threads, status, marker, route = {}, nil, nil, nil
function setup(t) table.insert(threads,t) end
function init(args)
    status=tonumber(args[1])
    marker=args[2]
    route=args[3]
    checked=0
    bad=0
end
function response(code, headers, body)
    checked=checked+1
    local marked=false
    if route~="unchecked" then
        for key,_ in pairs(headers) do
            if string.lower(key)=="x-tensekai-boot" then marked=true; break end
        end
    end
    if code~=status or not string.find(body,marker,1,true) or
        (route~="unchecked" and marked~=(route=="isekai")) then bad=bad+1 end
end
function done(summary,latency,requests)
    local checked,bad=0,0
    for _,t in ipairs(threads) do
        checked=checked+(t:get("checked") or 0)
        bad=bad+(t:get("bad") or 0)
    end
    local e=summary.errors
    io.write(string.format("WP_METRIC %d %d %d %d %.0f %.0f %.0f %d\n",
        summary.requests,checked,bad,summary.duration,latency:percentile(50),
        latency:percentile(95),latency:percentile(99),
        e.connect+e.read+e.write+e.timeout))
end
"""
METRIC = re.compile(r"(?m)^WP_METRIC (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$")


def counters(group):
    cpu = dict(row.split() for row in (group / "cpu.stat").read_text().splitlines())
    return int(cpu["usage_usec"]), int((group / "memory.current").read_text())


def docker_cgroup(container, *, cgroot=Path("/sys/fs/cgroup"), proc=Path("/proc"),
                  inspect=subprocess.check_output):
    """Resolve exactly one live container's host cgroup, never its parent.

    Use a local Docker daemon on the measurement host. Reject a container that
    restarts during discovery, a root-only scope, or a non-cgroup-v2 runner.
    """
    def identity():
        row = inspect(["docker", "inspect", "--type", "container", "--format",
                       "{{.Id}} {{.State.Pid}} {{.State.Running}}", "--", container],
                      text=True).strip().split()
        if (len(row) != 3 or not re.fullmatch(r"[a-f0-9]{64}", row[0])
                or not row[1].isdigit() or int(row[1]) <= 1 or row[2] != "true"):
            raise ValueError(f"benchmark container is not running locally: {container}")
        return row[0], row[1]

    cid, pid = identity()
    membership = Path(proc, pid, "cgroup")
    rows = membership.read_text().splitlines()
    if len(rows) != 1 or not rows[0].startswith("0::/"):
        raise ValueError("benchmark requires unified cgroup v2")
    parts = rows[0][4:].split("/")
    if (not parts or any(p in ("", ".", "..") for p in parts)
            or parts[-1] not in (cid, f"docker-{cid}.scope")):
        raise ValueError(f"no dedicated Docker cgroup for {container}")
    root = Path(cgroot).resolve(strict=True)
    group = root.joinpath(*parts).resolve(strict=True)
    if root not in group.parents:
        raise ValueError("container cgroup is outside the measurement root")
    if pid not in (group / "cgroup.procs").read_text().split():
        raise ValueError(f"container process is not in its measurement scope: {container}")
    counters(group)
    if identity() != (cid, pid) or membership.read_text().splitlines() != rows:
        raise ValueError(f"container changed during measurement setup: {container}")
    return group


def parse_wrk(raw, *, report_socket_errors=False):
    m = METRIC.search(raw)
    if not m:
        raise ValueError("wrk did not emit a complete measurement")
    requests, checked, bad, duration, p50, p95, p99, socket_errors = map(int, m.groups())
    # Body/status/routing violations remain fatal. Transport failures may be
    # reported as a degraded measurement rather than erasing valid responses.
    if not requests or checked != requests or bad or (socket_errors and not report_socket_errors) or not duration:
        raise ValueError(f"invalid HTTP sample: {requests=} {checked=} {bad=} {socket_errors=}")
    return {
        "requests": requests, "rps": requests * 1_000_000 / duration,
        "p50_ms": p50 / 1000, "p95_ms": p95 / 1000, "p99_ms": p99 / 1000,
        "response_errors": bad, "socket_errors": socket_errors,
    }


def summarize(snapshots, requests):
    if len(snapshots) < 3:
        raise ValueError("insufficient resource observations")
    start, end = snapshots[0], snapshots[-1]
    duration_us = (end[0] - start[0]) / 1000
    if duration_us <= 0:
        raise ValueError("invalid measurement duration")
    result = {}
    for role in ("runtime", "database", "total"):
        data = [sample[1][role] for sample in snapshots]
        if any(left[0] > right[0] for left, right in zip(data, data[1:])):
            raise ValueError(f"CPU counter went backwards for {role}")
        cpu = data[-1][0] - data[0][0]
        memory = [x[1] for x in data]
        result[role] = {
            "cpu_pct_one_core": 100 * cpu / duration_us,
            "cpu_us_per_response": cpu / requests,
            "ram_mib_median": median(memory) / MIB,
            "ram_mib_sampled_peak": max(memory) / MIB,
        }
    return result


def run_http_sample(*, url, host, marker, status, clients, seconds,
                    load_cpus, runtime_groups, db_group, raw_log, expected_route="unchecked",
                    report_socket_errors=False):
    """Check every body/status while sampling all server and database cgroups."""
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "::1") or parsed.username:
        raise ValueError("the load target must be a disposable loopback listener")
    if expected_route not in ("unchecked", "classic", "isekai"):
        raise ValueError("invalid measured route")
    if not runtime_groups or not marker or seconds < 2 or clients < 1:
        raise ValueError("invalid WordPress sample settings")
    groups = [Path(p).resolve(strict=True) for p in (*runtime_groups, db_group)]
    if any(a == b or a in b.parents or b in a.parents
           for i, a in enumerate(groups) for b in groups[i + 1:]):
        raise ValueError("resource scopes overlap")
    snapshots, errors, stop = [], [], Event()

    def snapshot():
        values = [counters(g) for g in groups]
        rt_cpu, rt_ram = (sum(v[i] for v in values[:-1]) for i in (0, 1))
        db_cpu, db_ram = values[-1]
        return time.monotonic_ns(), {
            "runtime": (rt_cpu, rt_ram), "database": (db_cpu, db_ram),
            "total": (rt_cpu + db_cpu, rt_ram + db_ram),
        }

    def sample():
        while not stop.wait(.20):
            try:
                snapshots.append(snapshot())
            except (OSError, ValueError, KeyError) as exc:
                errors.append(exc)
                return

    with tempfile.TemporaryDirectory(prefix="tensekai-wp-timing-") as scratch:
        script = Path(scratch, "check.lua")
        script.write_text(LUA)
        # wrk divides connections equally among threads, dropping the remainder.
        threads = max(n for n in range(1, min(clients,4,len(load_cpus.split(",")))+1) if clients%n==0)
        cmd = ["taskset","-c",load_cpus,"wrk","-t",str(threads),"-c",str(clients),
               "-d",f"{seconds}s","--timeout","65s","--latency","-H",f"Host: {host}",
               "-s",str(script),url,"--",str(status),marker,expected_route]
        snapshots.append(snapshot())
        monitor = Thread(target=sample, daemon=True)
        monitor.start()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=seconds+25)
            Path(raw_log).write_text(proc.stdout + proc.stderr)
            proc.check_returncode()
        finally:
            stop.set()
            monitor.join()
        snapshots.append(snapshot())
    if errors:
        raise RuntimeError(f"resource observation failed: {errors[0]}")
    row = parse_wrk(proc.stdout, report_socket_errors=report_socket_errors)
    row["resources"] = summarize(snapshots,row["requests"])
    row["resource_samples"] = len(snapshots)
    return row
