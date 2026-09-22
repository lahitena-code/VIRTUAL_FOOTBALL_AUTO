from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from intelligence.core import (
    HIST_SCORE_DB,
    LIVE_DB,
    ROOT,
    STACK_MODEL,
    canonical_json,
    connect_ro,
    dynamic_historical_features,
    iso_to_ms,
    sha256_file,
    sha256_text,
    utc_now,
)

REPORT = ROOT / "intelligence" / "reports" / "odds_history_stack_validation_v1.json"
MODEL_VERSION = "VFA_ODDS_HISTORY_STACK_V1"

MARKET_CONFIG = {
    "O1.5": {"label": "y_o15", "book": "p_o15", "alpha_team": 100.0, "alpha_pair": 200.0, "C": 0.03},
    "O2.5": {"label": "y_o25", "book": "p_o25", "alpha_team": 1.0, "alpha_pair": 200.0, "C": 0.03},
    "O3.5": {"label": "y_o35", "book": "p_o35", "alpha_team": 1.0, "alpha_pair": 50.0, "C": 0.30},
    "GG": {"label": "y_gg", "book": None, "alpha_team": 1.0, "alpha_pair": 200.0, "C": None},
}


def metric_binary(y, p):
    y = np.asarray(y, dtype=int)
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return {
        "n": int(len(y)),
        "logLoss": float(log_loss(y, p)),
        "brier": float(brier_score_loss(y, p)),
        "accuracyAtHalf": float(accuracy_score(y, p >= 0.5)),
        "meanProbability": float(np.mean(p)),
        "actualRate": float(np.mean(y)),
    }


def _canonical_rows():
    c = connect_ro(LIVE_DB)
    try:
        base = [dict(r) for r in c.execute(
            """
            SELECT f.event_id,f.kickoff_utc,f.league_key,vl.league_name AS league,
                   th.display_name AS home,ta.display_name AS away,
                   cf.freeze_id,pf.source_batch_id,pf.captured_at_utc,
                   ro.home_goals AS hg,ro.away_goals AS ag,f.origin
            FROM canonical_similarity_freezes cf
            JOIN prematch_freezes pf ON pf.freeze_id=cf.freeze_id
            JOIN fixtures f ON f.event_id=cf.event_id
            JOIN virtual_leagues vl ON vl.league_key=f.league_key
            JOIN teams th ON th.team_key=f.home_team_key
            JOIN teams ta ON ta.team_key=f.away_team_key
            JOIN verified_results vr ON vr.event_id=f.event_id
            JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id
            ORDER BY f.kickoff_utc,f.event_id
            """
        )]

        qmap = defaultdict(dict)
        for q in c.execute(
            """
            SELECT cf.event_id,mq.market_code,mq.line_value,mq.outcome_name,
                   mq.source_probability,mq.odds_decimal
            FROM canonical_similarity_freezes cf
            JOIN verified_results vr ON vr.event_id=cf.event_id
            JOIN market_quotes mq ON mq.freeze_id=cf.freeze_id
            """
        ):
            if q["source_probability"] is None:
                continue
            eid = q["event_id"]
            name = str(q["outcome_name"] or "").strip().lower()
            if q["market_code"] == "1X2":
                qmap[eid][f"p_1x2_{name}"] = float(q["source_probability"])
            elif q["market_code"] == "TOTALS" and q["line_value"] is not None:
                code = int(round(float(q["line_value"]) * 10))
                if name.startswith("over"):
                    qmap[eid][f"p_o{code:02d}"] = float(q["source_probability"])
                elif name.startswith("under"):
                    qmap[eid][f"p_u{code:02d}"] = float(q["source_probability"])

        rank_rows = [dict(r) for r in c.execute(
            """
            SELECT pf.source_batch_id,f.league_key,f.kickoff_utc,f.event_id,
                   mq.source_probability
            FROM prematch_freezes pf
            JOIN fixtures f ON f.event_id=pf.event_id
            JOIN market_quotes mq ON mq.freeze_id=pf.freeze_id
            WHERE mq.market_code='TOTALS'
              AND ABS(mq.line_value-2.5)<1e-9
              AND UPPER(mq.outcome_name) LIKE 'OVER%'
            """
        )]
    finally:
        c.close()

    groups = defaultdict(list)
    for r in rank_rows:
        if r["source_probability"] is not None:
            groups[(r["source_batch_id"], r["league_key"], r["kickoff_utc"])].append(
                (r["event_id"], float(r["source_probability"]))
            )
    ranks = {}
    for key, g in groups.items():
        ordered = sorted(g, key=lambda z: (-z[1], z[0]))
        n = len(ordered)
        for i, (eid, _) in enumerate(ordered, start=1):
            ranks[(key, eid)] = (i, n, (i - 1) / (n - 1) if n > 1 else 0.5)

    rows = []
    for r in base:
        hg, ag = int(r["hg"]), int(r["ag"])
        total = hg + ag
        x = dict(r)
        x.update(qmap[r["event_id"]])
        x.update({
            "kickoff_ms": iso_to_ms(r["kickoff_utc"]),
            "y_o15": int(total >= 2),
            "y_o25": int(total >= 3),
            "y_o35": int(total >= 4),
            "y_gg": int(hg > 0 and ag > 0),
        })
        rank = ranks.get(((r["source_batch_id"], r["league_key"], r["kickoff_utc"]), r["event_id"]), (99, 0, 0.5))
        x["o25_rank"], x["round_size"], x["o25_rank_pct"] = rank
        rows.append(x)

    alpha_map = {
        market: {"alpha_team": cfg["alpha_team"], "alpha_pair": cfg["alpha_pair"]}
        for market, cfg in MARKET_CONFIG.items()
    }
    dynamic_historical_features(rows, alpha_map)
    return rows


