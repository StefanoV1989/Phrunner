"""Balanced matched WordPress comparison used by a managed-deploy bench driver.

A driver must supply real, exclusive arm contexts for one runner, restoring
the shared fixture before every arm. Qualification and status/body checks
run against the actual gateway; merely labeling an arm "isekai" is not proof.
"""
from dataclasses import dataclass
from pathlib import Path
from statistics import median
import json
import re

from wordpress_metrics import run_http_sample


REQUIRED = ("tensekai-classic", "tensekai-isekai", "frankenphp-classic", "nginx-fpm")
PROBES = ("home", "post", "search")


@dataclass(frozen=True)
class Workload:
    name: str
    path: str
    marker: str
    status: int = 200


def round_order(modes, count):
    """An even number of repetitions balances each arm's chronological position."""
    if count < 2 or count % 2:
        raise ValueError("require two or more paired repetitions")
    modes = tuple(modes)
    for i in range(count):
        n = (i // 2) % len(modes)
        rotated = modes[n:] + modes[:n]
        yield rotated if i % 2 == 0 else rotated[::-1]


def summaries(samples):
    grouped = {}
    for row in samples:
        key = (row["mode"], row["load"], row["concurrency"])
        grouped.setdefault(key, []).append(row)
    result = []
    for (mode, load, concurrency), rows in grouped.items():
        http = {k: median(r[k] for r in rows) for k in ("rps","p50_ms","p95_ms","p99_ms")}
        resources = {}
        for role in ("runtime", "database", "total"):
            entries = [r["resources"][role] for r in rows]
            resources[role] = {
                "cpu_pct_one_core_median": median(e["cpu_pct_one_core"] for e in entries),
                "cpu_us_per_response_median": median(e["cpu_us_per_response"] for e in entries),
                "ram_mib_median": median(e["ram_mib_median"] for e in entries),
                "ram_mib_peak": max(e["ram_mib_sampled_peak"] for e in entries),
            }
        socket_errors=sum(r.get("socket_errors",0) for r in rows)
        result.append(dict(mode=mode, load=load, concurrency=concurrency, runs=len(rows),
                           socket_errors_total=socket_errors, clean_transport=socket_errors==0,
                           comparison_scope="internal diagnostic; isolation not equivalent" if mode=="cairo-classic" else "matched HTTP comparison",
                           **http, resources=resources))
    reference = {(x["load"],x["concurrency"]):x
                 for x in result if x["mode"]=="tensekai-classic"}
    for row in result:
        classic = reference.get((row["load"],row["concurrency"]))
        if classic and classic["clean_transport"] and row["clean_transport"]:
            row["rps_vs_tensekai_classic_pct"] = (row["rps"]/classic["rps"]-1)*100
    return result


def compare(*, launcher, modes, not_applicable, workloads, output, load_cpus,
            repeats=4, concurrency=(1,25,64), seconds=10, measure=run_http_sample,
            optional_modes=()):
    """launcher(mode) is a context manager yielding an isolated, qualified arm.

    Each arm provides its common public origin/host, complete runtime cgroups,
    database cgroup, deployment evidence and prove(workload) function. prove()
    returns stable response bytes' hash, and independently observed routing
    ("classic" or "isekai" for Tensekai) before and after the timed run.
    The caller must keep identical fixture versions, DB data, CPU and RAM
    allocations and caching policy, and keep all other test arms stopped.
    """
    modes = tuple(modes)
    if len(set(modes)) != len(modes) or not set(REQUIRED) <= set(modes) or any(
            not re.fullmatch(r"[a-z0-9-]{1,48}", mode) for mode in modes):
        raise ValueError("missing or duplicate required WordPress arms")
    if set(modes) & set(not_applicable) or any(not x.strip() for x in not_applicable.values()):
        raise ValueError("unsupported arms require non-overlapping reasons")
    optional_modes=set(optional_modes)
    if not optional_modes <= set(modes)-set(REQUIRED):
        raise ValueError("only non-required diagnostics may be optional")
    workloads = tuple(workloads)
    if tuple(w.name for w in workloads) != PROBES:
        raise ValueError("this gate requires the pinned home/post/search workload")
    if not concurrency or len(set(concurrency))!=len(concurrency) or min(concurrency)<1:
        raise ValueError("invalid concurrency matrix")
    if seconds<2:
        raise ValueError("invalid sample duration")
    out=Path(output)
    out.mkdir(parents=True,exist_ok=True)
    raw, evidence, baseline, optional_failures = [], {}, {}, {}
    def save(result=None, failure=None):
        (out/"wordpress-comparison.json").write_text(json.dumps(dict(
            not_applicable=not_applicable, evidence=evidence, samples=raw,
            results=result, failure=failure, optional_failures=optional_failures),indent=2))
    try:
        for n, order in enumerate(round_order(modes,repeats)):
            for mode in order:
                if mode in optional_failures:
                    continue
                try:
                    with launcher(mode) as arm:
                        if not arm.manifest:
                            raise ValueError(f"missing deployment evidence: {mode}")
                        evidence[f"{n}:{mode}"]=arm.manifest
                        for case in workloads:
                            def qualify():
                                digest, route=arm.prove(case)
                                if not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
                                    raise ValueError(f"invalid response fingerprint: {mode}/{case.name}")
                                if digest != baseline.setdefault(case.name,digest):
                                    raise ValueError(f"response parity failed: {mode}/{case.name}")
                                if mode.startswith("tensekai-") and route!=mode.split("-",1)[1]:
                                    raise ValueError(f"wrong runtime mode: {mode}/{case.name}: {route}")
                            qualify()
                            for clients in concurrency:
                                label=f"{n}-{mode}-{case.name}-c{clients}"
                                params=dict(url=arm.origin+case.path,host=arm.host,marker=case.marker,
                                    status=case.status,clients=clients,load_cpus=load_cpus,
                                    runtime_groups=arm.runtime_groups,db_group=arm.db_group,
                                    expected_route=mode.removeprefix("tensekai-") if mode.startswith("tensekai-") else "unchecked")
                                print(f"WP_MEASURE {label}", flush=True)
                                # Warm up at C1 to avoid leaving a saturated owner queue.
                                if clients == concurrency[0]:
                                    measure(**dict(params, clients=1),seconds=3,raw_log=out/(label+"-warm.txt"))
                                qualify()
                                try:
                                    row=measure(**params,seconds=seconds,raw_log=out/(label+".txt"))
                                except Exception as error:
                                    raise ValueError(f"{label}: {error}") from error
                                qualify()
                                raw.append(dict(row,mode=mode,load=case.name,concurrency=clients,repeat=n))
                                save()
                except Exception as exc:
                    if mode not in optional_modes:
                        raise
                    # Unqualified diagnostics stay in the raw evidence but never
                    # enter the ranked comparison. Continue the required matrix.
                    optional_failures[mode]=f"round={n}: {exc}"
                    print(f"::warning::WordPress diagnostic {mode} unqualified: {exc}",flush=True)
                    save()
        result=summaries([r for r in raw if r["mode"] not in optional_failures])
        save(result=result)
        return result
    except Exception as error:
        save(failure=str(error))
        raise
