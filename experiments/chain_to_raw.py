"""Convert on-chain run logs (results/logs/chain/*.json, copied from the Ape scripts' results/runs/)
into the long-format raw files required in Week 5:

  results/raw/T5-01_gas_anvil.csv     gas per call on Anvil (scripts/gas_t5.py)
  results/raw/T5-01_gas_sepolia.csv   gas per call on Sepolia (latency + publish receipts)
  results/raw/T5-02_latency.csv       one row per Sepolia transaction, failed ones included
  results/raw/T6-01_runs.csv          off-chain vs on-chain reconciliation per fresh run
  results/raw/T6-02_runs.csv          liquidation receipt vs balances per demo run

python experiments/chain_to_raw.py
"""

import json
import subprocess
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LOGS, RAW = ROOT / "results" / "logs" / "chain", ROOT / "results" / "raw"
RPC = "ethereum-sepolia-rpc.publicnode.com (public, load-balanced)"


def commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


COMMON = dict(git_commit=commit(), run_date=date.today().isoformat())
CONTRACT = dict(set_score="ScoreOracle", set_scores_batch="ScoreOracle", register_model="ScoreOracle",
                deposit_collateral="LendingPool", borrow="LendingPool", repay="LendingPool",
                withdraw_collateral="LendingPool", liquidate="LendingPool", set_price="PriceOracle")


def load(pattern):
    return [(p, json.loads(p.read_text())) for p in sorted(LOGS.glob(pattern))]


def latency():
    rows, gas = [], []
    windows = [(p, d) for p, d in load("latency_sepolia_2*.json")]
    for k, (path, d) in enumerate(windows, 1):
        window = f"W{k} {d['started_utc'][:16].replace('T', ' ')} UTC"
        script = "v2 (local nonce, fixed gas limit)" if any("error_kind" in r for r in d["records"]) \
            or k > 1 else "v1 (RPC nonce and gas estimate)"
        seen_score = set()
        for r in d["records"]:
            fn = r["function"]
            # storage state of the main slot written by this call in the latency cycle
            if fn == "set_score":
                state = "overwrite" if (k > 1 or seen_score) else "new"
                seen_score.add(1)
            else:
                state = {"deposit_collateral": "new", "borrow": "new", "repay": "clear",
                         "withdraw_collateral": "clear"}[fn]
            rows.append(dict(scenario_id="T5-02", function=fn, window=window, tx_hash=r.get("tx"),
                             latency_s=r["seconds"], ok=r["ok"], status="ok" if r["ok"] else "failed",
                             error=r.get("error"), cycle=r["cycle"], block_number=r.get("block"),
                             gas_used=r.get("gas"), state=state, confirmations=1, network="sepolia",
                             rpc=RPC, script_version=script, source_file=path.name, **COMMON))
            if r["ok"]:
                gas.append(dict(scenario_id="T5-01", contract=CONTRACT[fn], function=fn, input_size=1, state=state,
                                gas_used=r["gas"], estimated_gas=None, network="sepolia", tx=r.get("tx"), **COMMON))
    for path, d in load("publish_sepolia*.json"):
        if d.get("register_model"):
            gas.append(dict(scenario_id="T5-01", contract="ScoreOracle", function="register_model", input_size=1,
                            state="new", gas_used=d["register_model"]["gas"], estimated_gas=None,
                            network="sepolia", tx=d["register_model"]["tx"], **COMMON))
        for b in d["batches"]:
            gas.append(dict(scenario_id="T5-01", contract="ScoreOracle", function="set_scores_batch",
                            input_size=b["size"], state="new", gas_used=b["gas"], estimated_gas=None,
                            network="sepolia", tx=b["tx"], **COMMON))
    gas_df = pd.DataFrame(gas).drop_duplicates(subset=["tx"])
    return pd.DataFrame(rows), gas_df


def gas_anvil():
    rows = []
    for path, d in load("gas_anvil_*.json"):
        for r in d["rows"]:
            rows.append(dict(scenario_id="T5-01", **{k: r[k] for k in ("contract", "function", "input_size", "state",
                                                                        "gas_used", "estimated_gas", "tx")},
                             network=f"anvil ({d.get('anvil_version', '')})", source_file=path.name, **COMMON))
    return pd.DataFrame(rows)


def t6_01():
    rows, seen = [], set()
    for path, d in load("publish_*.json"):
        key = (d["network"], d["date"])
        if key in seen:                    # publish_<net>.json duplicates the latest timestamped file
            continue
        seen.add(key)
        c = d["checks"]
        values = dict(wallets_sent=c["wallets_sent"], wallets_matching=c["wallets_matching"],
                      hash_matches=float(c["hash_matches"]), passed=float(c["pass"]),
                      gas_per_wallet=d["gas_per_wallet"], batches=d["n_batches"],
                      elapsed_seconds=d.get("elapsed_seconds"))
        for metric, value in values.items():
            rows.append(dict(scenario_id="T6-01", hypothesis="H5", method=d["network"], run=d["date"],
                             metric=metric, value=value, model_sha256=d["model_sha256"][:12],
                             source_file=path.name, **COMMON))
    return pd.DataFrame(rows)


def t6_02():
    rows = []
    for path, d in load("demo_log*.json"):
        check = d.get("check")
        if not check:
            rows.append(dict(scenario_id="T6-02", hypothesis="H5", run=path.stem, metric="passed", value=0.0,
                             status="no liquidation in log", source_file=path.name, **COMMON))
            continue
        ok = abs(check["repaid_event"] - check["debt_change"]) < 1e-9 and \
            abs(check["seized_event"] - check["collateral_change"]) < 1e-9
        for metric, value in {**check, "passed": float(ok), "transactions": len(d["log"])}.items():
            rows.append(dict(scenario_id="T6-02", hypothesis="H5", run=path.stem, metric=metric, value=value,
                             status="ok", source_file=path.name, **COMMON))
    return pd.DataFrame(rows)


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    lat, gas_sep = latency()
    outputs = {"T5-02_latency": lat, "T5-01_gas_sepolia": gas_sep, "T5-01_gas_anvil": gas_anvil(),
               "T6-01_runs": t6_01(), "T6-02_runs": t6_02()}
    for stem, df in outputs.items():
        if df.empty:
            print(f"skip {stem}: no logs yet")
            continue
        df.to_csv(RAW / f"{stem}.csv", index=False)
        print(f"wrote results/raw/{stem}.csv ({len(df)} rows)")


if __name__ == "__main__":
    main()
