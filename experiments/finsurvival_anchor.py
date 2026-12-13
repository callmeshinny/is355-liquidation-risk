"""Anchor to FinSurvival (review item C1) and the immature-label ablation.

Run from the repository root after src/step1_load.py, src/step2_prepare.py --seed 11 and
experiments/run_final.py (it reads results/final/predictions.parquet):
    python experiments/finsurvival_anchor.py          # about 5 to 10 min on a laptop

Part A (C1). FinSurvival evaluates time-to-event models with the C-index on its own split (train up to
2022-07-01, test after it). Its XGBoost model (Prediction/xgboost_regression.R in the FinSurvival code) is an
AFT model (survival:aft, logistic, max_depth 3, eta 0.01, 1,000 rounds) without PCA. We fit the same model on
the same split with our 147 features and report Harrell's C-index on the FinSurvival test rows, next to the
C-index of our 17.43-day classifiers (seed-mean score, higher score = earlier liquidation).

Part B (ablation). A common protocol calibrates on the most recent data with labels read as they look on the
calibration date, so loans whose 17.43-day window is still open count as "not liquidated". We refit the
calibration map, the tier cut-offs and the quarterly updates that way and compare with the time-consistent
versions in predictions.parquet.

Outputs (results/final/revision/):
    finsurvival_anchor.json   C-indices, checks and the ablation numbers
"""

import json
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.isotonic import IsotonicRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "analysis"))
from config import CONFIG  # noqa: E402
from run_ml import fit, load_fin  # noqa: E402
from step2_prepare import encode  # noqa: E402
from revision_experiments import assign, choose_cut  # noqa: E402

FINAL = json.loads((ROOT / "configs" / "final.json").read_text(encoding="utf-8"))
INTERIM = ROOT / "data" / "interim"
OUT = ROOT / "results" / "final" / "revision"
H = pd.Timedelta(days=CONFIG["label"]["horizon_days"])
TEST_START = pd.Timestamp(FINAL["test_start"], tz="UTC")
VAL_START = pd.Timestamp("2022-04-02", tz="UTC")
EPS = 1e-6
AFT = dict(objective="survival:aft", eval_metric="aft-nloglik", aft_loss_distribution="logistic",
           aft_loss_distribution_scale=1.0, max_depth=3, eta=0.01, tree_method="hist", verbosity=0)


def harrell_c(time, event, risk):
    """Harrell's C: pairs (i, j) with event_i and time_j > time_i; concordant if risk_i > risk_j, ties count 1/2."""
    time, event, risk = np.asarray(time, float), np.asarray(event, bool), np.asarray(risk, float)
    order = np.argsort(-time, kind="mergesort")
    t, e = time[order], event[order]
    r = np.unique(risk, return_inverse=True)[1][order] + 1
    size = r.max() + 1
    tree = np.zeros(size + 1, np.int64)

    def add(i):
        while i <= size:
            tree[i] += 1
            i += i & -i

    def below(i):  # number of processed items with rank <= i
        s = 0
        while i > 0:
            s += tree[i]
            i -= i & -i
        return s

    conc = ties = pairs = 0.0
    processed, k, n = 0, 0, len(t)
    while k < n:
        g = k
        while g < n and t[g] == t[k]:
            g += 1
        for i in range(k, g):
            if e[i] and processed:
                lo, le = below(r[i] - 1), below(r[i])
                conc += lo
                ties += le - lo
                pairs += processed
        for i in range(k, g):
            add(r[i])
        processed += g - k
        k = g
    return float((conc + 0.5 * ties) / pairs) if pairs else float("nan")


def brier(y, p):
    return float(np.mean((p - y) ** 2))


