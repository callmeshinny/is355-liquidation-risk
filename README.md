# What remains of liquidation-risk tiers under a time-consistent evaluation? Evidence from Aave V2 and a per-tranche lending contract

IS355 Blockchain Technology course project, group 6 – BC (UIT, VNU-HCM).
An XGBoost model predicts whether an Aave V2 loan is liquidated within 17.43 days (FinSurvival data),
its probabilities are calibrated, wallets are mapped to risk tiers A/B/C, an oracle script publishes the
tiers to a Vyper `ScoreOracle`, and a `LendingPool` sets the collateral ratio by tier.
The **revised version** (release `v3.0-final`) follows the Week 6 review: three research questions,
an anchor to FinSurvival (C-index), a Brier decomposition, an ablation of common evaluation choices, tiers
assigned at decision time, a portfolio-wide shock and an invariant-based stateful search
(`results/final/revision/RESPONSE_TO_WEEK6_REVIEW.md`). It adds scripts and results only; every earlier file is
unchanged.
Earlier versions are kept. The **Week 6 version** (release `v2.0-final`) follows the Week 5 review: time-consistent
labels, per-borrow tiers, wallet-cluster intervals, equal-resource policy comparison and a per-tranche
LendingPool v2 with stateful tests. The **Week 5 version** (release `v1.0-report`) is kept unchanged under
`results/raw`, `results/tables` and `results/figures`. `results/final/RESPONSE_TO_REVIEW.md` maps every review
comment to the change and its evidence.

## Quick start (final submission)

**Deployed on Sepolia (LendingPool v2, per-tranche terms, deployed 2026-12-13):**

| Contract | Address |
|---|---|
| ScoreOracle | [`0xd8B3d287A1E8fCECa9d78c8ed2227175D82d8c16`](https://sepolia.etherscan.io/address/0xd8B3d287A1E8fCECa9d78c8ed2227175D82d8c16) |
| LendingPool v2 | [`0x30CD755D201f9BA7B29a7bf4e80487dbE34212b8`](https://sepolia.etherscan.io/address/0x30CD755D201f9BA7B29a7bf4e80487dbE34212b8) |
| PriceOracle (mock) | `0x68d42069D99FEe962107cd26a8Ba794eBf36BC17` |
| Collateral / debt tokens (mock ERC-20) | `0x50b4CD60e7206539cF4D40f72a8ec0948709F433` / `0x736667091b5E4eccd865cB5b6b1Ae088B486A598` |

Deployment record: `results/logs/chain/deployment_sepolia_v2.json`; 100 wallet tiers published and read back
(T6-01 PASS): `results/logs/chain/publish_sepolia_v2.json`. The Week 5 deployment (LendingPool v1) is kept in
`results/logs/chain/deployment_sepolia.json`.

**1. Install.** Off-chain (Windows, macOS or Linux, Python 3.11+):
```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```
On-chain (Linux, macOS or WSL 2, Python 3.11/3.12, separate environment):
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-chain.txt
curl -L https://foundry.paradigm.xyz | bash && foundryup  # Anvil
```

**2. Configure.** Put the FinSurvival files under `data/raw/finsurvival/` (see *Data* below). For Sepolia only: add an
RPC under `node: ethereum: sepolia: uri:` in `ape-config.yaml`, create two keystore accounts
(`ape accounts generate deployer`, `ape accounts generate oracle`) and fund `deployer` from a Sepolia faucet. Keys stay
in `~/.ape/`; never commit keys, mnemonics or `.env` files.

**3. Run the AI part** (scores, probabilities, tiers, policy simulation):
```bash
python src/step1_load.py && python src/step2_prepare.py --seed 11
python experiments/run_final.py                 # about 5 min; results/final/
python analysis/revision_experiments.py         # about 1 min; prints tier rates and policy results
python src/step3_train.py --model O_XGB --seed 11 && python src/step4_calibrate.py --seed 11 \
  && python src/step5_tiers.py --seed 11       # data/processed/tiers.csv for the contracts
```

**4. Test and deploy the contracts.**
```bash
ape test tests/test_t3_functions.py tests/test_t4_security.py tests/test_t4_stateful.py
anvil --silent &                                                  # local chain
ape run deploy --network ethereum:local:foundry
ape run publish_tiers --network ethereum:local:foundry
# Sepolia:
ape run fund_oracle --network ethereum:sepolia:node
ape run deploy --network ethereum:sepolia:node
LIMIT=100 ape run publish_tiers --network ethereum:sepolia:node
```

**5. Run the DApp** (after the local deployment of step 4):
```bash
streamlit run app/demo.py                       # http://localhost:8501
```

**6. Demo.** Tab *1. Wallet tier*: the tier computed off-chain matches the tier read from `ScoreOracle`. Tab
*2. Borrow, price drop, liquidation*: set the borrower to tier A, deposit 150, borrow 100 (healthy), set the price to
0.80 (liquidatable), liquidate 50 % of the debt; the receipt-versus-balance check shows PASS. The per-tranche terms
R and M of LendingPool v2 are shown under the loan status, and *withdraw_collateral* reproduces the v1/v2
counterexample of the paper (tier A borrow 100, tier B borrow 1: withdrawing to 121.2 reverts, to 121.5 succeeds).

## Revised version (Week 6 review): additional steps

Run after the steps of the final version below; all read files already produced there.

```bash
python experiments/finsurvival_anchor.py     # C-index on the FinSurvival split, immature-label ablation (about 3 min)
python analysis/revision_experiments.py      # Brier decomposition, decision-time tiers, portfolio shock,
                                             # buffer and base-model sensitivity, protocol ablation (about 1 min)
python analysis/make_revision_figures.py     # results/final/figures/Fig_R*, Fig_A1; results/final/tables/Tab_R*
# in-process EVM (Linux/WSL, Python 3.12; titanoboa does not build on Windows Python 3.14):
pip install titanoboa hypothesis pandas
python scripts/invariant_search.py           # random vs invariant stateful search on v1 and v2 (about 30 min)
```

| RQ (revised) | Result |
|---|---|
| Model selection | Harrell's C on the FinSurvival test file: AFT without PCA 0.779 (FinSurvival reports 0.745); our classifiers 0.777 (noPCA), 0.774 (noPCA+KS) |
| RQ1 | Brier: quarterly update 0.0131 (reliability 0.0013, resolution 0.0012) vs constant at the test rate 0.0130; tiers A 0.36%, B 2.14%, C 18.1% |
| Ablation | Seed-only intervals make KS look non-inferior; wallet-max tiers make tier A look cleaner (0.13%); labels read before complete give a lower Brier (0.0151) but degenerate tiers |
| RQ2 | Equal collateral, 30% drop on later-liquidated borrows: 5.9 M USD (tiers) vs 8.7 (uniform r*) vs 9.4 (shuffled); tier of previous borrow: 4.2 vs 7.8 vs 8.4; drop on every position: 3.82 bn vs 3.62 bn (uniform better) |
| RQ3 | v1 inconsistency: random search stops at the conservative borrow check in 10/10 runs (median 353 sequences); invariant search finds the unsafe state in 6/10; v2: no error in 20 runs |

## Final version (Week 6): how to regenerate (in this order)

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

## Final version (Week 6) results (details in `results/final/`)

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
