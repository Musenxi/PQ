#!/usr/bin/env python3
"""FORMAL RETRAIN READ — 2026-12-03 (frozen before running).

Data: 14 days of recorder features, 2026-11-19 -> 2026-12-02
  (8 canonical TASK-003/004 files + 6 TASK-009 local extractions).
Splits: primary train-end 1795910400 (train 11-19..28, test 11-29..12-02);
        robustness fold 1795824000 (train 11-19..27, test 11-28..12-02).
Engines: v1 LightGBM, v2 residual LightGBM (init_score from analytic fair),
         v1-features XGBoost (promised second engine, 2026-11-27).

Frozen bar (per band, primary fold, gap 0.05, ONE trade per window):
  win-share-minus-price >= +0.02 AND per-window sim PnL > 0, else stop.
Bands computed for both the pre-registered [0.20, 0.60] and the
calibration-only-positive [0.60, 0.80], so lizi picks the judgment band
with numbers in hand. CIs are window-block bootstrap (2000 reps).
"""
import glob
import json
import math
import sys

import numpy as np
import pandas as pd

BASE_FEATURES = [
    "offset_s", "move", "sigma_1s", "n_prints_900", "twap_margin",
    "early_max_abs_move_120", "early_move_120",
    "up_bid_depth", "up_ask_depth", "book_imbalance", "spread", "lt_up",
]
FEE_RATE = 0.05
STAKE = 5.0
GAP = 0.05
NBOOT = 2000
SEED = 7


def norm_cdf(z):
    return 0.5 * (1.0 + np.array([math.erf(v / math.sqrt(2.0)) for v in z]))


def logit(p):
    return np.log(p / (1 - p))


def load_all():
    pats = [
        "/home/hatch/workspace/PQ-push/commander/results/TASK-004-features-*.csv",
        "/home/hatch/workspace/PQ-push/commander/results/TASK-003-features-Ju_Cue_JP2_Bot.csv",
        "/home/hatch/workspace/PQ-push/commander/results/TASK-009-features-*-local.csv",
    ]
    files = sorted({f for p in pats for f in glob.glob(p)})
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df = df[df["label_up"].notna()].copy()
    df["label_up"] = df["label_up"].astype(int)
    n0 = len(df)
    df = df.drop_duplicates(subset=["slug", "offset_s"], keep="first")
    df = df.sort_values(["window_start", "offset_s"]).reset_index(drop=True)
    spot = df["spot_now"].replace(0, np.nan)
    denom = df["sigma_1s"] * spot * np.sqrt(df["tau_s"] + 60.0)
    df["z_move"] = df["move"] / denom.replace(0, np.nan)
    df["rel_move"] = df["move"] / spot
    df["rel_twap_margin"] = df["twap_margin"] / spot
    df["p0"] = norm_cdf(df["z_move"].fillna(0.0).to_numpy()).clip(1e-4, 1 - 1e-4)
    return df, files, n0


FEATS_V1 = BASE_FEATURES + ["z_move", "rel_move", "rel_twap_margin"]
FEATS_V2 = FEATS_V1 + ["p0"]


def fit_v1(tr, va):
    import lightgbm as lgb
    m = lgb.LGBMClassifier(n_estimators=600, learning_rate=0.05, num_leaves=31,
                           min_child_samples=50, subsample=0.8, colsample_bytree=0.8,
                           random_state=SEED, verbose=-1)
    m.fit(tr[FEATS_V1], tr["label_up"], eval_set=[(va[FEATS_V1], va["label_up"])],
          callbacks=[lgb.early_stopping(60, verbose=False)])
    return lambda X: m.predict_proba(X[FEATS_V1])[:, 1]


def fit_v2(tr, va):
    import lightgbm as lgb
    dtr = lgb.Dataset(tr[FEATS_V2], label=tr["label_up"], init_score=logit(tr["p0"]))
    dva = lgb.Dataset(va[FEATS_V2], label=va["label_up"], init_score=logit(va["p0"]), reference=dtr)
    params = {"objective": "binary", "learning_rate": 0.05, "num_leaves": 31,
              "min_data_in_leaf": 50, "feature_fraction": 0.8, "bagging_fraction": 0.8,
              "bagging_freq": 1, "seed": SEED, "verbose": -1}
    b = lgb.train(params, dtr, num_boost_round=600, valid_sets=[dva],
                  callbacks=[lgb.early_stopping(60, verbose=False)])
    return lambda X: 1.0 / (1.0 + np.exp(-(logit(X["p0"].to_numpy()) + b.predict(X[FEATS_V2], raw_score=True))))


def fit_xgb(tr, va):
    import xgboost as xgb
    m = xgb.XGBClassifier(n_estimators=600, learning_rate=0.05, max_depth=5,
                          min_child_weight=50, subsample=0.8, colsample_bytree=0.8,
                          random_state=SEED, early_stopping_rounds=60)
    m.fit(tr[FEATS_V1], tr["label_up"], eval_set=[(va[FEATS_V1], va["label_up"])], verbose=False)
    return lambda X: m.predict_proba(X[FEATS_V1])[:, 1]


