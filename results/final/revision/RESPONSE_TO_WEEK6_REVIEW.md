# Response to the Week 6 review (13/12/2026)

Revised version (release `v3.0-final`). Every number is produced by a script in this repository; the earlier result
files are unchanged.

| # | Review comment | What changed | Evidence |
|---|---|---|---|
| 1 | "XGB + PCA" is not the FinSurvival baseline | Renamed "XGBoost with PCA, the preprocessing FinSurvival applies to its linear models"; former RQ1 becomes a model-selection subsection | paper Sect. 3.3 |
| C1 | Run FinSurvival's XGBoost setting without PCA and report the C-index | FinSurvival's AFT model (`Prediction/xgboost_regression.R`) refitted on its own train/test files: C-index 0.779 (reported 0.745); our classifiers 0.777 / 0.774 | `experiments/finsurvival_anchor.py`, `finsurvival_anchor.json` |
| 2 | Source of the 17.43-day horizon | Converged restricted mean survival time in `Classification/get_classification_cutoff.R`, branch `legacy-classification` (commit 80c9413) of the FinSurvival code | paper Sect. 3.1, reference list |
| 3 | Present the changes as a "naive protocol" ablation | Table of common vs time-consistent choices: seed-only intervals, wallet-max tiers, labels read before complete, unequal collateral | `protocol_ablation.csv`, paper Sect. 5.2 |
| C4 | Brier decomposition and a constant forecast at the test rate | Murphy decomposition (exact, bins = distinct values), overall and per quarter; constant at the test rate added | `brier_decomposition.csv` |
| C2 | Tier at decision time (previous borrow of the same wallet; new wallets B) | Policy simulation repeated with these tiers | `tiers_timing.csv`, `policy_revision.csv` (scenario `decision_time_previous_borrow`) |
| C3 | Shock on the whole portfolio; buffer sensitivity | Portfolio-wide shock; buffers U(0,0), U(0,0.1), U(0,0.2), U(0,0.4) | `policy_revision.csv` (`shock_scope`, `buffer_max`) |
| 4 | Base model: switch to noPCA or show sensitivity | noPCA as base: tiers less separated, no gain over the uniform ratio, still better than shuffled tiers | `base_sensitivity.csv` |
| C6 | Stateful testing that favours tier changes and further borrows; sequences needed to find the v1 error | Random vs invariant designs, 10 seeds, up to 2,000 sequences, v1 and v2 | `scripts/invariant_search.py`, `invariant_search.csv` |
| C5 | FinSurvival Aave V3 tasks | Not done; listed as future work | paper Sect. 8 |
| 5 | Minor: abstract length, 0.704 vs 0.699, reference [13], "reviewer's counterexample", gas explanation, related work (Wolf, Azoulay, Ghosh), 10-12 pages | Done in the paper; AUC per quarter and reliability curves moved to `figures/Fig_A1_auc_reliability` | paper |
