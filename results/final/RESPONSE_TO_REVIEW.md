# Response to the Week 5 review (05/12/2026)

Final version (`v2-final`, configs/final.json). Every change below is implemented in code and its evidence is a file
in this repository. The test period (from 2022-07-01) was already reported in Week 5, so all test results of the
final version are a retrospective re-analysis.

| # | Review comment | What changed | Evidence |
|---|---|---|---|
| D1 | Check the join; do not keep the first row when one id has different content | Raw `.rds` files are re-read and every join step is counted. 1,612 ids occur several times, all with conflicting content; all their rows are removed | `results/data/data_checks.csv` (steps 1 and 2), `experiments/data_audit.py` |
| D2 | One row is a Borrow event, not an independent loan; count liquidation events, not rows | Paper and manifest describe a row as a Borrow event of an account. 12,069 label-1 rows correspond to about 12,047 distinct liquidation events (same wallet, same liquidation time) | `data_checks.csv` (step 5), `results/data/data_manifest.json` |
| D3 | Labels: unknown must not become 0 | Label 1 within 17.43 days, label 0 only after full follow-up, otherwise unknown and excluded (4,556 rows) | `data_checks.csv` (step 3) |
| D4 | When is the score issued; FinSurvival features include the Borrow itself | Stated as a post-origination monitoring score that sets the terms of the next borrow, not a pre-loan approval score | `data_manifest.json` (`score_time`), paper Sect. 3.1 |
| D5 | No gap between calibration and test; labels of the last 18 days unknown at the test start | Validation ends one horizon (17.43 days) before the test start; the last validation label is known on 2022-06-30 | `data_checks.csv` (`val_latest_label_time`), `results/final/run_meta.json` |
| D6 | Save one row per observation | `predictions.parquet`: observation id, wallet, issue time, data cut-off, time the label is known, amount, three model scores, three probabilities, tier, label, model version | `results/final/predictions.parquet` |
| RQ1 | KS not better than no PCA; set a margin in advance; report per quarter; cluster by wallet | Three models with the same data and parameters; AUC and PR-AUC per quarter with counts and number of features; wallet-cluster bootstrap for differences; margin -0.02 fixed in Week 4. Result: non-inferiority of KS is not established, so KS is no longer a main contribution | `metrics_by_quarter.csv`, `differences.csv`, `rq1_seed_runs.csv` |
| RQ2-a | Update only with labels that are complete at the update date | Quarterly isotonic update on the 90 days that end one horizon before the quarter start | `run_meta.json` (`update_schedule`) |
| RQ2-b | Compare fitted once, quarterly update and past liquidation rate | All three, Brier and log loss, observation-weighted and averaged over quarters, with intervals for the differences. Quarterly update = past rate on Brier, better on log loss | `metrics_by_quarter.csv`, `differences.csv` |
| RQ2-c | Choose A/B/C cut-offs before testing, not on the labels that fit the isotonic map | Isotonic map on 2 Apr-15 May 2022, cut-offs on 16 May-13 Jun 2022 | `predictions.parquet` (`used_for`), `run_meta.json` |
| RQ2-d | Do not use the maximum score of a wallet over the test period | Each borrow gets the tier of its own probability at its own time | `tiers.csv`, `predictions.parquet` |
| RQ2-e | Report wallets, observations and label-1 counts per tier; intervals must account for repeated wallets | Counts per tier and quarter; wallet-cluster intervals; "insufficient evidence" flag below 10 label-1 observations | `tiers.csv` |
| RQ3-a | Compare at equal resources | Uniform ratio r* = 1.218 with the same total required collateral as the tiered policy, on the same accepted borrows | `policy_results.csv` (`uniform_equal_collateral`) |
| RQ3-b | Shuffle tiers to test the value of the ranking | 200 permutations of tiers among accepted borrows | `policy_results.csv` (`shuffled_tiers`) |
| RQ3-c | Report rejection of tier C separately, with acceptance rate | Acceptance rate, rejected label-1/label-0 and rejected debt in every row | `policy_results.csv` |
| RQ3-d | Same assumptions; same maintenance threshold when measuring allocation | Same borrows, buffers (200 draws), shocks; common maintenance 110% for the allocation comparison; full policy reported separately | `policy_results.csv`, `configs/final.json` |
| RQ3-e | Call it simulated, not saved capital | "Simulated requirement" and "simulated shortfall" throughout | paper Sect. 3.4 and 7 |
| RQ4-a | Borrowing more and withdrawing used different tiers | LendingPool v2: per-tranche required and maintenance sums; v1 kept unchanged for comparison | `contracts/LendingPool.vy`, `contracts/LendingPoolV1.vy` |
| RQ4-b | Hypothesis cases used borrow.call and never changed state | Stateful Hypothesis test: 25 sequences x 20 mined transactions compared with an independent model after every step; plus the reviewer's counterexample (121.2 vs 121.5) as a test | `tests/test_t4_stateful.py`, `tests/pool_model.py`, `results/final/final_tests.xml` (24/24 pass) |
| RQ4-c | Test full sequences: A to B, top-up, borrow more, withdraw; stale score; partial repay; liquidation; repay all and reopen | Five scenarios on v1 and v2 with state before/after, expected and actual outcome | `results/final/contract_traces.json` (v2 matches the model in 32/32 steps) |
| RQ4-d | Measure gas at the same initial state; latency is not finality | Every scenario starts from the same snapshot; latency described as time to receipt plus one confirmation | `contract_gas_v1_v2.csv`, paper Sect. 4 |

Regenerate: `python experiments/data_audit.py`, `python experiments/run_final.py`,
`python analysis/make_final_results.py` (Windows/Linux), and on WSL/Linux with Anvil:
`ape test tests/test_t3_functions.py tests/test_t4_security.py tests/test_t4_stateful.py` and
`ape run contract_traces --network ethereum:local:foundry`.
