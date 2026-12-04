# Week 5 status: execution, benchmarks and claims

Results computed at commit `b59f859` with configuration `m2-config-freeze`. Result IDs (R1, R2, ...) refer to
`results/RESULTS_MANIFEST.csv`. Deviations from the Week 4 plan are numbered as in `results/DEVIATIONS.md`.

## Milestones

| Milestone | Definition (Week 4) | Reached | Tag / commit |
|---|---|---|---|
| M1 | All T3 checks pass on Anvil | 19/11/2026 | `cadce03` |
| M2 | Configuration frozen; test set used only for evaluation | 04/12/2026 | tag `m2-config-freeze` at `d6cef2b` |
| M3 | All T1 to T7 runs done (raw CSV and logs) | 04/12/2026, partial (T2-05, T5-02, T7-03 below plan) | `b59f859` |
| M4 | Analysis and final draft | planned for Week 8 to 9 | – |

## Part 1. Progress table

| Scenario | Runs registered / done | Status | Raw result file | Result |
|---|---|---|---|---|
| T1-01 | 5 XGB seeds + 1 LR fit with 1,000 bootstrap draws / same, plus our LR | Complete; reproduction outside ±0.02 of the paper | `results/raw/T1-01_runs.csv` | R2, R18 |
| T1-02 | 5 paired seeds / 7 paired seeds | Complete | `results/raw/T1-01_runs.csv`, `T2-01_runs.csv` | R3 |
| T1-03 | 5 paired seeds / 5 | Complete | `results/raw/T1-03_runs.csv` | R4, R5 |
| T1-04 | 5 seeds per rule / 5 per rule | Complete | `results/raw/T1-04_runs.csv` | R6, R7, R19 |
| T1-05 | 5 paired seeds / 5 | Complete | `results/raw/T1-05_runs.csv` | R8, R20 |
| T1-06 | 5 seeds / 5 | Complete | `results/raw/T1-06_runs.csv` | R9 |
| T2-01 | 5 seeds per setting / 7 | Complete | `results/raw/T2-01_runs.csv` | R10, R22 |
| T2-02 | 5 seeds per setting / 5 | Complete | `results/raw/T2-02_runs.csv` | R10, R22 |
| T2-03 | 5 seeds per setting / 5 (raw, isotonic, Platt) | Complete | `results/raw/T1-03_runs.csv` | R4 |
| T2-04 | 5 seeds per cut-off / 5 (0.10, 0.20, 0.30 vs 0.15) | Complete | `results/raw/T2-04_runs.csv` | R10, R21 |
| T2-05 | 5 seeds per rule, shares, Wilson CI and policy / 5, shares and Wilson CI only | Partial: no lending-policy output for the percentile rule | `results/raw/T1-04_runs.csv` | R7 |
| T2-06 (new, #4) | – / 5 seeds | Complete (exploratory) | `results/raw/T2-06_runs.csv` | R10 |
| T3-01 to T3-11 | 1 valid + 1 guard case per function / 11 tests | Complete, 11/11 pass | `results/raw/T3_T4_tests.xml` | – |
| T4-01 to T4-04 | 1 case per guard + 200 generated borrows / 9 tests | Complete, 9/9 pass | `results/raw/T3_T4_tests.xml` | – |
| T4-05 | 1 review + 1 Anvil check / done | Complete, exposure documented | `results/raw/T3_T4_tests.xml` | – |
| T4-06 to T4-08 | 1 design review each / done | Complete, exposures documented (report Sect. 5.6) | – | – |
| T5-01 | 10 calls per batch size 1/10/100 / 10 per size and storage state | Complete | `results/raw/T5-01_gas_anvil.csv`, `T5-01_gas_sepolia.csv` | R11, R23 |
| T5-02 | 100 tx per function, >= 2 windows, >= 30 per window / 43 to 45 tx per function, windows of 15 and 30 cycles (#9) | Partial | `results/raw/T5-02_latency.csv` | R12, R13, R24 |
| T6-01 | 3 fresh runs / 4 Anvil runs + 1 Sepolia run (#10) | Complete, 5/5 pass | `results/raw/T6-01_runs.csv` | R14 |
| T6-02 | 3 fresh runs / 3 | Complete, 3/3 pass | `results/raw/T6-02_runs.csv` | R15 |
| T7-01 | 5 seeds, every non-empty quarter / 5 seeds, 8 quarters | Complete | `results/raw/T7-01_quarters.csv` | R16, R17, R25 |
| T7-02 | Reuse 5 Taiwan fits / 5 | Complete | `results/raw/T1-06_runs.csv` | R9 |
| T7-03 | >= 1,000 draws per shock / 1 draw per seed, 5 in total (#11) | Partial, preliminary (n = 5) | `results/raw/T1-05_runs.csv` | R8, R20 |

All runs made with the frozen configuration are in the raw files; none failed (`status = ok`). The 6 failed
Sepolia calls of latency window 1 are kept in `T5-02_latency.csv` with `ok = False` and their error.

## Hypothesis verdicts

| | Expected (Week 4) | Observed | Criterion | Verdict |
|---|---|---|---|---|
| H1 | O-XGB non-inferior to B-XGB-noPCA | ΔAUC −0.0016 [−0.0083, 0.0052], n = 7 | lower bound > −0.02 | Supported |
| H2 | Isotonic lowers Brier | ΔBrier −0.0387 [−0.0439, −0.0335], n = 5 | upper bound < 0 | Supported |
| H3 | A < B < C; C share follows prevalence | 0.006%, 0.66%, 4.26% (disjoint); C share 16 to 28%, unrelated to prevalence | both conditions | Rejected |
| H4 | More avoided, less A collateral, total collateral and bad debt ≤ uniform | 773 avoided; A 120% < 125%; 50.0 vs 44.2 bn USD; bad debt at −20%: 0.24% vs 0.19% | all four | Rejected |
| H5 | ≤ 100k gas single; ≤ 75k per wallet at 100; guards revert | 94,535; 69,252 (n = 10 each); 21/21 tests | all | Supported (Anvil) |
| H6 | Taiwan AUC in [0.7828, 0.7847] | 0.7838 [0.7817, 0.7859], n = 5 | mean in range | Supported |
| H7 | Last quarter: lower prevalence, larger calibration gap | prevalence 1.48% to 3.69%; gap 2.6 to 0.7 pp | both | Rejected |

## Six-benchmark scorecard

| Benchmark | Main result | Assessment |
|---|---|---|
| 1 Baseline | O-XGB vs reproduced PCA baseline: +0.109 [0.100, 0.119] ROC-AUC, +0.058 [0.044, 0.072] PR-AUC, n = 5 | Meaningful: far above the 0.02 margin; holds for every seed. Gain comes from removing PCA (T2-02: −0.096 with PCA), not from the KS filter |
| 2 Published results | Reproduced LR 0.615 vs 0.723; XGB+PCA 0.699 vs 0.732 in FinSurvival | Outside the registered ±0.02 (T1-01 fails). Not directly comparable: our split reserves Dec 2021 to Jun 2022 for early stopping and calibration and removes duplicate ids. Taiwan 0.784 vs BACS about 0.71: different split, not comparable |
| 3 Week 4 expectation | H1, H2, H5, H6 as expected; H3, H4, H7 rejected; latency median 25 s vs expected 7 to 15 s | Rejections were anticipated by the pilots; latency is higher because it includes one more confirmation |
| 4 Reference bound | PR-AUC 0.093 vs random 0.013; Brier 0.0163 vs constant 0.0139; set_score 94,535 gas vs 21,000 minimum; latency 25 s vs 12 s block | Ranking far above random; calibrated probabilities do not beat a constant under prevalence shift; latency about 2 blocks, consistent with receipt + 1 confirmation |
| 5 Stability | Seed SD 0.003 (n = 7); quarterly AUC 0.74 to 0.93; KS 0.10 to 0.30 not significant; rolling recalibration better in 5/5 seeds; T6 5/5 and 3/3 pass; Anvil gas identical across 10 calls | Stable across seeds, quarters and the drift-filter threshold |
| 6 Trade-offs | Rejecting tier C avoids 773/1,265 liquidations (61%) but rejects 17,393 repaid loans (18%) and locks 13% more collateral; batching 100 saves 27% gas per new write; Sepolia new storage costs about 3x Anvil; one oracle key can write all tiers | Safety bought with access and capital; on-chain cost acceptable only if only the tier is stored; centralised oracle is the main trust assumption |

## Claim–evidence table

| # | Claim | Evidence | Strength | Missing to convince reviewers |
|---|---|---|---|---|
| C1 | Removing PCA raises test ROC-AUC by 0.109 over the reproduced FinSurvival baseline; the KS drift filter keeps this accuracy and makes the validation AUC an unbiased estimate of the test AUC | R2, R3, R10, R18, R22 | Strong | Tuned hyper-parameters; another protocol (Aave V3, Compound) |
| C2 | Isotonic calibration lowers the Brier score vs raw scores, but a map fitted once is worse than a constant forecast when the liquidation rate falls; quarterly refitting removes most of the gap | R4, R5, R16, R17, R25 | Strong vs raw; Negative vs constant; Conditional for refitting (exploratory, small look-ahead) | Registered test of refitting without look-ahead |
| C3 | Tiers rank risk well (0.006%, 0.66%, 4.26%), but with the registered ratios tiering locks 13% more collateral, because tier A is almost empty | R6, R7, R8, R19, R20 | Negative, explained | Wallet-level target; policy ratios chosen on validation; >= 1,000 Monte Carlo draws |
| C4 | On-chain enforcement is cheap and correct on Anvil: 94,535 gas per tier write, 69,252 per wallet in batches of 100, 21/21 tests, 21,641/21,641 tiers in 4/4 runs, 3/3 liquidations reconcile | R11, R14, R15, R23, `T3_T4_tests.xml` | Strong on Anvil; Conditional on Sepolia (new storage about 3x, one 100-wallet run) | Full publication on a testnet or L2 |
| C5 | On Sepolia a transaction is confirmed (receipt + 1 confirmation) after a median of about 25 s, and no failure is caused by the contracts | R12, R13, R24 | Conditional: 43 to 45 tx per function, one day, public RPC | 100 tx per function over more windows; dedicated RPC |
