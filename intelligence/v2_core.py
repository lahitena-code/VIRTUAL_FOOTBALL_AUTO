from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from intelligence.core import (
    ROOT,
    LIVE_DB,
    HIST_SCORE_DB,
    STACK_MODEL,
    batch_prediction_targets,
    canonical_json,
    connect_ro,
    load_stack_model,
    manual_logistic_probability,
    parse_utc,
    read_freeze_quotes,
    sha256_file,
    sha256_text,
    utc_now,
)

V2_MODEL = ROOT / "intelligence" / "models" / "vfa_intelligence_v2_policy.json"
V2_SHADOW_DB = ROOT / "intelligence" / "shadow" / "vfa_intelligence_shadow_v2.sqlite"
V2_SHADOW_SCHEMA = ROOT / "intelligence" / "shadow_schema_v2.sql"

SCORE_CAP = 10
GRID_SIDE = SCORE_CAP + 1
GRID_CELLS = GRID_SIDE * GRID_SIDE
HISTORICAL_SETTLEMENT_LAG_MS = 10 * 60 * 1000


def clip_score(v: int) -> int:
    return max(0, min(SCORE_CAP, int(v)))


def score_index(home: int, away: int) -> int:
    return clip_score(home) * GRID_SIDE + clip_score(away)


def score_cell(index: int) -> tuple[int, int]:
    return divmod(index, GRID_SIDE)


