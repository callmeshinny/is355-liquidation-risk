"""Deploy the four contracts and save their addresses to deployments/<network>.json.

Anvil:   ape run deploy --network ethereum:local:foundry
Sepolia: ape run deploy --network ethereum:sepolia:alchemy
"""

import json
from datetime import datetime, timezone

from ape import project

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import DEPLOYMENTS, deployment_file, is_local, network_name, signers  # noqa: E402

UNIT = 10**18
BORROW_BPS = [12000, 15000, 0]       # A 120%, B 150%, C cannot borrow
LIQUIDATION_BPS = [11000, 13000, 0]  # A 110%, B 130%
POOL_LIQUIDITY = 10_000 * UNIT


def main():
    owner, oracle = signers()
    print(f"Network: {network_name()} | owner {owner.address} | oracle {oracle.address}")
    receipts = {}
    collateral = owner.deploy(project.MockERC20)
    debt = owner.deploy(project.MockERC20)
    price = owner.deploy(project.PriceOracle, UNIT)
    score = owner.deploy(project.ScoreOracle, oracle.address)
    pool = owner.deploy(project.LendingPool, collateral.address, debt.address, price.address,
                        score.address, BORROW_BPS, LIQUIDATION_BPS)
    receipts["mint_pool_liquidity"] = debt.mint(pool, POOL_LIQUIDITY, sender=owner).txn_hash

    for name, contract in [("MockERC20_collateral", collateral), ("MockERC20_debt", debt),
                           ("PriceOracle", price), ("ScoreOracle", score), ("LendingPool", pool)]:
        receipts[name] = contract.txn_hash if hasattr(contract, "txn_hash") else None

    info = dict(network=network_name(), deployed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                owner=owner.address, oracle=oracle.address,
                addresses=dict(collateral=collateral.address, debt=debt.address, price=price.address,
                               score=score.address, pool=pool.address),
                policy=dict(borrow_bps=BORROW_BPS, liquidation_bps=LIQUIDATION_BPS),
                tx=receipts)
    DEPLOYMENTS.mkdir(exist_ok=True)
    deployment_file().write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info["addresses"], indent=2))
    print(f"Saved {deployment_file()}")
    if not is_local():
        print("Check the contracts on https://sepolia.etherscan.io/address/" + pool.address)
