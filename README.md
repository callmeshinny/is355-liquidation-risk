# Calibrated liquidation-risk tiers for DeFi lending, enforced on-chain

IS355 Blockchain Technology course project, group 6 – BC (UIT, VNU-HCM).
An XGBoost model predicts whether an Aave V2 loan is liquidated within 17.43 days (FinSurvival data),
its probabilities are calibrated, wallets are mapped to risk tiers A/B/C, an oracle script publishes the
tiers to a Vyper `ScoreOracle`, and a `LendingPool` sets the collateral ratio by tier.
The report (Springer LNCS, Week 5 version) is attached to GitHub Release `v1.0-report` and cites that release.

## Main results (commit b59f859, details in the report and `results/tables/`)

| Result | Value |
|---|---|
| Test ROC-AUC, our XGBoost (7 seeds) | 0.808 [0.805, 0.811], +0.109 over the reproduced PCA baseline |
| Brier score raw / isotonic / constant forecast | 0.055 / 0.016 / 0.014 |
| Liquidation rate by tier A / B / C | 0.006% / 0.66% / 4.26% |
| Gas: first tier write; batch of 100 (Anvil) | 94,535; 69,252 per wallet |
| Tiers published and matched on-chain | 21,641 / 21,641 in 4 of 4 Anvil runs; 100 / 100 on Sepolia |
| Sepolia latency to receipt + 1 confirmation | median 24.5 to 25.5 s (43 to 45 tx per function) |
| Hypotheses | H1, H2, H5, H6 supported; H3, H4, H7 rejected |

## Folder structure

```
configs/frozen.json      every parameter, frozen at milestone M2 (tag m2-config-freeze)
src/                     pipeline steps 1-5 (load, label/split/features, train, calibrate, tiers)
experiments/run_ml.py    Week 5 ML experiments T1, T2, T7 -> results/raw/*.csv
experiments/chain_to_raw.py  on-chain logs -> results/raw/T5-*, T6-*.csv
contracts/               ScoreOracle.vy, LendingPool.vy, PriceOracle.vy, MockERC20.vy (Vyper 0.4.3)
tests/                   T3 functional and T4 security tests (Ape), data tests (pytest)
scripts/                 Ape scripts: deploy, publish_tiers (oracle), gas_t5, latency, fund_oracle
app/demo.py              Streamlit demo (T6-02)
analysis/                table and figure builders (Week 5 results kit) + reproduce.py
results/raw/             raw results, one observation per row, never edited by hand
results/logs/chain/      on-chain run logs (receipts, tx hashes); no keys
results/tables/, results/figures/   generated; Tab_<Scenario>_*.csv/.tex, Fig_<Scenario>_*.pdf/.png
results/RESULTS_MANIFEST.csv, results/DEVIATIONS.md, results/WEEK5_STATUS.md (progress, benchmarks, claims)
```

## Regenerate every table and figure (one command)

```bash
python analysis/reproduce.py        # or: make results
```

This reads `results/raw/` and `results/logs/chain/` only; it does not need the data or a blockchain.

## Environment

Python 3.11+ (frozen runs: see `results/processed/ml_meta.json`), pandas, scikit-learn, XGBoost, SHAP,
SciPy, matplotlib; Ape 0.8.54 with ape-vyper 0.8.13 and ape-foundry 0.8.13, Vyper 0.4.3, Foundry Anvil.
Ape and Anvil run on Linux/macOS (on Windows use WSL 2).

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # off-chain pipeline and result builders
pip install -r requirements-chain.txt                  # on-chain part (separate Python 3.11 env in WSL/Linux)
curl -L https://foundry.paradigm.xyz | bash && foundryup                                           # Anvil
```

## Data

* FinSurvival benchmark, task Borrow -> Account Liquidated (Aave V2, Nov 2020 - May 2024):
  https://github.com/infinite-lab/DMLR_DeFi_Survival_Benchmark (folder `Data/Survival_Data/Borrow`), downloaded November 2026.
  Place it under `data/raw/finsurvival/Data/Survival_Data/Borrow/`.
* UCI dataset 350, *Default of Credit Card Clients* (Yeh & Lien, 2009), doi:10.24432/C55S3H.
  `src/step1_load.py` downloads it; if the download fails, put `default of credit card clients.xls` in `data/raw/taiwan/`.
* SHA-256 of every input file: `python tools/data_hashes.py` writes `results/logs/data_sha256.csv`.
Data files are not in the repository.

## Run the experiments

```bash
python src/step1_load.py
python src/step2_prepare.py --seed 11
python experiments/run_ml.py              # T1-01..T1-06, T2-01..T2-06, T7-01 (~7 min on a laptop); --quick = 2 seeds
python src/step3_train.py --model O_XGB --seed 11 && python src/step4_calibrate.py --seed 11 \
  && python src/step5_tiers.py --seed 11  # exports data/processed/tiers.csv for the on-chain part
```

On-chain (WSL/Linux/macOS, from the repository root):

```bash
ape test tests/test_t3_functions.py tests/test_t4_security.py --junitxml=results/raw/T3_T4_tests.xml   # T3, T4
anvil --silent &                                                     # local chain
ape run gas_t5 --network ethereum:local:foundry                      # T5-01
ape run deploy --network ethereum:local:foundry                      # fresh deployment
ape run publish_tiers --network ethereum:local:foundry               # T6-01 (oracle script, Step 6)
streamlit run app/demo.py                                            # T6-02 demo, http://localhost:8501
```

Sepolia: add an RPC to `ape-config.yaml` (`node: ethereum: sepolia: uri: <RPC URL>`), create two keystore
accounts with `ape accounts generate deployer` and `ape accounts generate oracle`, fund `deployer` from a faucet, then

```bash
ape run fund_oracle --network ethereum:sepolia:node
ape run deploy --network ethereum:sepolia:node
LIMIT=100 ape run publish_tiers --network ethereum:sepolia:node
N=30 ape run latency --network ethereum:sepolia:node                 # T5-02, one time window per run
```

Copy the JSON files written to `results/runs/` into `results/logs/chain/`, then run `python analysis/reproduce.py`.
Never commit keys, mnemonics or `.env` files; the Ape keystore lives in `~/.ape/`, outside the repository.

Deployed on Sepolia (release v1.0-report): ScoreOracle `0x305149447907cD7FebFD8C04fa42C4Bd0353C64B`,
LendingPool `0xE76888095FdBb555dB04Db077cfee29A1c22890e` (see `results/logs/chain/deployment_sepolia.json`).

## Authors

Tran Quang Khanh (23520724), Nguyen Le Nhu Ngoc (23521031). License: MIT (see `LICENSE`).
