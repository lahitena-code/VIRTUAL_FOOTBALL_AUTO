# VFA Intelligence V2 — Score Distribution + Regime + Meta-Selector

## Purpose

V2 turns the existing evidence engine into a **parallel, self-updating predictive lab** while preserving the current Phase-2 O2.5 Rank #2 experiment exactly as frozen.

It does **not** write to `database/virtual_football_auto.db`, does not reconstruct historical odds, does not auto-promote models, and does not authorize automatic staking.

## New intelligence layers

### 1. Coherent full-time score distribution

For every pre-kickoff fixture V2 estimates one joint probability grid:

`P(home goals = h, away goals = a)` for score cells 0–10 (10 means 10+ for tail handling).

From that one grid it derives mutually consistent probabilities for:

- 1X2;
- O/U 0.5 through 9.5;
- GG/NG;
- home-team and away-team totals;
- exact-score rankings;
- exact-total-goal probabilities.

This prevents separate market models from freely contradicting one another.

### 2. Hierarchical temporal learning

The historical prior partially pools information through:

`global -> league -> home-role team / away-role team -> ordered pair -> recent regime`.

Evidence is exponentially recency-weighted with a fixed 21-day half-life. Sparse pairs fall back toward team and league evidence instead of overfitting a small sample.

Historical warehouse results become usable only after a conservative 10-minute settlement lag. Live verified results use their genuine `observed_at_utc` timestamp. This is stricter than merely requiring an earlier kickoff.

### 3. Regime/drift detector

For each league, V2 compares the latest 2,000 settled games with a longer 10,000-game reference window using:

- Jensen-Shannon score-distribution divergence;
- shifts in O1.5/O2.5/O3.5/GG rates;
- mean-goal shift.

The state is `STABLE`, `WATCH`, `HIGH`, or `INSUFFICIENT`. Drift increases uncertainty and recent evidence receives more weight.

### 4. Bookmaker-aware coherent calibration

The historical score prior is calibrated with a maximum-entropy layer against the genuine SportyBet 1X2 and total-goal probability ladder.

Routing remains conservative:

- bookmaker is retained as champion for 1X2, O1.5 and O3.5 decision probabilities;
- V2 full-score O2.5 is a shadow challenger because the retrospective diagnostic showed a small log-loss/Brier improvement;
- the previously frozen O1.5/U3.5 bookmaker+identity consensus is retained as the accuracy-first selection hypothesis;
- all other score-distribution outputs remain shadow research until fresh evidence promotes them.

### 5. Uncertainty + explicit PASS

V2 combines:

- ordered-pair support;
- regime drift;
- bookmaker/model disagreement.

The output is an uncertainty index and margin. The primary meta-selector does **not** force a bet. At launch it uses:

`BOOKMAKER + HISTORICAL IDENTITY AGREEMENT -> one market or PASS`.

Other candidate markets are still frozen and settled so they can learn/prove themselves without contaminating the live decision.

## Retrospective diagnostics on existing prospective-origin evidence

These diagnostics use the 711 already-settled prospective-origin canonical examples. They are useful engineering checks but **are not fresh independent prospective proof**.

| Measure | V2 | SportyBet baseline |
|---|---:|---:|
| O1.5 log loss | 0.541457 | 0.541382 |
| O2.5 log loss | **0.670031** | 0.670913 |
| O3.5 log loss | 0.567745 | **0.567013** |
| 1X2 log loss | 1.081103 | **1.080891** |
| 1X2 accuracy | **41.49%** | 41.07% |

The score challenger is therefore **not** allowed to replace the bookmaker globally. The routing keeps the bookmaker where it is stronger.

The accuracy-first meta-selector produced this retrospective diagnostic:

- selections: **488 / 711**;
- wins: **397**;
- hit rate: **81.35%**;
- average odds: **1.235**;
- flat-stake diagnostic ROI: **+0.30%**.

Again: the architecture was designed using existing evidence, so those figures are **not a production claim**. The exact V2 policy is now sealed and must accumulate fresh pre-kickoff shadow predictions.

Full-score research diagnostics:

- exact-score top-1 accuracy: about **12.38%**;
- exact-score top-3 coverage: about **33.33%**;
- mean exact-score log loss: about **2.947**.

## Live workflow

After a genuine prematch capture is imported and while fixtures remain pre-kickoff:

```bash
python -m intelligence.predict_matrix_v2 --latest
```

After genuine later results are imported:

```bash
python -m intelligence.settle_matrix_v2
python -m intelligence.status_v2
```

Learning status:

```bash
python -m intelligence.learning_status_v2
```

Promotion gate:

```bash
python -m intelligence.promotion_gate_v2
```

Read-only safety audit:

```bash
python -m intelligence.audit_v2
```

## Promotion rule

V2 remains shadow-only until at least the preregistered evidence gates are met. Even then promotion is manual: a new immutable version must be created and prospectively validated. V2 never rewrites Phase 2.
