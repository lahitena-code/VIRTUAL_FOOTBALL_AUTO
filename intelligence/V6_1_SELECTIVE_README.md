# VFA V6.1 Selective Top-N Research

This research-only tournament asks whether the system can select a small list
from each 40-60 match prematch batch. It evaluates Top 3, 5, 7 and 10 lists.

The evaluation is chronological and batch grouped. Configuration choices are
made only inside prior training history. Each event contributes at most one
selection. Only stored 1X2 and totals quotes are used; GG/NG and double chance
are excluded because their independent prices are absent from this database.

Passing requires at least 200 selections, 70% accuracy, a 65% Wilson lower
bound, positive ROI, four positive outer folds and four outer folds reaching
70% accuracy. The program is PASS_ONLY, opens the main database read-only and
never authorizes staking.

Run with:

    python -m intelligence.v6_1_selective_tournament
