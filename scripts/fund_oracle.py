"""Show balances and gas price, estimate testnet cost, and send ETH from deployer to oracle.

ape run fund_oracle --network ethereum:sepolia:alchemy           (sends AMOUNT, default 0.02 ETH)
AMOUNT=0 ape run fund_oracle --network ethereum:sepolia:alchemy  (only shows balances and costs)
"""

import os
import sys
from pathlib import Path as _Path

from ape import networks

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import network_name, signers  # noqa: E402

ETH = 10**18
DEPLOY_GAS = 3_200_000          # 5 contracts + pool liquidity mint (local measurement, rounded up)
GAS_PER_WALLET = 69_600         # set_scores_batch, measured on Anvil


def main():
    owner, oracle = signers()
    gwei = networks.provider.gas_price / 1e9
    amount = float(os.environ.get("AMOUNT", 0.02))
    print(f"Network {network_name()} | gas price now {gwei:.2f} gwei")
    print(f"deployer {owner.address}: {owner.balance / ETH:.5f} ETH")
    print(f"oracle   {oracle.address}: {oracle.balance / ETH:.5f} ETH")
    for label, gas in [("deploy (owner)", DEPLOY_GAS), ("publish 50 wallets (oracle)", 50 * GAS_PER_WALLET),
                       ("publish 100 wallets (oracle)", 100 * GAS_PER_WALLET)]:
        print(f"  cost of {label:<30} ~ {gas * gwei / 1e9:.5f} ETH")
    if amount > 0:
        receipt = owner.transfer(oracle, int(amount * ETH))
        print(f"Sent {amount} ETH to oracle, tx {receipt.txn_hash}")
        print(f"oracle now {oracle.balance / ETH:.5f} ETH")
