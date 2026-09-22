from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
LIVE_DB = ROOT / "database" / "virtual_football_auto.db"
HIST_SCORE_DB = ROOT / "collection" / "historical" / "validated" / "vfa_historical_score_settlements_2026_v1.sqlite"
SEALED_HIST_MODEL = ROOT / "collection" / "historical" / "prospective_shadow" / "prospective_shadow_model_v1.json"
STACK_MODEL = ROOT / "intelligence" / "models" / "odds_history_stack_v1.json"
SHADOW_DB = ROOT / "intelligence" / "shadow" / "vfa_intelligence_shadow_v1.sqlite"
SHADOW_SCHEMA = ROOT / "intelligence" / "shadow_schema_v1.sql"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def iso_to_ms(s: str) -> int:
    return int(parse_utc(s).timestamp() * 1000)


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def connect_ro(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def tier_from_confidence(p: float | None) -> str | None:
    if p is None:
        return None
    if p >= 0.80:
        return "A"
    if p >= 0.75:
        return "B"
    if p >= 0.70:
        return "C"
    return None


def load_stack_model() -> dict:
    return json.loads(STACK_MODEL.read_text(encoding="utf-8"))


def load_sealed_hist_model() -> dict:
    return json.loads(SEALED_HIST_MODEL.read_text(encoding="utf-8"))


def sealed_identity_probability(model: dict, league: str, market: str, home: str, away: str):
    """Exact V1 sealed historical hierarchical team->pair probability.

    Returns (probability, pair_support). No fuzzy matching.
    """
    info = model.get("leagues", {}).get(league, {}).get("markets", {}).get(market)
    if not info:
        return None, 0

    base = float(info["baselineProbability"])
    team_alpha = float(info["teamAlpha"])
    pair_alpha = float(info["pairAlpha"])

    h = info.get("homeRoleStats", {}).get(home)
    a = info.get("awayRoleStats", {}).get(away)

    h_n = int(h["n"]) if h else 0
    h_s = int(h["successes"]) if h else 0
    a_n = int(a["n"]) if a else 0
    a_s = int(a["successes"]) if a else 0

    home_rate = (h_s + team_alpha * base) / (h_n + team_alpha)
    away_rate = (a_s + team_alpha * base) / (a_n + team_alpha)
    team_prior = (home_rate + away_rate) / 2.0

    pair_n = 0
    pair_s = 0
    for row in info.get("orderedPairStats", []):
        if row.get("homeTeam") == home and row.get("awayTeam") == away:
            pair_n = int(row["n"])
            pair_s = int(row["successes"])
            break

    p = (pair_s + pair_alpha * team_prior) / (pair_n + pair_alpha)
    return max(1e-6, min(1 - 1e-6, float(p))), pair_n


def read_freeze_quotes(c: sqlite3.Connection, freeze_id: str) -> dict:
    rows = c.execute(
        """
        SELECT market_code,line_value,outcome_name,odds_decimal,source_probability
        FROM market_quotes
        WHERE freeze_id=?
        """,
        (freeze_id,),
    ).fetchall()

    out: dict[str, float] = {}
    odds: dict[str, float] = {}
    for q in rows:
        if q["source_probability"] is None:
            continue
        name = str(q["outcome_name"] or "").strip().lower()
        if q["market_code"] == "1X2":
            key = {"home": "home", "draw": "draw", "away": "away"}.get(name)
            if key:
                out[f"p_1x2_{key}"] = float(q["source_probability"])
                odds[f"odds_1x2_{key}"] = float(q["odds_decimal"])
        elif q["market_code"] == "TOTALS" and q["line_value"] is not None:
            line = float(q["line_value"])
            code = int(round(line * 10))
            if name.startswith("over"):
                out[f"p_o{code:02d}"] = float(q["source_probability"])
                odds[f"odds_o{code:02d}"] = float(q["odds_decimal"])
            elif name.startswith("under"):
                out[f"p_u{code:02d}"] = float(q["source_probability"])
                odds[f"odds_u{code:02d}"] = float(q["odds_decimal"])
    out.update(odds)
    return out


def latest_eligible_source_batch(source_filename: str | None = None):
    c = connect_ro(LIVE_DB)
    try:
        if source_filename:
            row = c.execute(
                """
                SELECT batch_id,source_filename,imported_at_utc
                FROM import_batches
                WHERE batch_type='PREMATCH_HAR'
                  AND status='COMPLETED'
                  AND source_filename=?
                ORDER BY imported_at_utc DESC
                LIMIT 1
                """,
                (source_filename,),
            ).fetchone()
        else:
            row = c.execute(
                """
                SELECT batch_id,source_filename,imported_at_utc
                FROM import_batches
                WHERE batch_type='PREMATCH_HAR'
                  AND status='COMPLETED'
                  AND rows_accepted>0
                ORDER BY imported_at_utc DESC
                LIMIT 1
                """
            ).fetchone()
        return dict(row) if row else None
    finally:
        c.close()


def batch_prediction_targets(batch_id: str, now: datetime | None = None):
    now = now or datetime.now(timezone.utc)
    c = connect_ro(LIVE_DB)
    try:
        rows = c.execute(
            """
            SELECT pf.freeze_id,pf.source_batch_id,pf.captured_at_utc,
                   f.event_id,f.kickoff_utc,f.league_key,
                   vl.league_name AS league,
                   th.display_name AS home,ta.display_name AS away
            FROM prematch_freezes pf
            JOIN fixtures f ON f.event_id=pf.event_id
            JOIN virtual_leagues vl ON vl.league_key=f.league_key
            JOIN teams th ON th.team_key=f.home_team_key
            JOIN teams ta ON ta.team_key=f.away_team_key
            JOIN freeze_seals fs ON fs.freeze_id=pf.freeze_id
            WHERE pf.source_batch_id=?
              AND f.origin='PROSPECTIVE_PREMATCH'
            ORDER BY f.kickoff_utc,f.league_key,f.event_id
            """,
            (batch_id,),
        ).fetchall()
        out = []
        for r in rows:
            kickoff = parse_utc(r["kickoff_utc"])
            if now >= kickoff:
                continue
            known = c.execute(
                "SELECT 1 FROM verified_results WHERE event_id=?",
                (r["event_id"],),
            ).fetchone()
            observed = c.execute(
                "SELECT 1 FROM result_observations WHERE event_id=? LIMIT 1",
                (r["event_id"],),
            ).fetchone()
            if known or observed:
                continue
            x = dict(r)
            x.update(read_freeze_quotes(c, r["freeze_id"]))
            out.append(x)

        # O2.5 relative rank within source batch + exact league/kickoff round.
        groups = defaultdict(list)
        for x in out:
            if "p_o25" in x:
                groups[(x["league_key"], x["kickoff_utc"])].append(x)
        for g in groups.values():
            ordered = sorted(g, key=lambda z: (-z["p_o25"], z["event_id"]))
            n = len(ordered)
            for i, x in enumerate(ordered, start=1):
                x["o25_rank"] = i
                x["round_size"] = n
                x["o25_rank_pct"] = (i - 1) / (n - 1) if n > 1 else 0.5
        for x in out:
            x.setdefault("o25_rank", 99)
            x.setdefault("round_size", 0)
            x.setdefault("o25_rank_pct", 0.5)
        return out
    finally:
        c.close()


def _warehouse_max_ms() -> int:
    c = connect_ro(HIST_SCORE_DB)
    try:
        return int(c.execute("SELECT MAX(kickoff_ms) FROM score_settlements").fetchone()[0])
    finally:
        c.close()


def dynamic_historical_features(targets: list[dict], market_alphas: dict[str, dict]):
    """Build strictly-before-kickoff historical identity features.

    Uses the validated score warehouse plus verified live results strictly after
    that warehouse cutoff. It never uses a result at the same/later kickoff.
    """
    if not targets:
        return targets

    markets = sorted(market_alphas)
    target_order = sorted(range(len(targets)), key=lambda i: (iso_to_ms(targets[i]["kickoff_utc"]), targets[i]["event_id"]))

    hc = connect_ro(HIST_SCORE_DB)
    try:
        cols = ["kickoff_ms", "league", "home_team", "away_team"] + [f"ft_{m.lower().replace('.', '')}" for m in []]
        # Explicit columns avoid market-name ambiguity.
        hist_rows = hc.execute(
            """
            SELECT kickoff_ms,league,home_team,away_team,
                   ft_o15,ft_o25,ft_o35,ft_gg
            FROM score_settlements
            ORDER BY kickoff_ms,event_id
            """
        ).fetchall()
        max_hist_ms = int(hc.execute("SELECT MAX(kickoff_ms) FROM score_settlements").fetchone()[0])
    finally:
        hc.close()

    # Add only live verified results beyond warehouse cutoff so no historical
    # row can be double-counted.
    lc = connect_ro(LIVE_DB)
    try:
        extra_rows = lc.execute(
            """
            SELECT f.kickoff_utc,vl.league_name,th.display_name,ta.display_name,
                   ro.home_goals,ro.away_goals
            FROM verified_results vr
            JOIN result_observations ro ON ro.result_observation_id=vr.result_observation_id
            JOIN fixtures f ON f.event_id=vr.event_id
            JOIN virtual_leagues vl ON vl.league_key=f.league_key
            JOIN teams th ON th.team_key=f.home_team_key
            JOIN teams ta ON ta.team_key=f.away_team_key
            WHERE CAST(strftime('%s',f.kickoff_utc) AS INTEGER)*1000 > ?
            ORDER BY f.kickoff_utc,f.event_id
            """,
            (max_hist_ms,),
        ).fetchall()
    finally:
        lc.close()

    stream = []
    for r in hist_rows:
        stream.append((int(r[0]), r[1], r[2], r[3], int(r[4]), int(r[5]), int(r[6]), int(r[7])))
    for r in extra_rows:
        k = iso_to_ms(r[0])
        hg, ag = int(r[4]), int(r[5])
        total = hg + ag
        stream.append((k, r[1], r[2], r[3], int(total >= 2), int(total >= 3), int(total >= 4), int(hg > 0 and ag > 0)))
    stream.sort(key=lambda z: z[0])

    keys = ["O1.5", "O2.5", "O3.5", "GG"]
    league_n = defaultdict(int)
    home_n = defaultdict(int)
    away_n = defaultdict(int)
    pair_n = defaultdict(int)
    league_s = {m: defaultdict(int) for m in keys}
    home_s = {m: defaultdict(int) for m in keys}
    away_s = {m: defaultdict(int) for m in keys}
    pair_s = {m: defaultdict(int) for m in keys}

    j = 0
    for idx in target_order:
        t = targets[idx]
        cutoff = iso_to_ms(t["kickoff_utc"])
        while j < len(stream) and stream[j][0] < cutoff:
            _, lg, h, a, y15, y25, y35, ygg = stream[j]
            league_n[lg] += 1
            home_n[(lg, h)] += 1
            away_n[(lg, a)] += 1
            pair_n[(lg, h, a)] += 1
            for m, y in zip(keys, (y15, y25, y35, ygg)):
                league_s[m][lg] += y
                home_s[m][(lg, h)] += y
                away_s[m][(lg, a)] += y
                pair_s[m][(lg, h, a)] += y
            j += 1

        lg, h, a = t["league"], t["home"], t["away"]
        t["hist_pair_n"] = pair_n[(lg, h, a)]
        t["hist_home_n"] = home_n[(lg, h)]
        t["hist_away_n"] = away_n[(lg, a)]
        t["hist_league_n"] = league_n[lg]

        for m, hp in market_alphas.items():
            alpha_team = float(hp["alpha_team"])
            alpha_pair = float(hp["alpha_pair"])
            base = (league_s[m][lg] + 1.0) / (league_n[lg] + 2.0)
            hr = (home_s[m][(lg, h)] + alpha_team * base) / (home_n[(lg, h)] + alpha_team)
            ar = (away_s[m][(lg, a)] + alpha_team * base) / (away_n[(lg, a)] + alpha_team)
            team_prior = (hr + ar) / 2.0
            p = (pair_s[m][(lg, h, a)] + alpha_pair * team_prior) / (pair_n[(lg, h, a)] + alpha_pair)
            key = {"O1.5": "p_hist_o15", "O2.5": "p_hist_o25", "O3.5": "p_hist_o35", "GG": "p_hist_gg"}[m]
            t[key] = max(1e-6, min(1 - 1e-6, float(p)))
    return targets


def manual_logistic_probability(model_spec: dict, feature_row: dict) -> float:
    num = model_spec["numericFeatures"]
    means = model_spec["scalerMean"]
    scales = model_spec["scalerScale"]
    coef_num = model_spec["coefNumeric"]
    league_categories = model_spec["leagueCategories"]
    coef_league = model_spec["coefLeague"]
    z = float(model_spec["intercept"])
    for i, name in enumerate(num):
        value = float(feature_row[name])
        scale = float(scales[i]) or 1.0
        z += ((value - float(means[i])) / scale) * float(coef_num[i])
    league = feature_row["league"]
    if league in league_categories:
        z += float(coef_league[league_categories.index(league)])
    return max(1e-6, min(1 - 1e-6, sigmoid(z)))


def ensure_shadow_db() -> sqlite3.Connection:
    SHADOW_DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(SHADOW_DB)
    c.row_factory = sqlite3.Row
    c.executescript(SHADOW_SCHEMA.read_text(encoding="utf-8"))
    return c