def logloss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def per_window_trades(test, p_up):
    """One trade per window: the row+side with the largest edge >= GAP."""
    d = test.copy()
    d["p_up"] = p_up
    d = d[d["up_ask"].notna() & d["down_ask"].notna()].copy()
    d["edge_up"] = d["p_up"] - d["up_ask"]
    d["edge_dn"] = (1 - d["p_up"]) - d["down_ask"]
    d["edge"] = np.maximum(d["edge_up"], d["edge_dn"])
    d["side_up"] = d["edge_up"] >= d["edge_dn"]
    best = d.sort_values("edge", ascending=False).groupby("slug").head(1)
    tr = best[best["edge"] >= GAP].copy()
    tr["ask"] = np.where(tr["side_up"], tr["up_ask"], tr["down_ask"])
    tr["win"] = (tr["label_up"] == 1) == tr["side_up"]
    shares = STAKE / tr["ask"]
    fee = shares * FEE_RATE * tr["ask"] * (1 - tr["ask"])
    tr["pnl"] = np.where(tr["win"], shares, 0.0) - STAKE - fee
    return tr


def boot_ci_windows(per_win, stat, rng):
    """per_win: DataFrame with one row per test window, stat(col) -> scalar.
    Resample windows (block bootstrap), return (lo, hi)."""
    vals = per_win["pnl_w"].to_numpy() if stat == "pnl" else per_win["win_minus_ask"].to_numpy()
    vals = vals[~np.isnan(vals)]
    if len(vals) < 10:
        return None
    n = len(vals)
    boots = [vals[rng.integers(0, n, n)].mean() for _ in range(NBOOT)]
    return [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]


def evaluate(df, train_end):
    train = df[df["window_start"] < train_end]
    test = df[df["window_start"] >= train_end]
    cut = train["window_start"].quantile(0.8)
    tr_in = train[train["window_start"] <= cut]
    va_in = train[train["window_start"] > cut]
    rng = np.random.default_rng(SEED)

    ev = test[test["up_mid"].notna()].copy()
    out = {
        "train_end": train_end,
        "train_rows": int(len(train)), "test_rows": int(len(test)),
        "train_windows": int(train["slug"].nunique()),
        "test_windows": int(test["slug"].nunique()),
        "logloss_market_mid": logloss(ev["up_mid"].to_numpy(), ev["label_up"].to_numpy()),
        "logloss_fair_p0": logloss(ev["p0"].to_numpy(), ev["label_up"].to_numpy()),
        "logloss_coin": logloss(np.full(len(ev), 0.5), ev["label_up"].to_numpy()),
        "engines": {},
    }
    for name, fit in [("v1_lgbm", fit_v1), ("v2_residual", fit_v2), ("xgb", fit_xgb)]:
        try:
            predict = fit(tr_in, va_in)
        except Exception as e:
            out["engines"][name] = {"error": str(e)[:200]}
            continue
        p_ev = predict(ev)
        p_test = predict(test)
        tr = per_window_trades(test, p_test)
        # per-window PnL over ALL test windows (0 when no trade)
        all_w = pd.DataFrame({"slug": test["slug"].unique()})
        pw = all_w.merge(tr[["slug", "pnl"]], on="slug", how="left")
        pw["pnl_w"] = pw["pnl"].fillna(0.0)
        ci_pnl = boot_ci_windows(pw, "pnl", rng)
        eng = {
            "logloss_model": logloss(p_ev, ev["label_up"].to_numpy()),
            "trades": int(len(tr)),
            "pnl_total": float(tr["pnl"].sum()) if len(tr) else 0.0,
            "pnl_per_test_window": float(pw["pnl_w"].mean()),
            "pnl_per_window_ci": ci_pnl,
            "win_rate": float(tr["win"].mean()) if len(tr) else None,
            "bands": {},
        }
        for bname, lo, hi in [("band_0.20_0.60", 0.20, 0.60), ("band_0.60_0.80", 0.60, 0.80)]:
            b = tr[(tr["ask"] >= lo) & (tr["ask"] < hi)].copy()
            b["win_minus_ask"] = b["win"] - b["ask"]
            ci = boot_ci_windows(b[["win_minus_ask"]].rename(columns={"win_minus_ask": "win_minus_ask"}).assign(pnl_w=np.nan), "win_minus_ask", rng) if len(b) >= 10 else None
            # bootstrap win-minus-ask directly on trade windows of this band
            if len(b) >= 10:
                vals = b["win_minus_ask"].to_numpy()
                boots = [vals[rng.integers(0, len(vals), len(vals))].mean() for _ in range(NBOOT)]
                ci = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
            eng["bands"][bname] = {
                "n": int(len(b)),
                "win_rate": float(b["win"].mean()) if len(b) else None,
                "avg_ask": float(b["ask"].mean()) if len(b) else None,
                "win_minus_ask": float(b["win_minus_ask"].mean()) if len(b) else None,
                "win_minus_ask_ci": ci,
                "pnl": float(b["pnl"].sum()) if len(b) else 0.0,
            }
        out["engines"][name] = eng
    return out


def main():
    df, files, n0 = load_all()
    report = {
        "data": {"files": len(files), "rows_loaded": n0, "rows_after_dedup": int(len(df)),
                 "windows": int(df["slug"].nunique()),
                 "date_range": [df["window_start"].min(), df["window_start"].max()]},
        "primary": evaluate(df, 1795910400),
        "robustness_fold": evaluate(df, 1795824000),
    }
    with open("/home/hatch/workspace/pf-study/retrain_read_2026-12-03.json", "w") as f:
        json.dump(report, f, indent=1, default=lambda o: int(o) if isinstance(o, np.integer)
                  else float(o) if isinstance(o, np.floating)
                  else bool(o) if isinstance(o, np.bool_) else str(o))
    print(json.dumps(report, indent=1, default=lambda o: int(o) if isinstance(o, np.integer)
                     else float(o) if isinstance(o, np.floating)
                     else bool(o) if isinstance(o, np.bool_) else str(o)))


if __name__ == "__main__":
    main()