def _feature_names(market: str):
    book = MARKET_CONFIG[market]["book"]
    values = [
        book,
        f"p_hist_{market.lower().replace('.', '')}",
        "p_1x2_home", "p_1x2_draw", "p_1x2_away",
        "p_o05", "p_o15", "p_o25", "p_o35", "p_o45",
        "o25_rank_pct", "hist_pair_n",
    ]
    return list(dict.fromkeys([x for x in values if x]))


def _fit_pipeline(df: pd.DataFrame, market: str):
    cfg = MARKET_CONFIG[market]
    num = _feature_names(market)
    cat = ["league"]
    pre = ColumnTransformer([
        ("num", StandardScaler(), num),
        ("league", OneHotEncoder(handle_unknown="ignore"), cat),
    ])
    pipe = Pipeline([
        ("pre", pre),
        ("lr", LogisticRegression(C=cfg["C"], max_iter=3000)),
    ])
    pipe.fit(df[num + cat], df[cfg["label"]])
    return pipe, num


def _serialize_pipeline(pipe: Pipeline, num: list[str]):
    pre = pipe.named_steps["pre"]
    scaler = pre.named_transformers_["num"]
    enc = pre.named_transformers_["league"]
    lr = pipe.named_steps["lr"]
    coef = lr.coef_[0]
    n_num = len(num)
    league_categories = [str(x) for x in enc.categories_[0]]
    return {
        "numericFeatures": num,
        "scalerMean": [float(x) for x in scaler.mean_],
        "scalerScale": [float(x) for x in scaler.scale_],
        "leagueCategories": league_categories,
        "coefNumeric": [float(x) for x in coef[:n_num]],
        "coefLeague": [float(x) for x in coef[n_num:n_num + len(league_categories)]],
        "intercept": float(lr.intercept_[0]),
        "classes": [int(x) for x in lr.classes_],
    }


