"""Week 5 ML experiments (T1-01..T1-06, T2-01..T2-06, T7-01) with the frozen M2 configuration.

Run from the repository root after  python src/step1_load.py  and  python src/step2_prepare.py --seed 11:
    python experiments/run_ml.py              # everything (about 15-25 min on a laptop)
    python experiments/run_ml.py --quick      # 2 seeds, to check that it runs (about 4 min)

Every fit is written to results/raw/ in long format (one row = one run x one metric),
including failed fits (status=failed). Nothing here reads the test set to choose anything:
features, calibration maps, thresholds and recalibration windows are fitted on earlier data only.
"""

import argparse
import json
import platform
import subprocess
import sys
import traceback
from datetime import date
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp
from sklearn.decomposition import PCA
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from config import CONFIG  # noqa: E402
from sim_policy import shocks  # noqa: E402
from step2_prepare import INTERIM, NON_FEATURES  # noqa: E402
from step3_train import LR_PARAMS, bootstrap_auc, xgb  # noqa: E402
from step5_tiers import aggregate_wallets, assign, fixed_thresholds  # noqa: E402

RAW = ROOT / "results" / "raw"
SPLITS = ("train_core", "inner_val", "val", "test")
CALENDAR = {"timeOfDay", "dayOfWeek", "dayOfMonth", "dayOfYear", "quarter", "dayOfQuarter",
            "sinTimeOfDay", "cosTimeOfDay", "sinDayOfWeek", "cosDayOfWeek", "sinDayOfMonth", "cosDayOfMonth",
            "sinDayOfQuarter", "cosDayOfQuarter", "sinDayOfYear", "cosDayOfYear", "sinQuarter", "cosQuarter"}
EXPLORATORY = "exploratory (added after M2, see DEVIATIONS.md)"


def git_commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


COMMON = dict(config_id=CONFIG["version"], git_commit=git_commit(), run_date=date.today().isoformat(),
              machine=f"{platform.node()}|{platform.system()}|py{platform.python_version()}")


class Sink:
    """Collects long-format rows per scenario and writes results/raw/<scenario>_<content>.csv."""

    def __init__(self):
        self.rows = {}

    def add(self, file_stem, scenario_id, hypothesis, method, seed, metric, value, dataset="finsurvival",
            split="test", status="ok", **extra):
        self.rows.setdefault(file_stem, []).append(dict(
            scenario_id=scenario_id, hypothesis=hypothesis, method=method, seed=seed, fold=0, metric=metric,
            value=None if value is None else float(value), dataset=dataset, split=split, status=status,
            **extra, **COMMON))

    def write(self):
        RAW.mkdir(parents=True, exist_ok=True)
        for stem, rows in self.rows.items():
            pd.DataFrame(rows).to_csv(RAW / f"{stem}.csv", index=False)
            print(f"wrote results/raw/{stem}.csv ({len(rows)} rows)")


