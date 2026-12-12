# Liquidation-risk tiers for DeFi lending: time-consistent evaluation and per-tranche on-chain enforcement

IS355 Blockchain Technology course project, group 6 – BC (UIT, VNU-HCM).
An XGBoost model predicts whether an Aave V2 loan is liquidated within 17.43 days (FinSurvival data),
its probabilities are calibrated, wallets are mapped to risk tiers A/B/C, an oracle script publishes the
tiers to a Vyper `ScoreOracle`, and a `LendingPool` sets the collateral ratio by tier.
Two versions are kept. The **final version** (release `v2.0-final`) follows the Week 5 review: time-consistent
labels, per-borrow tiers, wallet-cluster intervals, equal-resource policy comparison and a per-tranche
LendingPool v2 with stateful tests. The **Week 5 version** (release `v1.0-report`) is kept unchanged under
`results/raw`, `results/tables` and `results/figures`. `results/final/RESPONSE_TO_REVIEW.md` maps every review
comment to the change and its evidence.

## Final version: how to regenerate (in this order)

```bash
python src/step1_load.py                     # read FinSurvival .rds (data/raw/finsurvival/...) to parquet
python src/step2_prepare.py --seed 11        # labels, windows, encoding
python experiments/data_audit.py             # results/data/: data_checks.csv, data_manifest.json, trace sample
python experiments/run_final.py              # results/final/: predictions, metrics, tiers, policies (about 5 min)
python analysis/make_final_results.py        # results/final/figures and results/final/tables
# contracts (Linux/WSL with Anvil):
ape test tests/test_t3_functions.py tests/test_t4_security.py tests/test_t4_stateful.py --junitxml=results/final/final_tests.xml
ape test "tests/test_t4_stateful.py::test_reviewer_counterexample[v1]" --runxfail > results/final/tests_v1_before.txt   # log before the fix
ape run contract_traces --network ethereum:local:foundry     # results/final/contract_traces.json, gas v1 vs v2
```

## Final results (details in the paper and `results/final/`)

| RQ | Result |
|---|---|
| RQ1 | Removing PCA: ROC-AUC +0.110 [0.073, 0.153]. KS filter vs no PCA: -0.003 [-0.025, 0.017], non-inferiority (margin -0.02) not established |
| RQ2 | Quarterly update vs fitted once: Brier -0.0047 [-0.0061, -0.0036]; vs past liquidation rate: Brier tie, log loss -0.009 [-0.015, -0.004] |
| RQ2 | Tiers (per borrow): liquidation rate A 0.36%, B 2.14%, C 18.1% (wallet-cluster intervals disjoint) |
| RQ3 | Equal collateral, 30% price drop: simulated shortfall 5.9 M USD with tiers vs 8.7 (uniform ratio) and 9.4 (shuffled tiers); positions below maintenance 494 vs 1,014 and 990 |
| RQ4 | v1 allowed a withdrawal to 121.2 where 121.5 is required; v2 fixes it; 24/24 tests; first borrow +44,615 gas |

Intervals: 95% wallet-cluster bootstrap. Test results are a retrospective re-analysis of a period already reported in Week 5.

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

## Week 5 version: regenerate its tables and figures (one command)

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
