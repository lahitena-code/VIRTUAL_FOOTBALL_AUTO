# VIRTUAL_FOOTBALL_AUTO — COLLECTION SUBSYSTEM

## PURPOSE

This subsystem handles data collection for VIRTUAL_FOOTBALL_AUTO.

It contains two strictly separated data lanes:

### 1. LIVE PROSPECTIVE LANE

Genuine SportyBet prematch information captured before kickoff.

Permitted uses:
- immutable prematch freezes
- prospective predictions
- round-rank cohorts
- exact result settlement
- prospective model evaluation

Historical results must never be used to modify an already-frozen prospective prediction.

### 2. HISTORICAL RESEARCH LANE

Historical completed SportyBet virtual-football results.

Permitted uses:
- historical scoring behaviour
- league/team/round research
- settlement reconstruction from genuine final results
- market-outcome research
- regime/transition research
- feature/model research

Historical result-only records MUST NOT be treated as historical prematch odds.

If genuine historical prematch prices are not captured from an authentic source,
they must remain UNKNOWN.

## HARD FIREWALL

Never:

- reconstruct historical odds from final results
- infer missing historical odds
- copy current odds backward
- label reconstructed probabilities as bookmaker probabilities
- contaminate prospective freezes with future results
- overwrite raw historical captures
- alter Phase-2 O25 Rank #2 protocol using interim historical discoveries

## INITIAL HISTORICAL PROBE POLICY

The first historical API investigation is READ ONLY.

It may:

- inspect SportyBet result responses
- test pagination
- determine historical depth
- inspect event identity
- inspect returned score/period/league fields
- archive explicitly approved probe responses

It may NOT:

- write to virtual_football_auto.db
- modify existing historical tables
- modify prospective tables
- create model training rows
- change Phase-2 rules

Database writes remain ZERO until a historical warehouse design is separately
reviewed and approved.
