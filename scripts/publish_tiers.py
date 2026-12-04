"""Step 6 oracle script (T6-01): publish model hash and wallet tiers on-chain, then read them back.

Inputs:  data/processed/tiers.csv (wallet, p, tier, model_version) and the model file (for its SHA-256).
Output:  results/runs/publish_<network>.json  (counts, gas, tx hashes, checks)

Anvil:   ape run publish_tiers --network ethereum:local:foundry
Sepolia: LIMIT=100 ape run publish_tiers --network ethereum:sepolia:alchemy
Options (environment variables): TIERS_CSV, MODEL_FILE, LIMIT (number of wallets), BATCH (max 100)
"""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

import pandas as pd
from ape import Contract, project
from eth_utils import to_checksum_address

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import is_local, load_deployment, network_name, signers  # noqa: E402

TIERS_CSV = Path(os.environ.get("TIERS_CSV", "data/processed/tiers.csv"))
MODEL_FILE = Path(os.environ.get("MODEL_FILE", "models/O_XGB_11.ubj"))
BATCH = min(int(os.environ.get("BATCH", 100)), 100)


def main():
    started = perf_counter()
    owner, oracle = signers()
    dep = load_deployment()
    score = project.ScoreOracle.at(dep["addresses"]["score"])

    tiers = pd.read_csv(TIERS_CSV)
    limit = int(os.environ.get("LIMIT", 0 if is_local() else 100))
    if limit:
        tiers = tiers.sample(n=min(limit, len(tiers)), random_state=11)   # fixed sample for testnet cost
    tiers["wallet"] = tiers.wallet.map(to_checksum_address)
    version = int(tiers.model_version.iloc[0])
    model_hash = hashlib.sha256(MODEL_FILE.read_bytes()).digest()
    print(f"{len(tiers):,} wallets, model v{version}, sha256 {model_hash.hex()[:16]}..., network {network_name()}")

    # 1. register the model version once (owner only, version must increase)
    register = None
    if score.model_version() < version:
        receipt = score.register_model(model_hash, version, sender=owner)
        register = dict(tx=receipt.txn_hash, gas=receipt.gas_used)
    elif score.model_hashes(version) != model_hash:
        raise ValueError(f"Version {version} is already registered with a different hash: bump model_version")

    # 2. write tiers in batches of up to 100 wallets (oracle only)
    batches = []
    rows = list(tiers[["wallet", "tier"]].itertuples(index=False))
    for start in range(0, len(rows), BATCH):
        chunk = rows[start:start + BATCH]
        t0 = perf_counter()
        receipt = score.set_scores_batch([r.wallet for r in chunk], [int(r.tier) for r in chunk], version,
                                         sender=oracle)
        batches.append(dict(size=len(chunk), tx=receipt.txn_hash, gas=receipt.gas_used,
                            seconds=round(perf_counter() - t0, 2)))
        print(f"  batch {len(batches)}: {len(chunk)} wallets, gas {receipt.gas_used:,}")

    # 3. read back and compare (T6-01 pass criteria)
    on_chain_hash = bytes(score.model_hashes(version))
    mismatches = [r.wallet for r in rows if score.get_tier(r.wallet) != int(r.tier)]
    checks = dict(hash_matches=on_chain_hash == model_hash, wallets_sent=len(rows),
                  wallets_matching=len(rows) - len(mismatches), mismatches=mismatches[:20])
    checks["pass"] = checks["hash_matches"] and not mismatches

    report = dict(network=network_name(), date=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  tiers_csv=str(TIERS_CSV), model_file=str(MODEL_FILE), model_sha256=model_hash.hex(),
                  model_version=version, tier_counts=tiers.tier.value_counts().sort_index().to_dict(),
                  register_model=register, n_batches=len(batches),
                  total_gas=sum(b["gas"] for b in batches), gas_per_wallet=round(
                      sum(b["gas"] for b in batches) / max(len(rows), 1), 1),
                  batches=batches, checks=checks, elapsed_seconds=round(perf_counter() - started, 1))
    out = Path(f"results/runs/publish_{network_name()}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=str) + "\n")
    # one file per run as well, so repeated fresh runs (T6-01: 3 runs) are all kept
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    Path(f"results/runs/publish_{network_name()}_{stamp}.json").write_text(
        json.dumps(report, indent=2, default=str) + "\n")
    print(f"T6-01 {'PASS' if checks['pass'] else 'FAIL'}: hash match {checks['hash_matches']}, "
          f"{checks['wallets_matching']}/{len(rows)} tiers match. Saved {out}")