def logloss(y, p):
    p = np.clip(p, EPS, 1 - EPS)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def main():
    started = perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    frames, all_cols, ks = load_fin()
    for s in frames:
        frames[s] = frames[s].assign(timestamp=pd.to_datetime(frames[s].timestamp, utc=True))

    # raw FinSurvival rows (its own train/test files), cleaned as in step2: conflicting duplicate ids removed
    raw = []
    for part in ("train", "test"):
        f = pd.read_parquet(INTERIM / f"finsurvival_{part}.parquet")
        raw.append(f.assign(fs_split=part))
    raw = pd.concat(raw, ignore_index=True)
    n_raw = len(raw)
    raw = raw.loc[~raw.id.duplicated(keep=False)].reset_index(drop=True)
    ts = raw.timestamp
    raw["timestamp"] = pd.to_datetime(ts, unit="s", utc=True) if pd.api.types.is_numeric_dtype(ts) \
        else pd.to_datetime(ts, utc=True)
    raw = raw[raw.timeDiff.notna() & raw.status.notna()].reset_index(drop=True)
    prep = json.loads((ROOT / "results" / "pilot_data.json").read_text(encoding="utf-8"))
    x = encode(raw, prep["numeric_features"], prep["categorical_levels"])
    missing = [c for c in all_cols if c not in x.columns]
    x = x.reindex(columns=all_cols, fill_value=0).replace([np.inf, -np.inf], 0)
    print(f"raw rows {n_raw}, kept {len(raw)}, features {x.shape[1]} (missing {len(missing)})")

    tr, te = (raw.fs_split == "train").to_numpy(), (raw.fs_split == "test").to_numpy()
    days = raw.timeDiff.to_numpy(float) / 86400
    status = raw.status.to_numpy().astype(int)

    # ---------------- Part A: FinSurvival XGBoost (AFT, no PCA) on the FinSurvival split
    t0 = perf_counter()
    dtrain = xgb.DMatrix(x[tr].to_numpy(float))
    dtrain.set_float_info("label_lower_bound", np.maximum(days[tr], 1e-6))
    dtrain.set_float_info("label_upper_bound", np.where(status[tr] == 1, np.maximum(days[tr], 1e-6), np.inf))
    bst = xgb.train(AFT, dtrain, num_boost_round=1000, evals=[(dtrain, "train")],
                    early_stopping_rounds=50, verbose_eval=False)
    pred_time = bst.predict(xgb.DMatrix(x[te].to_numpy(float)),
                            iteration_range=(0, bst.best_iteration + 1))
    c_aft = harrell_c(days[te], status[te], -pred_time)
    print(f"AFT C-index on FinSurvival test: {c_aft:.4f} ({perf_counter() - t0:.0f}s)")

    # our classifiers (trained on train_core with the 17.43-day label), scored on every raw row from VAL_START
    late = (raw.timestamp >= VAL_START).to_numpy()
    seeds = json.loads((ROOT / "results" / "final" / "run_meta.json").read_text(encoding="utf-8"))["seeds"]
    scores = {}
    for m in ("B_XGB_noPCA", "O_XGB"):
        runs = []
        for seed in seeds:
            _, _, _, model, cols = fit(m, seed, frames, all_cols, ks)
            runs.append(model.predict_proba(x.loc[late, cols].to_numpy(float))[:, 1])
            print(f"  {m} seed {seed} done")
        scores[m] = np.mean(runs, axis=0)
    idx_late = np.flatnonzero(late)
    te_late = te[late]
    ours = set(frames["test"].id)
    in_ours = raw.id[late].isin(ours).to_numpy()
    anchor = dict(
        finsurvival_reported_c_index_xgboost=0.745,
        finsurvival_split="train: timestamp <= 2022-07-01; test: after 2022-07-01 (FinSurvival files as released)",
        aft_settings=AFT | dict(rounds=1000, early_stopping_rounds=50, best_iteration=int(bst.best_iteration)),
        n_train=int(tr.sum()), n_test=int(te.sum()), test_events=int(status[te].sum()),
        c_index_aft_noPCA_finsurvival_test=c_aft,
        c_index_aft_noPCA_our_labelled_test=harrell_c(days[te][raw.id[te].isin(ours).to_numpy()],
                                                      status[te][raw.id[te].isin(ours).to_numpy()],
                                                      -pred_time[raw.id[te].isin(ours).to_numpy()]),
    )
    for m, s in scores.items():
        sel = te_late
        anchor[f"c_index_{m}_classifier_finsurvival_test"] = harrell_c(days[idx_late][sel], status[idx_late][sel], s[sel])
        sel = te_late & in_ours
        anchor[f"c_index_{m}_classifier_our_labelled_test"] = harrell_c(days[idx_late][sel], status[idx_late][sel], s[sel])

    # consistency with run_final.py: same seed-mean O_XGB score on our test observations
    pred = pd.read_parquet(ROOT / "results" / "final" / "predictions.parquet")
    chk = pd.DataFrame(dict(obs_id=raw.id[late].to_numpy(), s=scores["O_XGB"])).merge(
        pred[["obs_id", "score_O_XGB"]], on="obs_id")
    anchor["check_max_abs_diff_vs_predictions"] = float((chk.s - chk.score_O_XGB).abs().max())
    anchor["check_rows_matched"] = len(chk)

    # ---------------- Part B: calibration on labels read before they are complete
    pool = raw.loc[late, ["id", "timestamp", "timeDiff", "status"]].reset_index(drop=True)
    pool["s"] = scores["O_XGB"]
    pool["event_at"] = pool.timestamp + pd.to_timedelta(pool.timeDiff, unit="s")
    final_label = (pool.status.eq(1) & pool.timeDiff.le(H.total_seconds())).astype(int)

    def seen_at(rows, when):
        return (rows.status.eq(1) & rows.timeDiff.le(H.total_seconds()) & rows.event_at.le(when)).astype(int)

    test = pred[pred.split == "test"].set_index("obs_id")
    tpool = pool.set_index("id").loc[test.index]
    yt, st = test.label.to_numpy(), tpool.s.to_numpy()
    tq = test.issued_at.dt.tz_localize(None).dt.to_period("Q").astype(str).to_numpy()

    cal = pool[(pool.timestamp >= VAL_START) & (pool.timestamp < TEST_START)]
    y_seen = seen_at(cal, TEST_START).to_numpy()
    y_true = final_label[cal.index].to_numpy()
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(cal.s, y_seen)
    p_naive = iso.predict(st)
    cut = choose_cut(iso.predict(cal.s), y_seen)
    tier_naive = assign(p_naive, cut)

    p_roll = np.empty(len(test))
    for q in sorted(set(tq)):
        start = pd.Period(q, "Q").start_time.tz_localize("UTC")
        win = pool[(pool.timestamp >= start - pd.Timedelta(days=FINAL["update_window_days"])) & (pool.timestamp < start)]
        r = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(win.s, seen_at(win, start))
        p_roll[tq == q] = r.predict(st[tq == q])

    tier_tc = test.tier.map({"A": 1, "B": 2, "C": 3}).to_numpy()

    def tiers(t):
        return " / ".join(f"{(t == k).mean():.3f}:{yt[t == k].mean():.4f}" for k in (1, 2, 3))

    abl = {
        "validation labels counted as 0 although still open": dict(
            common=f"{int((y_true - y_seen).sum())} of {int(y_true.sum())} label-1 in 2022-04-02..2022-07-01",
            time_consistent="window ends 17.43 days before the test start; no open labels"),
        "Brier, map fitted once": dict(common=f"{brier(yt, p_naive):.4f}",
                                       time_consistent=f"{brier(yt, test.p_static.to_numpy()):.4f}"),
        "log loss, map fitted once": dict(common=f"{logloss(yt, p_naive):.4f}",
                                          time_consistent=f"{logloss(yt, test.p_static.to_numpy()):.4f}"),
        "Brier, quarterly update": dict(common=f"{brier(yt, p_roll):.4f}",
                                        time_consistent=f"{brier(yt, test.p_quarterly_update.to_numpy()):.4f}"),
        "log loss, quarterly update": dict(common=f"{logloss(yt, p_roll):.4f}",
                                           time_consistent=f"{logloss(yt, test.p_quarterly_update.to_numpy()):.4f}"),
        "mean predicted vs observed test rate": dict(
            common=f"{p_naive.mean():.4f} (once) / {p_roll.mean():.4f} (quarterly) vs {yt.mean():.4f}",
            time_consistent=f"{test.p_static.mean():.4f} / {test.p_quarterly_update.mean():.4f} vs {yt.mean():.4f}"),
        "tier share:rate A / B / C": dict(common=f"{tiers(tier_naive)} (cut-offs {cut[0]:.3f}, {cut[1]:.3f})",
                                          time_consistent=tiers(tier_tc)),
    }
    out = dict(anchor=anchor, immature_label_ablation=abl,
               elapsed_minutes=round((perf_counter() - started) / 60, 1))
    (OUT / "finsurvival_anchor.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