def ece(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        mask = idx == b
        if mask.any():
            total += mask.mean() * abs(p[mask].mean() - y[mask].mean())
    return total


def signlog(a):
    return np.sign(a) * np.log1p(np.abs(a))


# ------------------------------------------------------------------ FinSurvival models
def load_fin():
    frames = {s: pd.read_parquet(INTERIM / f"fin_{s}.parquet") for s in SPLITS}
    all_cols = [c for c in frames["train_core"].columns if c not in NON_FEATURES]
    # KS statistic of every numeric feature, train_core vs inner_val (never the test set)
    ks = {}
    for c in all_cols:
        left, right = frames["train_core"][c].dropna(), frames["inner_val"][c].dropna()
        if left.nunique() > 1 or right.nunique() > 1:
            ks[c] = float(ks_2samp(left, right, method="asymp").statistic)
    return frames, all_cols, ks


def feature_set(name, all_cols, ks):
    if name == "ALL":
        return all_cols
    threshold = {"KS010": 0.10, "KS015": 0.15, "KS020": 0.20, "KS030": 0.30, "KS015_NOCAL": 0.15}[name]
    keep = [c for c in all_cols if ks.get(c, 0.0) < threshold]
    if name.endswith("NOCAL"):
        keep = [c for c in keep if c not in CALENDAR and not c.startswith("isWeekend")]
    return keep


# method -> (feature set, algorithm, PCA)
METHODS = {
    "B_LR": ("ALL", "LR", True), "O_LR": ("KS015", "LR", False),
    "B_XGB": ("ALL", "XGB", True), "B_XGB_noPCA": ("ALL", "XGB", False), "O_XGB": ("KS015", "XGB", False),
    "O_XGB_PCA": ("KS015", "XGB", True),
    "O_XGB_ks010": ("KS010", "XGB", False), "O_XGB_ks020": ("KS020", "XGB", False),
    "O_XGB_ks030": ("KS030", "XGB", False), "O_XGB_nocal": ("KS015_NOCAL", "XGB", False),
}


def fit(method, seed, frames, all_cols, ks):
    fset, algo, use_pca = METHODS[method]
    cols = feature_set(fset, all_cols, ks)
    x = {s: frames[s][cols].replace([np.inf, -np.inf], 0).to_numpy(dtype=float) for s in SPLITS}
    y = {s: frames[s].label.to_numpy() for s in SPLITS}
    if algo == "LR":
        x = {s: signlog(a) for s, a in x.items()}
    if use_pca or algo == "LR":
        scaler = StandardScaler().fit(x["train_core"])
        x = {s: scaler.transform(a) for s, a in x.items()}
    if use_pca:
        pca = PCA(n_components=CONFIG["models"]["pca_variance"], svd_solver="full").fit(x["train_core"])
        x = {s: pca.transform(a) for s, a in x.items()}
    if algo == "LR":
        model = LogisticRegression(**LR_PARAMS).fit(x["train_core"], y["train_core"])
    else:
        model = xgb(seed, y["train_core"])
        model.fit(x["train_core"], y["train_core"], eval_set=[(x["inner_val"], y["inner_val"])], verbose=False)
    scores = {s: model.predict_proba(x[s])[:, 1] for s in SPLITS[1:]}
    return scores, y, len(cols), model, cols


# ------------------------------------------------------------------ main
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="two seeds only, to test the pipeline")
    args = parser.parse_args()
    seeds_main = CONFIG["seeds"]["main"][:2] if args.quick else CONFIG["seeds"]["main"]
    seeds_h1 = CONFIG["seeds"]["h1"][:2] if args.quick else CONFIG["seeds"]["h1"]
    sink, started = Sink(), perf_counter()
    frames, all_cols, ks = load_fin()
    meta = dict(n_features_all=len(all_cols), prevalence={s: float(frames[s].label.mean()) for s in SPLITS},
                n={s: len(frames[s]) for s in SPLITS},
                n_dropped={k: len(all_cols) - len(feature_set(k, all_cols, ks))
                           for k in ("KS010", "KS015", "KS020", "KS030", "KS015_NOCAL")})
    print("features:", meta["n_features_all"], "dropped:", meta["n_dropped"])

    plan = ([("B_LR", s) for s in CONFIG["seeds"]["lr"]] + [("O_LR", s) for s in CONFIG["seeds"]["lr"]]
            + [("B_XGB", s) for s in seeds_main] + [("B_XGB_noPCA", s) for s in seeds_h1]
            + [("O_XGB", s) for s in seeds_h1] + [("O_XGB_PCA", s) for s in seeds_main]
            + [(m, s) for m in ("O_XGB_ks010", "O_XGB_ks020", "O_XGB_ks030", "O_XGB_nocal") for s in seeds_main])
    o_scores, shap_rows = {}, []
    for k, (method, seed) in enumerate(plan, 1):
        t0 = perf_counter()
        scenario = ("T2-02" if method == "O_XGB_PCA" else "T2-04" if "_ks0" in method
                    else "T2-06" if method == "O_XGB_nocal" else "T1-01")
        stem = {"T1-01": "T1-01_runs", "T2-02": "T2-02_runs", "T2-04": "T2-04_runs", "T2-06": "T2-06_runs"}[scenario]
        hyp = {"T1-01": "H1", "T2-02": "H1", "T2-04": "H1", "T2-06": EXPLORATORY}[scenario]
        try:
            scores, y, n_feat, model, cols = fit(method, seed, frames, all_cols, ks)
        except Exception as error:
            sink.add(stem, scenario, hyp, method, seed, "test_roc_auc", None, status="failed",
                     note=str(error)[:200])
            traceback.print_exc()
            continue
        vals = dict(test_roc_auc=roc_auc_score(y["test"], scores["test"]),
                    val_roc_auc=roc_auc_score(y["val"], scores["val"]),
                    inner_val_roc_auc=roc_auc_score(y["inner_val"], scores["inner_val"]),
                    test_pr_auc=average_precision_score(y["test"], scores["test"]),
                    val_pr_auc=average_precision_score(y["val"], scores["val"]))
        vals["val_test_gap"] = vals["val_roc_auc"] - vals["test_roc_auc"]
        vals["n_features"] = n_feat
        vals["fit_seconds"] = perf_counter() - t0
        for metric, value in vals.items():
            sink.add(stem, scenario, hyp, method, seed, metric, value,
                     split="val" if metric.startswith(("val_roc", "val_pr")) else "test")
        if method.endswith("_LR"):                     # deterministic fit: spread from 1,000 test bootstrap draws
            boot = bootstrap_auc(y["test"], scores["test"], seed)
            sink.add(stem, scenario, hyp, method, seed, "test_roc_auc_bootstrap_sd", boot["sd"])
            sink.add(stem, scenario, hyp, method, seed, "test_roc_auc_bootstrap_ci_low", boot["ci95"][0])
            sink.add(stem, scenario, hyp, method, seed, "test_roc_auc_bootstrap_ci_high", boot["ci95"][1])
        if method in ("O_XGB", "B_XGB_noPCA"):         # T2-01 = drift filter removed, same fits
            for metric in ("test_roc_auc", "val_test_gap", "test_pr_auc"):
                sink.add("T2-01_runs", "T2-01", "H1", method, seed, metric, vals[metric])
        if method == "O_XGB":
            o_scores[seed] = scores
            booster = model.get_booster()
            sample = frames["test"].sample(n=CONFIG["calibration"]["shap_rows"], random_state=seed)
            from xgboost import DMatrix
            contrib = booster.predict(DMatrix(sample[cols].replace([np.inf, -np.inf], 0).to_numpy(dtype=float)),
                                      pred_contribs=True, iteration_range=(0, model.best_iteration + 1))
            imp = pd.Series(np.abs(contrib[:, :-1]).mean(axis=0), index=cols).sort_values(ascending=False)
            for rank, (feat, val) in enumerate(imp.head(15).items(), 1):
                shap_rows.append(dict(scenario_id="T1-01", seed=seed, feature=feat, mean_abs_shap=val,
                                      rank=rank, calendar=feat in CALENDAR, **COMMON))
        print(f"[{k}/{len(plan)}] {method} seed {seed}: test AUC {vals['test_roc_auc']:.4f} "
              f"({perf_counter() - t0:.0f}s)")

    # ---------------- calibration (T1-03 / T2-03), tiers (T1-04 / T2-05), policy (T1-05), quarters (T7-01)
    val_base, test_base = frames["val"], frames["test"]
    quarters = test_base.timestamp.dt.tz_localize(None).dt.to_period("Q").astype(str)
    for seed in seeds_main:
        if seed not in o_scores:
            continue
        pv, pt = o_scores[seed]["val"], o_scores[seed]["test"]
        yv, yt = val_base.label.to_numpy(), test_base.label.to_numpy()
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(pv, yv)
        eps = np.finfo(np.float32).eps
        lv, lt = (np.log(np.clip(a, eps, 1 - eps) / (1 - np.clip(a, eps, 1 - eps))).reshape(-1, 1) for a in (pv, pt))
        platt = LogisticRegression(C=np.inf).fit(lv, yv)
        cal = dict(raw=pt, isotonic=iso.predict(pt), platt=platt.predict_proba(lt)[:, 1],
                   constant_val_prevalence=np.full(len(pt), yv.mean()))
        for name, p in cal.items():
            hyp = "H2" if name in ("raw", "isotonic") else "H2 (comparator)"
            for metric, value in (("test_brier", brier_score_loss(yt, p)), ("test_ece", ece(yt, p)),
                                  ("test_mean_prediction", p.mean())):
                sink.add("T1-03_runs", "T1-03", hyp, name, seed, metric, value)
        sink.add("T1-03_runs", "T1-03", "reference", "observed", seed, "test_prevalence", yt.mean())

        # tiers: fixed cutoffs and percentile cutoffs chosen on validation (isotonic p)
        v = pd.DataFrame({"p": iso.predict(pv), "label": yv})
        t = pd.DataFrame({"p": cal["isotonic"], "label": yt, "user": test_base.user.to_numpy()})
        fixed, _ = fixed_thresholds(v, CONFIG["tiers"]["min_C_multiple"])
        relaxed = False
        if fixed is None:
            fixed, _ = fixed_thresholds(v, CONFIG["tiers"]["fallback_C_multiple"])
            relaxed = True
        perc = tuple(float(q) for q in v.p.quantile(CONFIG["tiers"]["percentile_cutoffs"]))
        for rule, cut in (("fixed", fixed), ("percentile", perc)):
            if cut is None:
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, "feasible", 0, status="infeasible")
                continue
            sink.add("T1-04_runs", "T1-04", "H3", rule, seed, "tau_A", cut[0], split="val")
            sink.add("T1-04_runs", "T1-04", "H3", rule, seed, "tau_C", cut[1], split="val")
            sink.add("T1-04_runs", "T1-04", "H3", rule, seed, "relaxed_C_multiple", float(relaxed and rule == "fixed"),
                     split="val")
            tier = assign(t.p.to_numpy(), cut)
            for level, name in ((1, "A"), (2, "B"), (3, "C")):
                m = tier == level
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, f"loan_n_{name}", m.sum())
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, f"loan_pos_{name}", yt[m].sum())
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, f"loan_share_{name}", m.mean())
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, f"loan_rate_{name}",
                         yt[m].mean() if m.any() else None)
            wallets = aggregate_wallets(t)
            wt = assign(wallets.p.to_numpy(), cut)
            for level, name in ((1, "A"), (2, "B"), (3, "C")):
                m = wt == level
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, f"wallet_share_{name}", m.mean())
                sink.add("T1-04_runs", "T1-04", "H3", rule, seed, f"wallet_rate_{name}",
                         wallets.label.to_numpy()[m].mean() if m.any() else None)
            if rule != "fixed":
                continue
            # quarterly tier shares (T7-01 / H3 second condition)
            for q in sorted(set(quarters)):
                mq = (quarters == q).to_numpy()
                sink.add("T7-01_quarters", "T7-01", "H3", "fixed_tiers", seed, "share_C", (tier[mq] == 3).mean(),
                         period=q)

            # policy (T1-05, H4): realised labels and the registered price-shock simulation
            amount = test_base.amountUSD.to_numpy(dtype=float)
            priced = np.isfinite(amount) & (amount > 0)
            order = np.argsort(test_base.id.to_numpy(), kind="stable")
            buffers_all = np.zeros(len(t))
            buffers_all[order] = np.random.default_rng(11).uniform(0, 0.20, size=len(order))
            policies = {
                "uniform": (np.ones(len(t), bool), np.full(len(t), 1.25), np.full(len(t), 1.212)),
                "tiered": (tier != 3, np.select([tier == 1, tier == 2], [1.20, 1.50], 0),
                           np.where(tier == 1, 1.10, 1.30)),
                "tiered_alt": (np.ones(len(t), bool), np.select([tier == 1, tier == 2], [1.15, 1.25], 1.50),
                               np.select([tier == 1, tier == 2], [1.10, 1.212], 1.30)),
            }
            for name, (accepted, initial, maintenance) in policies.items():
                hyp = "H4" if name != "tiered_alt" else EXPLORATORY
                usd = np.where(priced, amount, 0)
                vals = dict(accepted=accepted.sum(), avoided_liquidations=(~accepted & (yt == 1)).sum(),
                            good_loans_rejected=(~accepted & (yt == 0)).sum(),
                            collateral_locked_usd_bn=(usd * initial)[accepted].sum() / 1e9,
                            collateral_per_debt_tier_A=initial[tier == 1].mean() if (tier == 1).any() else None)
                for metric, value in vals.items():
                    sink.add("T1-05_runs", "T1-05", hyp, name, seed, metric, value)
                idx = np.flatnonzero(accepted & priced)
                for row in shocks(amount[idx], initial[idx], maintenance[idx], buffers_all[idx]):
                    s = f"{int(round(row['shock'] * 100))}pct"
                    sink.add("T1-05_runs", "T1-05", hyp, name, seed, f"liquidated_share_{s}",
                             row["liquidations_per_accepted_loan"])
                    sink.add("T1-05_runs", "T1-05", hyp, name, seed, f"bad_debt_share_{s}",
                             row["bad_debt_per_accepted_debt"])

        # quarterly calibration: static isotonic vs rolling recalibration (exploratory) vs constants (T7-01)
        order_q = sorted(set(quarters))
        prev_p, prev_y = pv, yv                         # first test quarter is recalibrated on validation
        for q in order_q:
            mq = (quarters == q).to_numpy()
            if not mq.any():
                continue
            yq, raw_q = yt[mq], pt[mq]
            rolling = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(prev_p, prev_y)
            preds = dict(static_isotonic=cal["isotonic"][mq], rolling_isotonic=rolling.predict(raw_q),
                         constant_val_prevalence=np.full(mq.sum(), yv.mean()),
                         constant_prev_period=np.full(mq.sum(), prev_y.mean()))
            sink.add("T7-01_quarters", "T7-01", "H7", "observed", seed, "prevalence", yq.mean(), period=q,
                     n=int(mq.sum()))
            if 0 < yq.sum() < len(yq):
                sink.add("T7-01_quarters", "T7-01", "H7", "O_XGB", seed, "roc_auc", roc_auc_score(yq, raw_q),
                         period=q)
            for name, p in preds.items():
                hyp = "H7" if name.startswith(("static", "constant_val")) else EXPLORATORY
                sink.add("T7-01_quarters", "T7-01", hyp, name, seed, "brier", brier_score_loss(yq, p), period=q)
                sink.add("T7-01_quarters", "T7-01", hyp, name, seed, "ece", ece(yq, p), period=q)
                sink.add("T7-01_quarters", "T7-01", hyp, name, seed, "mean_prediction", p.mean(), period=q)
            prev_p, prev_y = raw_q, yq

    # ---------------- Taiwan (T1-06, H6)
    tw = {s: pd.read_parquet(INTERIM / f"taiwan_{s}.parquet") for s in ("train_core", "val", "test")}
    cols = tw["train_core"].columns.difference(["id", "label"], sort=False).tolist()
    for seed in seeds_main:
        train, inner = train_test_split(tw["train_core"], test_size=0.10, stratify=tw["train_core"].label,
                                        random_state=seed)
        model = xgb(seed, train.label)
        model.fit(train[cols], train.label, eval_set=[(inner[cols], inner.label)], verbose=False)
        p_val, p_test = model.predict_proba(tw["val"][cols])[:, 1], model.predict_proba(tw["test"][cols])[:, 1]
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(p_val, tw["val"].label)
        yt = tw["test"].label.to_numpy()
        for metric, value in (("test_roc_auc", roc_auc_score(yt, p_test)),
                              ("test_pr_auc", average_precision_score(yt, p_test)),
                              ("test_brier_raw", brier_score_loss(yt, p_test)),
                              ("test_brier_isotonic", brier_score_loss(yt, iso.predict(p_test))),
                              ("test_ece_raw", ece(yt, p_test)), ("test_ece_isotonic", ece(yt, iso.predict(p_test)))):
            sink.add("T1-06_runs", "T1-06", "H6", "O_XGB", seed, metric, value, dataset="taiwan_uci350")
    x = {s: signlog(tw[s][cols].to_numpy(dtype=float)) for s in tw}
    scaler = StandardScaler().fit(x["train_core"])
    lr = LogisticRegression(**LR_PARAMS).fit(scaler.transform(x["train_core"]), tw["train_core"].label)
    p_test = lr.predict_proba(scaler.transform(x["test"]))[:, 1]
    sink.add("T1-06_runs", "T1-06", "H6", "LR", CONFIG["seeds"]["lr"][0], "test_roc_auc",
             roc_auc_score(tw["test"].label, p_test), dataset="taiwan_uci350")

    sink.write()
    if shap_rows:
        pd.DataFrame(shap_rows).to_csv(RAW / "T1-01_shap_top15.csv", index=False)
    meta["elapsed_minutes"] = round((perf_counter() - started) / 60, 1)
    meta.update(COMMON)
    (ROOT / "results" / "processed").mkdir(parents=True, exist_ok=True)
    (ROOT / "results" / "processed" / "ml_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"Done in {meta['elapsed_minutes']} min")


if __name__ == "__main__":
    main()
