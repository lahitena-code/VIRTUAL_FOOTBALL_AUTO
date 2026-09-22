# VIRTUAL_FOOTBALL_AUTO

Standalone SportyBet virtual-football research and prospective evidence engine. **Never mix this project with MATRIX_QUANT_AUTO.**

## Current verified state

- 9,052 verified historical virtual results across the five approved leagues.
- 9,052 immutable HBV1 historical-behaviour snapshots built strictly from earlier kickoff groups.
- 789 genuine legacy prematch captures imported from audited SportyBet HAR files.
- 18,147 genuine quotes: 1X2 plus O/U 0.5–9.5. Historical BTTS/GG-NG odds were not present and are never fabricated.
- 769 canonical genuine odds-result examples.
- SQLite integrity and foreign keys pass; every imported prematch freeze precedes kickoff and is sealed.

## Research verdict (V1)

SportyBet's supplied source probabilities are the strongest validated baseline in the available sample. Pure KNN similarity was worse. Hybrid similarity did not improve overall log-loss/Brier. A capture-safe market + behaviour logistic fusion was also worse on the 641 strictly walk-forward targets. Therefore **no correction model is promoted**. The decision layer remains `PASS / RESEARCH_ONLY` until genuine prospective evidence demonstrates stable improvement.

This is intentional. The system must not manufacture an edge merely to produce bets.

## Important temporal rule

Legacy prematch captures can occur well before kickoff. `features/build_capture_safe_behavior_v1.py` uses a conservative 10-minute buffer and only results with kickoff before `capture_time - 10 minutes` when researching market/behaviour fusion. This avoids using matches that begin after the odds snapshot.

## Daily prospective workflow

From the project root:

```bash
python control/status.py
python audit/full_integrity.py
```

Import a genuine current SportyBet prematch HAR (dry-run first):

```bash
python -m ingestion.prematch.import_live_prematch /path/to/prematch.har --dry-run
python -m ingestion.prematch.import_live_prematch /path/to/prematch.har
```

Generate shadow probabilities/decisions:

```bash
python decision/shadow_predict.py
```

After the games finish, import a genuine SportyBet result HAR (dry-run first):

```bash
python -m ingestion.results.import_live_results /path/to/results.har --dry-run
python -m ingestion.results.import_live_results /path/to/results.har
```

Then review the accumulating prospective scorecard:

```bash
python evaluation/prospective_scorecard.py
```

The settlement importer accepts only `status=3`, `matchStatus=end`, exact fixture identity, and a result observation later than the prematch capture. It pairs every genuine freeze and designates the latest pre-kickoff freeze as the canonical prospective example.

## Research commands

```bash
python similarity/audit_odds_geometry_v1.py
python similarity/evaluate_similarity_v1.py
python features/build_capture_safe_behavior_v1.py
python models/evaluate_market_behavior_fusion_v1.py
pytest -q
```

## Promotion policy

A model is not production-ready because it has a higher hit rate on one sample. Promotion should require chronological prospective evidence, probability metrics (log-loss/Brier), calibration, adequate sample size, and stability by league/market. Until then, shadow outputs are recorded as `PASS`.

## Project boundaries

`PROJECT_IDENTITY.json` is authoritative. Historical missing odds are never reconstructed. Genuine legacy odds are explicitly marked as audited evidence. New evidence must come from real pre-kickoff captures and later real result captures.