def _consensus_diag(holdout: pd.DataFrame):
    h_o15 = holdout["p_hist_o15"].to_numpy()
    b_o15 = holdout["p_o15"].to_numpy()
    h_u35 = 1.0 - holdout["p_hist_o35"].to_numpy()
    b_u35 = holdout["p_u35"].to_numpy() if "p_u35" in holdout else 1.0 - holdout["p_o35"].to_numpy()
    c_o15 = np.minimum(h_o15, b_o15)
    c_u35 = np.minimum(h_u35, b_u35)
    choose_o15 = c_o15 >= c_u35
    conf = np.maximum(c_o15, c_u35)
    correct = np.where(choose_o15, holdout["y_o15"].to_numpy(), 1 - holdout["y_o35"].to_numpy())
    support = holdout["hist_pair_n"].to_numpy() >= 100

    out = {}
    for threshold in (0.70, 0.75, 0.80):
        mask = support & (conf >= threshold)
        sub = holdout.loc[mask].copy()
        sub_correct = correct[mask]
        sub_conf = conf[mask]
        by_date = {}
        for date, idx in sub.groupby(sub["kickoff_utc"].str[:10]).groups.items():
            positions = holdout.index.get_indexer(idx)
            by_date[str(date)] = {
                "n": int(len(idx)),
                "hitRate": float(np.mean(correct[positions])),
            }
        by_league = {}
        for league, idx in sub.groupby("league").groups.items():
            positions = holdout.index.get_indexer(idx)
            by_league[str(league)] = {
                "n": int(len(idx)),
                "hitRate": float(np.mean(correct[positions])),
            }
        out[f"minConfidence_{threshold:.2f}"] = {
            "n": int(mask.sum()),
            "hitRate": float(np.mean(sub_correct)) if mask.any() else None,
            "meanConsensusConfidence": float(np.mean(sub_conf)) if mask.any() else None,
            "byDate": by_date,
            "byLeague": by_league,
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="Overwrite the current V1 artifact. Never use after prospective V1 predictions exist.")
    args = ap.parse_args()

    if STACK_MODEL.exists() and not args.force:
        raise SystemExit(f"Model already exists: {STACK_MODEL}. Use a new version for future retraining.")

    if args.force and STACK_MODEL.exists():
        # Once V1 has produced any prospective shadow prediction, its artifact
        # becomes immutable. A future retrain must use a new model version.
        shadow_db = ROOT / "intelligence" / "shadow" / "vfa_intelligence_shadow_v1.sqlite"
        if shadow_db.exists():
            import sqlite3
            c = sqlite3.connect(shadow_db)
            try:
                table = c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='intelligence_predictions'"
                ).fetchone()
                used = 0 if not table else c.execute(
                    "SELECT COUNT(*) FROM intelligence_predictions WHERE model_version=?",
                    (MODEL_VERSION,),
                ).fetchone()[0]
            finally:
                c.close()
            if used:
                raise SystemExit(
                    f"REFUSED: {MODEL_VERSION} already has {used} prospective shadow predictions. "
                    "Create a new model version instead of overwriting V1."
                )

    rows = _canonical_rows()
    df = pd.DataFrame(rows).sort_values(["kickoff_ms", "event_id"]).reset_index(drop=True)
    dev = df[df["origin"] == "HISTORICAL_RESULT_ONLY"].copy().reset_index(drop=True)
    holdout = df[df["origin"] == "PROSPECTIVE_PREMATCH"].copy().reset_index(drop=True)

    report = {
        "reportVersion": "VFA_ODDS_HISTORY_STACK_VALIDATION_V1",
        "createdAtUtc": utc_now(),
        "project": "VIRTUAL_FOOTBALL_AUTO",
        "studyType": "RETROSPECTIVE_MODEL_DEVELOPMENT_WITH_FORWARD_ORIGIN_HOLDOUT",
        "scientificWarning": "This V1 architecture was finalized after inspecting the available forward-origin evidence. Holdout metrics are diagnostic, not independent prospective confirmation. New shadow predictions are required.",
        "phase2Changed": False,
        "historicalOddsReconstructed": False,
        "sources": {
            "liveDb": str(LIVE_DB.relative_to(ROOT)),
            "liveDbSha256": sha256_file(LIVE_DB),
            "historicalScoreWarehouse": str(HIST_SCORE_DB.relative_to(ROOT)),
            "historicalScoreWarehouseSha256": sha256_file(HIST_SCORE_DB),
        },
        "counts": {
            "canonicalSettled": int(len(df)),
            "developmentLegacyGenuineOdds": int(len(dev)),
            "forwardOriginProspectiveEvidence": int(len(holdout)),
        },
        "markets": {},
    }

    final_models = {}
    for market in ("O1.5", "O2.5", "O3.5"):
        cfg = MARKET_CONFIG[market]
        hist_col = f"p_hist_{market.lower().replace('.', '')}"
        dev_pipe, num = _fit_pipeline(dev, market)
        challenger = dev_pipe.predict_proba(holdout[num + ["league"]])[:, 1]
        book = holdout[cfg["book"]].to_numpy()
        hist = holdout[hist_col].to_numpy()
        book_metrics = metric_binary(holdout[cfg["label"]], book)
        challenger_metrics = metric_binary(holdout[cfg["label"]], challenger)
        hist_metrics = metric_binary(holdout[cfg["label"]], hist)

        gain_ll = book_metrics["logLoss"] - challenger_metrics["logLoss"]
        gain_br = book_metrics["brier"] - challenger_metrics["brier"]

        use_challenger = market in ("O1.5", "O2.5") and gain_ll > 0 and gain_br > 0
        report["markets"][market] = {
            "bookmakerChampion": book_metrics,
            "historicalIdentity": hist_metrics,
            "stackChallenger": challenger_metrics,
            "stackGainLogLossVsBookmaker": float(gain_ll),
            "stackGainBrierVsBookmaker": float(gain_br),
            "routing": "CHALLENGER_SHADOW_ALONGSIDE_BOOKMAKER" if use_challenger else "BOOKMAKER_ONLY_CHAMPION",
            "alphaTeam": cfg["alpha_team"],
            "alphaPair": cfg["alpha_pair"],
            "logisticC": cfg["C"],
        }

        if use_challenger:
            final_pipe, final_num = _fit_pipeline(df, market)
            final_models[market] = {
                "role": "SHADOW_CHALLENGER",
                "alphaTeam": cfg["alpha_team"],
                "alphaPair": cfg["alpha_pair"],
                "logisticC": cfg["C"],
                **_serialize_pipeline(final_pipe, final_num),
            }

    # GG is identity-only because genuine core GG odds are absent.
    report["markets"]["GG"] = {
        "historicalIdentity": metric_binary(holdout["y_gg"], holdout["p_hist_gg"]),
        "routing": "HISTORICAL_IDENTITY_SHADOW_ONLY",
        "historicalBookmakerGGOdds": "UNAVAILABLE_NOT_RECONSTRUCTED",
        "alphaTeam": MARKET_CONFIG["GG"]["alpha_team"],
        "alphaPair": MARKET_CONFIG["GG"]["alpha_pair"],
    }

    # 1X2: preserve bookmaker as champion. Earlier correction experiments failed
    # to improve the forward-origin evidence, so no correction is serialized.
    actual_1x2 = np.where(df["hg"] > df["ag"], 0, np.where(df["hg"] == df["ag"], 1, 2))
    holdout_actual_1x2 = np.where(holdout["hg"] > holdout["ag"], 0, np.where(holdout["hg"] == holdout["ag"], 1, 2))
    p1x2 = holdout[["p_1x2_home", "p_1x2_draw", "p_1x2_away"]].to_numpy(dtype=float)
    p1x2 = p1x2 / p1x2.sum(axis=1, keepdims=True)
    report["markets"]["1X2"] = {
        "bookmakerChampion": {
            "n": int(len(holdout)),
            "logLoss": float(log_loss(holdout_actual_1x2, p1x2, labels=[0, 1, 2])),
            "accuracy": float(accuracy_score(holdout_actual_1x2, np.argmax(p1x2, axis=1))),
        },
        "routing": "BOOKMAKER_ONLY_CHAMPION",
        "correctionPromotion": False,
    }

    report["consensusRetrospectiveDiagnostic"] = {
        "policy": "Choose stronger of O1.5 or U3.5 after requiring bookmaker + historical identity agreement; confidence=min(book,historical); pair_support>=100; A/B/C thresholds reuse frozen historical tiers.",
        "postHocResearchOnly": True,
        "requiresNewProspectiveConfirmation": True,
        "metrics": _consensus_diag(holdout),
    }

    model = {
        "modelVersion": MODEL_VERSION,
        "createdAtUtc": utc_now(),
        "project": "VIRTUAL_FOOTBALL_AUTO",
        "status": "SEALED_SHADOW_CHALLENGER_NOT_PRODUCTION",
        "authorization": "SHADOW_ONLY",
        "phase2Changed": False,
        "historicalOddsReconstructed": False,
        "trainingRows": int(len(df)),
        "sourceHashes": report["sources"],
        "marketAlphas": {
            market: {"alpha_team": cfg["alpha_team"], "alpha_pair": cfg["alpha_pair"]}
            for market, cfg in MARKET_CONFIG.items()
        },
        "stackModels": final_models,
        "championRouting": {
            "1X2": "SPORTYBET_SOURCE_PROBABILITY",
            "O1.5": "SPORTYBET_SOURCE_PROBABILITY",
            "O2.5": "SPORTYBET_SOURCE_PROBABILITY",
            "O3.5": "SPORTYBET_SOURCE_PROBABILITY",
            "GG": "NO_BOOKMAKER_CORE_ODDS",
        },
        "consensusPolicy": {
            "version": "BOOKMAKER_IDENTITY_CONSENSUS_V1",
            "directions": ["OVER_1.5", "UNDER_3.5"],
            "pairSupportMinimum": 100,
            "confidence": "MIN(BOOKMAKER_DIRECTION_PROBABILITY,HISTORICAL_DIRECTION_PROBABILITY)",
            "tierA": 0.80,
            "tierB": 0.75,
            "tierC": 0.70,
            "otherwise": "PASS",
            "status": "NEW_SHADOW_CHALLENGER_REQUIRES_PROSPECTIVE_CONFIRMATION",
        },
    }

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    STACK_MODEL.parent.mkdir(parents=True, exist_ok=True)
    report_text = canonical_json(report)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    model["validationReportSha256"] = sha256_text(report_text)
    model_text = canonical_json(model)
    model["modelSha256"] = sha256_text(model_text)
    STACK_MODEL.write_text(json.dumps(model, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("=" * 108)
    print("VFA INTELLIGENCE — STACK V1 SEALED")
    print("=" * 108)
    print("Canonical settled evidence :", len(df))
    print("Legacy development         :", len(dev))
    print("Forward-origin evidence    :", len(holdout))
    for market in ("O1.5", "O2.5", "O3.5"):
        m = report["markets"][market]
        print(f"{market:6} book LL={m['bookmakerChampion']['logLoss']:.6f} stack LL={m['stackChallenger']['logLoss']:.6f} routing={m['routing']}")
    print("Model                    :", STACK_MODEL.relative_to(ROOT))
    print("Report                   :", REPORT.relative_to(ROOT))
    print("Model status             : SEALED_SHADOW_CHALLENGER_NOT_PRODUCTION")
    print("Phase-2 changed          : NO")
    print("Main DB writes           : 0")
    print("=" * 108)


if __name__ == "__main__":
    main()
