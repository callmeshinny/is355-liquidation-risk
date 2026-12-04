"""Shared helpers for the Ape scripts: which network, which accounts, where deployments are saved."""

import json
from pathlib import Path

from ape import accounts, networks

DEPLOYMENTS = Path("deployments")


def network_name():
    """'local' for Anvil, otherwise the network name, e.g. 'sepolia'."""
    return networks.provider.network.name


def is_local():
    return networks.provider.network.is_dev or network_name() == "local"


def signers():
    """Owner (deployer) and oracle writer. Anvil: test accounts. Testnet: Ape keystore aliases."""
    if is_local():
        owner, oracle = accounts.test_accounts[:2]
        return owner, oracle
    owner, oracle = accounts.load("deployer"), accounts.load("oracle")
    for account in (owner, oracle):
        account.set_autosign(True)          # asks the passphrase once, then signs without prompting
    return owner, oracle


def deployment_file():
    return DEPLOYMENTS / f"{network_name()}.json"


def load_deployment():
    path = deployment_file()
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run  ape run deploy  on this network first")
    return json.loads(path.read_text())
