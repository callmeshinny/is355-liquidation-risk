"""T5-02: confirmation latency and gas of the main functions, one measurement window per run.

Each cycle sends 5 transactions in order: set_score (oracle), deposit_collateral, borrow, repay,
withdraw_collateral (deployer acts as the borrower). Latency = time from sending until the receipt
of the first confirmation. Run it at least twice at different times of day (two windows).

Sepolia: N=15 ape run latency --network ethereum:sepolia:node
Anvil:   ape run latency --network ethereum:local:foundry
Output:  results/runs/latency_<network>_<time>.json and latency_<network>_summary.json (all windows)
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import perf_counter

from ape import project

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import is_local, load_deployment, network_name, signers  # noqa: E402

UNIT = 10**18
N = int(os.environ.get("N", 15))
OUT = Path("results/runs")
FUNCTIONS = ["set_score", "deposit_collateral", "borrow", "repay", "withdraw_collateral"]


def p95(values):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]


def timed(records, name, cycle, call):
    t0 = perf_counter()
    try:
        receipt = call()
    except Exception as error:                       # a timeout or revert is counted, not fatal
        records.append(dict(function=name, cycle=cycle, ok=False, error=str(error)[:200],
                            seconds=round(perf_counter() - t0, 2)))
        print(f"  {name:<20} FAILED after {perf_counter() - t0:.1f}s: {str(error)[:80]}")
        return None
    seconds = round(perf_counter() - t0, 2)
    records.append(dict(function=name, cycle=cycle, ok=True, seconds=seconds, gas=receipt.gas_used,
                        block=receipt.block_number, tx=receipt.txn_hash))
    print(f"  {name:<20} {seconds:6.1f}s  gas {receipt.gas_used:,}")
    return receipt


def summarize(records):
    out = {}
    for name in FUNCTIONS:
        ok = [r for r in records if r["function"] == name and r.get("ok")]
        secs = [r["seconds"] for r in ok]
        out[name] = dict(n_ok=len(ok), n_failed=sum(1 for r in records if r["function"] == name and not r.get("ok")),
                         median_s=median(secs) if secs else None, p95_s=p95(secs) if secs else None,
                         max_s=max(secs) if secs else None,
                         median_gas=median(r["gas"] for r in ok) if ok else None)
    return out


def main():
    owner, oracle = signers()
    dep = load_deployment()
    score = project.ScoreOracle.at(dep["addresses"]["score"])
    pool = project.LendingPool.at(dep["addresses"]["pool"])
    collateral = project.MockERC20.at(dep["addresses"]["collateral"])
    debt = project.MockERC20.at(dep["addresses"]["debt"])
    confirm = {} if is_local() else {"required_confirmations": 1}
    version = score.model_version()
    if version == 0:
        raise ValueError("No model registered: run  ape run publish_tiers  on this network first")

    # one-time setup for the borrower (not timed as part of the cycles)
    if collateral.balanceOf(owner) < 150 * UNIT * N:
        collateral.mint(owner, 150 * UNIT * N, sender=owner, **confirm)
    if collateral.allowance(owner, pool) < 150 * UNIT * N:
        collateral.approve(pool, 2**255, sender=owner, **confirm)
    if debt.allowance(owner, pool) < 100 * UNIT * N:
        debt.approve(pool, 2**255, sender=owner, **confirm)

    started = datetime.now(timezone.utc)
    records = []
    print(f"Window {started:%Y-%m-%d %H:%M} UTC, {N} cycles x 5 functions on {network_name()}")
    for cycle in range(1, N + 1):
        print(f"Cycle {cycle}/{N}")
        timed(records, "set_score", cycle, lambda: score.set_score(owner, 2, version, sender=oracle, **confirm))
        timed(records, "deposit_collateral", cycle,
              lambda: pool.deposit_collateral(150 * UNIT, sender=owner, **confirm))
        timed(records, "borrow", cycle, lambda: pool.borrow(100 * UNIT, sender=owner, **confirm))
        timed(records, "repay", cycle, lambda: pool.repay(100 * UNIT, sender=owner, **confirm))
        timed(records, "withdraw_collateral", cycle,
              lambda: pool.withdraw_collateral(150 * UNIT, sender=owner, **confirm))

    OUT.mkdir(parents=True, exist_ok=True)
    window = dict(network=network_name(), started_utc=started.isoformat(timespec="seconds"),
                  ended_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"), cycles=N,
                  summary=summarize(records), records=records)
    path = OUT / f"latency_{network_name()}_{started:%Y%m%d_%H%M}.json"
    path.write_text(json.dumps(window, indent=2) + "\n")

    # summary over every window saved for this network
    windows = [json.loads(p.read_text()) for p in sorted(OUT.glob(f"latency_{network_name()}_2*.json"))]
    all_records = [r for w in windows for r in w["records"]]
    overall = dict(network=network_name(), windows=[w["started_utc"] for w in windows],
                   per_window={w["started_utc"]: w["summary"] for w in windows},
                   overall=summarize(all_records))
    (OUT / f"latency_{network_name()}_summary.json").write_text(json.dumps(overall, indent=2) + "\n")

    print(f"\nSaved {path}\nOverall over {len(windows)} window(s):")
    for name, s in overall["overall"].items():
        print(f"  {name:<20} n={s['n_ok']:3d} failed={s['n_failed']} median={s['median_s']}s "
              f"p95={s['p95_s']}s gas={s['median_gas']}")
