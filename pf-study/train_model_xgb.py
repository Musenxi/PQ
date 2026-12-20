#!/usr/bin/env python3
"""XGBoost twin of train_model.py v1: identical data, split, features and sim.
Only the learner changes (robustness check promised 2026-11-27)."""
import sys

sys.path.insert(0, "/home/hatch/workspace/PQ-push/commander/pipeline")
import train_model as tm


def fit_xgb(X_tr, y_tr, X_va, y_va):
    import xgboost as xgb
    m = xgb.XGBClassifier(
        n_estimators=600, learning_rate=0.05, max_depth=5,
        min_child_weight=50, subsample=0.8, colsample_bytree=0.8,
        random_state=7, early_stopping_rounds=60,
        eval_metric="logloss", tree_method="hist")
    m.fit(X_tr, y_tr, eval_set=[(X_va, y_va)], verbose=False)
    return m, "xgboost"


tm.fit_model = fit_xgb

if __name__ == "__main__":
    sys.exit(tm.main())