def normalize(arr: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    x = np.asarray(arr, dtype=float)
    s = float(x.sum())
    if not np.isfinite(s) or s <= eps:
        return np.full_like(x, 1.0 / len(x), dtype=float)
    return x / s


def js_divergence(p: np.ndarray, q: np.ndarray) -> float:
    p = normalize(p)
    q = normalize(q)
    m = 0.5 * (p + q)
    maskp = p > 0
    maskq = q > 0
    kl_pm = float(np.sum(p[maskp] * np.log(p[maskp] / m[maskp])))
    kl_qm = float(np.sum(q[maskq] * np.log(q[maskq] / m[maskq])))
    return 0.5 * (kl_pm + kl_qm)


class LazyDecayGrid:
    def __init__(self, half_life_days: float):
        self.half_life_ms = float(half_life_days) * 86400000.0
        self.data: dict[object, tuple[np.ndarray, int, int]] = {}

    def _factor(self, dt_ms: int) -> float:
        if dt_ms <= 0:
            return 1.0
        return math.exp(-math.log(2.0) * dt_ms / self.half_life_ms)

    def update(self, key, idx: int, t_ms: int):
        row = self.data.get(key)
        if row is None:
            arr = np.zeros(GRID_CELLS, dtype=float)
            last = t_ms
            raw_n = 0
        else:
            arr, last, raw_n = row
            if t_ms > last:
                arr = arr * self._factor(t_ms - last)
                last = t_ms
        arr[idx] += 1.0
        self.data[key] = (arr, last, raw_n + 1)

    def get(self, key, t_ms: int) -> tuple[np.ndarray, int]:
        row = self.data.get(key)
        if row is None:
            return np.zeros(GRID_CELLS, dtype=float), 0
        arr, last, raw_n = row
        if t_ms > last:
            arr = arr * self._factor(t_ms - last)
            self.data[key] = (arr, t_ms, raw_n)
        return arr.copy(), raw_n


@dataclass
class RegimeState:
    score: float
    state: str
    js: float
    max_rate_shift: float
    mean_goal_shift: float
    recent_n: int
    reference_n: int


class HistoricalScoreEngine:
    """Leakage-safe hierarchical/temporal score-distribution engine.

    Historical warehouse rows become available only after a conservative
    settlement lag. Live verified results use their real observed_at_utc.
    Evidence is processed strictly before each target capture time.
    """

    def __init__(self, policy: dict):
        self.policy = policy
        self.half_life_days = float(policy["hierarchy"]["halfLifeDays"])
        self.decay = LazyDecayGrid(self.half_life_days)
        self.raw_grids: dict[object, np.ndarray] = defaultdict(lambda: np.zeros(GRID_CELLS, dtype=np.int64))
        self.global_key = ("GLOBAL",)
        self.league_recent: dict[str, deque] = defaultdict(
            lambda: deque(maxlen=int(policy["regime"]["referenceWindow"]))
        )
        self.stream = self._load_stream()
        self.ptr = 0
        self.last_advance_ms = -1
        self.regime_cache: dict[tuple[str, int], RegimeState] = {}

    def _load_stream(self):
        rows = []
        hc = connect_ro(HIST_SCORE_DB)
        try:
            max_hist_ms = int(hc.execute("SELECT MAX(kickoff_ms) FROM score_settlements").fetchone()[0])
            for r in hc.execute(
                """
                SELECT event_id,kickoff_ms,league,home_team,away_team,ft_home,ft_away
                FROM score_settlements
                ORDER BY kickoff_ms,event_id
                """
            ):
                kickoff_ms = int(r[1])
                rows.append((
                    kickoff_ms + HISTORICAL_SETTLEMENT_LAG_MS,
                    kickoff_ms,
                    str(r[2]), str(r[3]), str(r[4]),
                    int(r[5]), int(r[6]), str(r[0]),
                ))
        finally:
            hc.close()

        # Only add live verified results beyond warehouse cutoff, avoiding duplicates.
        lc = connect_ro(LIVE_DB)
        try:
            for r in lc.execute(
                """
                SELECT f.event_id,f.kickoff_utc,vl.league_name,
                       th.display_name,ta.display_name,ro.home_goals,ro.away_goals,
                       ro.observed_at_utc
                FROM verified_results vr
                JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id
                JOIN fixtures f ON f.event_id=vr.event_id
                JOIN virtual_leagues vl ON vl.league_key=f.league_key
                JOIN teams th ON th.team_key=f.home_team_key
                JOIN teams ta ON ta.team_key=f.away_team_key
                WHERE CAST(strftime('%s',f.kickoff_utc) AS INTEGER)*1000 > ?
                ORDER BY ro.observed_at_utc,f.event_id
                """,
                (max_hist_ms,),
            ):
                availability = int(parse_utc(r[7]).timestamp() * 1000)
                kickoff_ms = int(parse_utc(r[1]).timestamp() * 1000)
                rows.append((
                    availability, kickoff_ms, str(r[2]), str(r[3]), str(r[4]),
                    int(r[5]), int(r[6]), str(r[0]),
                ))
        finally:
            lc.close()

        rows.sort(key=lambda z: (z[0], z[7]))
        return rows

    def _update_row(self, row):
        availability_ms, _, league, home, away, hg, ag, _ = row
        idx = score_index(hg, ag)
        self.decay.update(self.global_key, idx, availability_ms)
        self.decay.update(("L", league), idx, availability_ms)
        self.decay.update(("H", league, home), idx, availability_ms)
        self.decay.update(("A", league, away), idx, availability_ms)
        self.decay.update(("P", league, home, away), idx, availability_ms)
        self.raw_grids[self.global_key][idx] += 1
        self.raw_grids[("L", league)][idx] += 1
        self.raw_grids[("H", league, home)][idx] += 1
        self.raw_grids[("A", league, away)][idx] += 1
        self.raw_grids[("P", league, home, away)][idx] += 1
        self.league_recent[league].append((clip_score(hg), clip_score(ag)))

    def advance(self, cutoff_ms: int):
        if cutoff_ms < self.last_advance_ms:
            raise RuntimeError("HistoricalScoreEngine targets must be chronological")
        while self.ptr < len(self.stream) and self.stream[self.ptr][0] < cutoff_ms:
            self._update_row(self.stream[self.ptr])
            self.ptr += 1
        self.last_advance_ms = cutoff_ms

    def regime(self, league: str, cutoff_ms: int) -> RegimeState:
        key = (league, cutoff_ms)
        if key in self.regime_cache:
            return self.regime_cache[key]
        cfg = self.policy["regime"]
        recent_n = int(cfg["recentWindow"])
        ref_n = int(cfg["referenceWindow"])
        vals = list(self.league_recent.get(league, ()))
        if len(vals) < max(200, recent_n // 4):
            out = RegimeState(0.25, "INSUFFICIENT", 0.0, 0.0, 0.0, min(len(vals), recent_n), len(vals))
            self.regime_cache[key] = out
            return out

        recent = vals[-recent_n:]
        ref_pool = vals[-ref_n:]
        if len(ref_pool) > len(recent):
            reference = ref_pool[:-len(recent)]
        else:
            reference = ref_pool
        if len(reference) < 100:
            reference = ref_pool

        def metrics(xs):
            totals = np.array([h + a for h, a in xs], dtype=float)
            cats = np.zeros(11, dtype=float)
            for v in totals.astype(int):
                cats[min(10, v)] += 1.0
            rates = np.array([
                np.mean(totals >= 2),
                np.mean(totals >= 3),
                np.mean(totals >= 4),
                np.mean([(h > 0 and a > 0) for h, a in xs]),
            ])
            return normalize(cats), rates, float(np.mean(totals))

        pr, rr, mr = metrics(recent)
        pb, rb, mb = metrics(reference)
        js = js_divergence(pr, pb)
        max_shift = float(np.max(np.abs(rr - rb)))
        mean_shift = abs(mr - mb)
        # Conservative bounded drift index. Thresholds are preregistered in policy.
        score = min(1.0, 2.5 * math.sqrt(max(js, 0.0)) + 2.0 * max_shift + 0.20 * mean_shift)
        if score >= float(cfg["highThreshold"]):
            state = "HIGH"
        elif score >= float(cfg["watchThreshold"]):
            state = "WATCH"
        else:
            state = "STABLE"
        out = RegimeState(score, state, js, max_shift, mean_shift, len(recent), len(reference))
        self.regime_cache[key] = out
        return out

    def identity_market_probabilities(self, league: str, home: str, away: str, market_alphas: dict[str, dict], cutoff_ms: int):
        """Leakage-safe V1-style raw hierarchical market probabilities.

        Unlike the legacy helper, evidence enters state by conservative historical
        settlement time (or exact live observed_at_utc), so retrospective use does
        not consume a result merely because its kickoff was earlier.
        """
        self.advance(cutoff_ms)
        grids = {
            "league": self.raw_grids[("L", league)],
            "home": self.raw_grids[("H", league, home)],
            "away": self.raw_grids[("A", league, away)],
            "pair": self.raw_grids[("P", league, home, away)],
        }
        result = {}
        pair_n = int(grids["pair"].sum())
        masks = {}
        for market in market_alphas:
            mask = np.zeros(GRID_CELLS, dtype=float)
            for idx in range(GRID_CELLS):
                h, a = score_cell(idx); total = h + a
                if market == "O1.5": y = total >= 2
                elif market == "O2.5": y = total >= 3
                elif market == "O3.5": y = total >= 4
                elif market == "GG": y = h > 0 and a > 0
                else: continue
                mask[idx] = float(y)
            masks[market] = mask
        league_n = int(grids["league"].sum())
        home_n = int(grids["home"].sum())
        away_n = int(grids["away"].sum())
        for market, hp in market_alphas.items():
            if market not in masks: continue
            mask = masks[market]
            ls = float(grids["league"] @ mask)
            hs = float(grids["home"] @ mask)
            aas = float(grids["away"] @ mask)
            ps = float(grids["pair"] @ mask)
            at = float(hp["alpha_team"]); ap = float(hp["alpha_pair"])
            base = (ls + 1.0) / (league_n + 2.0)
            hr = (hs + at * base) / (home_n + at)
            ar = (aas + at * base) / (away_n + at)
            team_prior = 0.5 * (hr + ar)
            prob = (ps + ap * team_prior) / (pair_n + ap)
            result[market] = max(1e-6, min(1 - 1e-6, float(prob)))
        return result, {"pair_n": pair_n, "home_n": home_n, "away_n": away_n, "league_n": league_n}

    def score_prior(self, league: str, home: str, away: str, cutoff_ms: int):
        self.advance(cutoff_ms)
        cfg = self.policy["hierarchy"]
        global_counts, global_n = self.decay.get(self.global_key, cutoff_ms)
        # Weak symmetric floor prevents impossible score cells.
        p_global = normalize(global_counts + float(cfg["cellFloor"]))

        league_counts, league_n = self.decay.get(("L", league), cutoff_ms)
        p_league = normalize(league_counts + float(cfg["alphaLeague"]) * p_global)

        home_counts, home_n = self.decay.get(("H", league, home), cutoff_ms)
        away_counts, away_n = self.decay.get(("A", league, away), cutoff_ms)
        p_home = normalize(home_counts + float(cfg["alphaTeam"]) * p_league)
        p_away = normalize(away_counts + float(cfg["alphaTeam"]) * p_league)
        p_team = normalize(0.5 * p_home + 0.5 * p_away)

        pair_counts, pair_n = self.decay.get(("P", league, home, away), cutoff_ms)
        p_pair = normalize(pair_counts + float(cfg["alphaPair"]) * p_team)

        regime = self.regime(league, cutoff_ms)
        vals = list(self.league_recent.get(league, ()))
        recent_window = vals[-int(self.policy["regime"]["recentWindow"]):]
        if recent_window:
            recent_counts = np.zeros(GRID_CELLS, dtype=float)
            for hg, ag in recent_window:
                recent_counts[score_index(hg, ag)] += 1.0
            p_recent = normalize(recent_counts + float(cfg["alphaRecent"]) * p_league)
            rw = min(float(cfg["maxRecentMix"]), float(cfg["baseRecentMix"]) + float(cfg["driftRecentMixSlope"]) * regime.score)
            p_final = normalize((1.0 - rw) * p_pair + rw * p_recent)
        else:
            rw = 0.0
            p_final = p_pair

        eff_pair = float(pair_counts.sum())
        eff_home = float(home_counts.sum())
        eff_away = float(away_counts.sum())
        evidence = {
            "rawGlobalN": int(global_n),
            "rawLeagueN": int(league_n),
            "rawHomeN": int(home_n),
            "rawAwayN": int(away_n),
            "rawPairN": int(pair_n),
            "effectivePairN": eff_pair,
            "effectiveHomeN": eff_home,
            "effectiveAwayN": eff_away,
            "recentMix": rw,
            "regime": regime,
        }
        return p_final, evidence


# Static score-grid feature matrix used by coherent maximum-entropy calibration.
_GRID_FEATURE_NAMES = ["HOME_WIN", "DRAW"] + [f"O{x}.5" for x in range(10)]
_GRID_FEATURES = np.zeros((GRID_CELLS, len(_GRID_FEATURE_NAMES)), dtype=float)
for idx in range(GRID_CELLS):
    h, a = score_cell(idx)
    total = h + a
    _GRID_FEATURES[idx, 0] = float(h > a)
    _GRID_FEATURES[idx, 1] = float(h == a)
    for j, x in enumerate(range(10), start=2):
        _GRID_FEATURES[idx, j] = float(total >= x + 1)


def market_probabilities_from_grid(p: np.ndarray) -> dict[str, float]:
    p = normalize(p)
    out = {
        "HOME": 0.0,
        "DRAW": 0.0,
        "AWAY": 0.0,
        "GG": 0.0,
        "NG": 0.0,
    }
    for idx, prob in enumerate(p):
        h, a = score_cell(idx)
        total = h + a
        if h > a:
            out["HOME"] += prob
        elif h == a:
            out["DRAW"] += prob
        else:
            out["AWAY"] += prob
        out["GG"] += prob * float(h > 0 and a > 0)
        out[f"TOTAL_EQ_{min(10,total)}"] = out.get(f"TOTAL_EQ_{min(10,total)}", 0.0) + prob
        for x in range(10):
            out[f"O{x}.5"] = out.get(f"O{x}.5", 0.0) + prob * float(total >= x + 1)
        for x in range(5):
            out[f"HOME_O{x}.5"] = out.get(f"HOME_O{x}.5", 0.0) + prob * float(h >= x + 1)
            out[f"AWAY_O{x}.5"] = out.get(f"AWAY_O{x}.5", 0.0) + prob * float(a >= x + 1)
    out["NG"] = 1.0 - out["GG"]
    for x in range(10):
        out[f"U{x}.5"] = 1.0 - out[f"O{x}.5"]
    for x in range(5):
        out[f"HOME_U{x}.5"] = 1.0 - out[f"HOME_O{x}.5"]
        out[f"AWAY_U{x}.5"] = 1.0 - out[f"AWAY_O{x}.5"]
    return {k: float(v) for k, v in out.items()}


def top_correct_scores(p: np.ndarray, n: int = 8):
    p = normalize(p)
    order = np.argsort(-p)[:n]
    return [
        {"score": f"{score_cell(int(i))[0]}:{score_cell(int(i))[1]}", "probability": float(p[int(i)])}
        for i in order
    ]


def bookmaker_market_probs(t: dict) -> dict[str, float]:
    out = {
        "HOME": float(t["p_1x2_home"]),
        "DRAW": float(t["p_1x2_draw"]),
        "AWAY": float(t["p_1x2_away"]),
    }
    s = out["HOME"] + out["DRAW"] + out["AWAY"]
    if s > 0:
        for k in ("HOME", "DRAW", "AWAY"):
            out[k] /= s
    for x in range(10):
        code = 5 + x * 10
        ok = f"p_o{code:02d}"
        uk = f"p_u{code:02d}"
        if ok in t:
            out[f"O{x}.5"] = float(t[ok])
        if uk in t:
            out[f"U{x}.5"] = float(t[uk])
    return out


def bookmaker_odds(t: dict) -> dict[str, float]:
    out = {
        "HOME": float(t.get("odds_1x2_home", 0) or 0),
        "DRAW": float(t.get("odds_1x2_draw", 0) or 0),
        "AWAY": float(t.get("odds_1x2_away", 0) or 0),
    }
    for x in range(10):
        code = 5 + x * 10
        if f"odds_o{code:02d}" in t:
            out[f"O{x}.5"] = float(t[f"odds_o{code:02d}"])
        if f"odds_u{code:02d}" in t:
            out[f"U{x}.5"] = float(t[f"odds_u{code:02d}"])
    return out


def _monotone_over_targets(values: list[float]) -> list[float]:
    # Enforce non-increasing total-over probabilities without introducing
    # future/result information.
    out = [min(1 - 1e-6, max(1e-6, float(v))) for v in values]
    for i in range(1, len(out)):
        if out[i] > out[i - 1] - 1e-6:
            out[i] = max(1e-6, out[i - 1] - 1e-6)
    return out


def blended_constraint_targets(t: dict, prior: np.ndarray, policy: dict, stack_model: dict | None = None):
    book = bookmaker_market_probs(t)
    hist = market_probabilities_from_grid(prior)
    blend = policy["scoreCalibration"]
    home = book["HOME"]
    draw = book["DRAW"]

    overs = []
    for x in range(10):
        key = f"O{x}.5"
        bp = book[key]
        hp = hist[key]
        w = float(blend["bookWeightDefault"])
        if key in ("O1.5", "O2.5"):
            w = float(blend["bookWeightLearnableTotals"])
        elif key == "O3.5":
            w = float(blend["bookWeightO35"])
        q = w * bp + (1.0 - w) * hp
        # Retain V1's independently useful stack only as a small contributor.
        if stack_model and key in ("O1.5", "O2.5"):
            spec = stack_model.get("stackModels", {}).get(key)
            if spec:
                try:
                    sp = manual_logistic_probability(spec, t)
                    sw = float(blend["stackWeight"])
                    q = (1.0 - sw) * q + sw * sp
                except Exception:
                    pass
        overs.append(q)
    overs = _monotone_over_targets(overs)
    targets = np.array([home, draw] + overs, dtype=float)
    return targets, book, hist


def maxent_calibrate(prior: np.ndarray, targets: np.ndarray, policy: dict):
    prior = normalize(np.maximum(prior, 1e-12))
    F = _GRID_FEATURES
    reg = float(policy["scoreCalibration"]["l2Regularization"])
    theta = np.zeros(F.shape[1], dtype=float)
    max_iter = int(policy["scoreCalibration"]["maxIterations"])
    tol = float(policy["scoreCalibration"]["tolerance"])
    for _ in range(max_iter):
        logits = np.log(prior) + F @ theta
        logits -= float(np.max(logits))
        p = np.exp(logits)
        p /= p.sum()
        mean = F.T @ p
        grad = mean - targets + reg * theta
        if float(np.max(np.abs(grad))) < tol:
            break
        centered = F - mean
        hess = (centered.T * p) @ centered + reg * np.eye(F.shape[1])
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            step = np.linalg.pinv(hess) @ grad
        # Damped Newton keeps the update numerically stable on extreme ladders.
        scale = 1.0
        if float(np.max(np.abs(step))) > 4.0:
            scale = 4.0 / float(np.max(np.abs(step)))
        theta -= scale * step
    logits = np.log(prior) + F @ theta
    logits -= float(np.max(logits))
    p = np.exp(logits)
    p /= p.sum()
    residual = float(np.max(np.abs(F.T @ p - targets)))
    return p, residual


def uncertainty_and_meta(t: dict, final_grid: np.ndarray, evidence: dict, policy: dict):
    score_probs = market_probabilities_from_grid(final_grid)
    book = bookmaker_market_probs(t)
    odds = bookmaker_odds(t)
    dcfg = policy["decision"]
    regime: RegimeState = evidence["regime"]
    pair_n = int(evidence["rawPairN"])
    support_factor = min(1.0, math.sqrt(max(pair_n, 0) / float(dcfg["pairSupportScale"])))
    monitored = ["O1.5", "O2.5", "O3.5", "HOME", "DRAW", "AWAY"]
    disagreement = max(abs(score_probs[k] - book[k]) for k in monitored if k in book)
    disagreement_norm = min(1.0, disagreement / float(dcfg["disagreementScale"]))
    uncertainty = min(1.0,
        float(dcfg["supportPenaltyWeight"]) * (1.0 - support_factor)
        + float(dcfg["driftPenaltyWeight"]) * regime.score
        + float(dcfg["disagreementPenaltyWeight"]) * disagreement_norm
    )
    margin = float(dcfg["baseMargin"]) + float(dcfg["marginSlope"]) * uncertainty

    # Conservative routing: only use score-model probabilities as decision
    # probabilities where the challenger is explicitly routed to do so. Other
    # markets retain the bookmaker champion while the full score grid remains
    # available for coherent research probabilities and correct-score output.
    routing = dcfg.get("probabilityRouting", {})
    decision_probs = dict(score_probs)
    for key, role in routing.items():
        if role == "BOOKMAKER" and key in book:
            decision_probs[key] = book[key]
        elif role == "SCORE_MODEL" and key in score_probs:
            decision_probs[key] = score_probs[key]

    # Preserve the strongest V1 research hypothesis as an explicit agreement
    # candidate: historical identity and bookmaker must agree on O1.5 or U3.5;
    # confidence is the weaker of the two. The policy is still SHADOW_ONLY.
    consensus = None
    hist_o15 = t.get("p_hist_o15")
    hist_o35 = t.get("p_hist_o35")
    if hist_o15 is not None and hist_o35 is not None and pair_n >= int(dcfg["consensusPairSupportMinimum"]):
        c_o15 = min(float(hist_o15), float(book["O1.5"]))
        c_u35 = min(1.0 - float(hist_o35), float(book["U3.5"]))
        if c_o15 >= c_u35:
            ckey, cprob = "O1.5", c_o15
        else:
            ckey, cprob = "U3.5", c_u35
        if cprob >= float(dcfg["consensusMinimumConfidence"]):
            consensus = {"market": ckey, "probability": cprob}

    candidates = []
    candidate_keys = list(dcfg["candidateMarkets"])
    for key in candidate_keys:
        # If an O1.5/U3.5 consensus exists, use only its chosen direction from
        # that safety pair rather than letting raw bookmaker confidence outrank
        # the agreement signal.
        if consensus and key in ("O1.5", "U3.5"):
            if key != consensus["market"]:
                continue
            p = float(consensus["probability"])
            source = "BOOKMAKER_IDENTITY_CONSENSUS"
        else:
            if key not in decision_probs:
                continue
            p = float(decision_probs[key])
            source = routing.get(key, "SCORE_MODEL")
        if key not in odds or odds[key] <= 0:
            continue
        od = float(odds[key])
        lower = max(0.0, p - margin)
        ev = p * od - 1.0
        min_odds = float(dcfg["consensusMinOdds"]) if source == "BOOKMAKER_IDENTITY_CONSENSUS" else float(dcfg["minOdds"])
        max_unc = float(dcfg["consensusMaxUncertainty"]) if source == "BOOKMAKER_IDENTITY_CONSENSUS" else float(dcfg["maxUncertainty"])
        if od < min_odds or od > float(dcfg["maxOdds"]):
            continue
        if p < float(dcfg["minProbability"]) or lower < float(dcfg["minLowerProbability"]):
            continue
        if uncertainty > max_unc:
            continue
        if ev < float(dcfg["minExpectedValue"]):
            continue
        utility = lower + float(dcfg["valueUtilityWeight"]) * max(-0.10, min(0.20, ev))
        if source == "BOOKMAKER_IDENTITY_CONSENSUS":
            utility += float(dcfg["consensusUtilityBonus"])
        candidates.append({
            "market": key,
            "source": source,
            "probability": p,
            "lowerProbability": lower,
            "odds": od,
            "expectedValue": ev,
            "utility": utility,
        })
    candidates.sort(key=lambda x: (-x["utility"], -x["probability"], x["market"]))

    # Accuracy-first meta-selector. At V2 launch only the independently frozen
    # bookmaker+identity agreement hypothesis is allowed to produce the primary
    # shadow PLAY decision. All other candidates remain recorded for learning and
    # future promotion, but the machine says PASS rather than force a weaker edge.
    selection = None
    if consensus:
        for cand in candidates:
            if cand["source"] != "BOOKMAKER_IDENTITY_CONSENSUS":
                continue
            if cand["odds"] < float(dcfg["consensusMinOdds"]):
                continue
            if uncertainty > float(dcfg["consensusMaxUncertainty"]):
                continue
            selection = cand
            break
    if selection is None and bool(dcfg.get("allowFallbackGeneric", False)):
        selection = candidates[0] if candidates else None

    return {
        "uncertaintyIndex": uncertainty,
        "uncertaintyMargin": margin,
        "pairSupport": pair_n,
        "supportFactor": support_factor,
        "maxBookModelDisagreement": disagreement,
        "regimeState": regime.state,
        "regimeScore": regime.score,
        "consensusCandidate": consensus,
        "selection": selection,
        "candidates": candidates,
        "decisionProbabilities": decision_probs,
    }


def evidence_state_digest(target: dict, prior: np.ndarray, evidence: dict, final_grid: np.ndarray, meta: dict):
    regime: RegimeState = evidence["regime"]
    payload = {
        "eventId": target["event_id"],
        "freezeId": target["freeze_id"],
        "capturedAtUtc": target["captured_at_utc"],
        "book": bookmaker_market_probs(target),
        "rawPairN": evidence["rawPairN"],
        "rawHomeN": evidence["rawHomeN"],
        "rawAwayN": evidence["rawAwayN"],
        "regime": {
            "score": regime.score,
            "state": regime.state,
            "js": regime.js,
            "maxRateShift": regime.max_rate_shift,
            "meanGoalShift": regime.mean_goal_shift,
        },
        "priorMarkets": market_probabilities_from_grid(prior),
        "finalMarkets": market_probabilities_from_grid(final_grid),
        "meta": meta,
    }
    return sha256_text(canonical_json(payload))


def load_v2_policy() -> dict:
    d = json.loads(V2_MODEL.read_text(encoding="utf-8"))
    payload = dict(d)
    expected = payload.pop("modelSha256", None)
    if expected and sha256_text(canonical_json(payload)) != expected:
        raise RuntimeError("V2 model policy SHA mismatch")
    return d


def ensure_v2_shadow_db() -> sqlite3.Connection:
    V2_SHADOW_DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(V2_SHADOW_DB)
    c.row_factory = sqlite3.Row
    c.executescript(V2_SHADOW_SCHEMA.read_text(encoding="utf-8"))
    return c
