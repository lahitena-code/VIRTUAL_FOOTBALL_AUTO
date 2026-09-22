# SportyBet 1X2 Favourite Benchmark

Version 1.2 restricts pending fixtures to the exact latest completed prematch
batch that contains unresolved sealed events. Older unresolved batches are
excluded. Historical scoring and flat-stake favourite ROI are unchanged.
This patch adds a read-only research report. It does not alter V3, V4, V5.1,
their shadow databases, or the main observation database.

Install from the project root:

```bash
python -m zipfile -e VFA_SPORTYBET_1X2_BENCHMARK_V1_2_20260919.zip .
python -m py_compile intelligence/sportybet_1x2_benchmark.py tests/test_sportybet_1x2_benchmark.py
python -m unittest tests.test_sportybet_1x2_benchmark -v
python -m intelligence.sportybet_1x2_benchmark
```

To display SportyBet's predicted winner for every currently pending fixture:

```bash
python -m intelligence.sportybet_1x2_benchmark --show-pending
```

The benchmark uses only canonical prematch freezes and exact verified results.
The main database is opened in SQLite read-only mode with `query_only=ON`.
