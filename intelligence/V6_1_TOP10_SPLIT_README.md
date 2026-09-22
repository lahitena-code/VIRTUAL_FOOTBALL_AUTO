# VFA V6.1 Top-10 Split Prospective Research

Experiment:

`V6_1_TOP10_SPLIT_RESEARCH_20260920`

This layer does not replace the existing V6.1 historical Top-N tournament.

It prospectively applies the already established V6.1 selector:

- family: O15_ONLY
- market: Over 1.5
- minimum odds: 1.35
- maximum odds: 3.00
- maximum selections from one league: 3
- combined selection size: up to 10
- ranking:
  source probability descending,
  odds ascending,
  event ID ascending

The league cap is applied while constructing the combined Top-10.

After ranking:

- TOP5_A = overall ranks 1-5
- TOP5_B = overall ranks 6-10

The groups are not independently reranked.

If fewer than ten selections qualify, no selections are invented or padded.

If fewer than five qualify, TOP5_B is empty.

The freeze command refuses to create a prospective cohort after the first
kickoff of the source prematch batch.

The main SQLite database is opened read-only and query-only.

No betting authority is granted.

Automatic staking remains disabled.

## Dry run a new prematch batch

    python -m intelligence.v6_1_top10_split_freeze \
      raw_data/prematch_har/<PREMATCH_FILE>.json

## Freeze it prospectively

    python -m intelligence.v6_1_top10_split_freeze \
      raw_data/prematch_har/<PREMATCH_FILE>.json \
      --freeze

Run `--freeze` only after the normal prematch ingestion has completed and
before the first kickoff.

## Score after genuine results are imported

Display only:

    python -m intelligence.v6_1_top10_split_score \
      intelligence/v6_1_shadow/freezes/<TOP10_SPLIT_FREEZE>.json

Write a scorecard:

    python -m intelligence.v6_1_top10_split_score \
      intelligence/v6_1_shadow/freezes/<TOP10_SPLIT_FREEZE>.json \
      --write-report

The scorer never recalculates group membership. It scores the immutable
prospectively frozen A and B groups exactly as they were frozen.
