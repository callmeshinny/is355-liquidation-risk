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

from ape import networks, project

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import is_local, load_deployment, network_name, signers  # noqa: E402

UNIT = 10**18
N = int(os.environ.get("N", 15))
OUT = Path("results/runs")
FUNCTIONS = ["set_score", "deposit_collateral", "borrow", "repay", "withdraw_collateral"]
# Fixed gas limits (Sepolia measurements x ~1.5). Sending with an explicit gas limit and our own nonce
# counter avoids eth_estimateGas / nonce reads on a load-balanced public RPC that can lag one block behind,
# which made 6 window-1 calls revert locally ("insufficient collateral", "nonce too low").
GAS_LIMIT = dict(set_score=150_000, deposit_collateral=450_000, borrow=650_000, repay=150_000,
                 withdraw_collateral=150_000)


def p95(values):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]


class Nonces:
    """Local nonce counter per account, read once from the pending pool (re-read after a nonce error)."""

    def __init__(self, web3):
        self.web3, self.next = web3, {}

    def take(self, account, refresh=False):
        if refresh or account.address not in self.next:
            self.next[account.address] = self.web3.eth.get_transaction_count(account.address, "pending")
        value = self.next[account.address]
        self.next[account.address] += 1
        return value


def timed(records, name, cycle, call):
    t0 = perf_counter()
    try:
        receipt = call()
    except Exception as error:                       # a timeout or revert is counted, not fatal
        text = str(error)
        kind = "nonce" if "nonce" in text.lower() else "revert_or_timeout"
        records.append(dict(function=name, cycle=cycle, ok=False, error=text[:200], error_kind=kind,
                            seconds=round(perf_counter() - t0, 2)))
        print(f"  {name:<20} FAILED after {perf_counter() - t0:.1f}s: {text[:80]}")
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
    nonces = Nonces(networks.provider.web3)

    def tx(name, account):
        """Keyword arguments for one transaction: fixed gas limit and the next local nonce."""
        return dict(sender=account, gas_limit=GAS_LIMIT[name], nonce=nonces.take(account), **confirm)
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
        calls = [("set_score", oracle, lambda kw: score.set_score(owner, 2, version, **kw)),
                 ("deposit_collateral", owner, lambda kw: pool.deposit_collateral(150 * UNIT, **kw)),
                 ("borrow", owner, lambda kw: pool.borrow(100 * UNIT, **kw)),
                 ("repay", owner, lambda kw: pool.repay(100 * UNIT, **kw)),
                 ("withdraw_collateral", owner, lambda kw: pool.withdraw_collateral(150 * UNIT, **kw))]
        for name, account, send in calls:
            if timed(records, name, cycle, lambda: send(tx(name, account))) is None:
                nonces.take(account, refresh=True)   # resync the counter after any failure
                nonces.next[account.address] -= 1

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
