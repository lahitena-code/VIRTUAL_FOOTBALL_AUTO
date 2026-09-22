import unittest

from intelligence.v6_1_top10_split_freeze import (
    CONFIG,
    select_ranked,
    split_groups,
    validate_ranked,
)

from intelligence.v6_1_selective_tournament import (
    pick_batch,
)


def event(
    event_id,
    probability,
    league,
    odds=1.35,
):
    return {
        "eventId": event_id,
        "freezeId": f"freeze-{event_id}",
        "sourceBatchId": "batch-1",
        "capturedAtUTC":
            "2026-01-01T09:00:00Z",
        "kickoffUTC":
            "2026-01-01T10:00:00Z",
        "league": league,
        "homeTeam": f"H-{event_id}",
        "awayTeam": f"A-{event_id}",
        "candidates": [
            {
                "market": "TOTALS",
                "line": "1.5",
                "selection": "OVER",
                "odds": odds,
                "sourceProbability":
                    probability,
            }
        ],
    }


class Top10SplitTests(
    unittest.TestCase
):
    def test_rank_5_6_boundary(self):
        rows = [
            event(
                f"e{i:02d}",
                0.90 - i / 100,
                f"L{i}",
            )
            for i in range(
                1,
                11,
            )
        ]

        ranked = select_ranked(
            rows
        )

        groups = split_groups(
            ranked
        )

        self.assertEqual(
            len(
                groups[
                    "TOP5_A"
                ]
            ),
            5,
        )

        self.assertEqual(
            len(
                groups[
                    "TOP5_B"
                ]
            ),
            5,
        )

        self.assertEqual(
            groups[
                "TOP5_A"
            ][4][
                "overallRank"
            ],
            5,
        )

        self.assertEqual(
            groups[
                "TOP5_B"
            ][0][
                "overallRank"
            ],
            6,
        )

    def test_fewer_than_ten_never_pads(self):
        rows = [
            event(
                f"e{i:02d}",
                0.90 - i / 100,
                f"L{i}",
            )
            for i in range(
                1,
                8,
            )
        ]

        ranked = select_ranked(
            rows
        )

        groups = split_groups(
            ranked
        )

        self.assertEqual(
            len(
                ranked
            ),
            7,
        )

        self.assertEqual(
            len(
                groups[
                    "TOP5_A"
                ]
            ),
            5,
        )

        self.assertEqual(
            len(
                groups[
                    "TOP5_B"
                ]
            ),
            2,
        )

    def test_less_than_five_makes_b_empty(self):
        rows = [
            event(
                "e1",
                0.80,
                "L1",
            ),
            event(
                "e2",
                0.79,
                "L2",
            ),
            event(
                "e3",
                0.78,
                "L3",
            ),
        ]

        ranked = select_ranked(
            rows
        )

        groups = split_groups(
            ranked
        )

        self.assertEqual(
            len(
                groups[
                    "TOP5_A"
                ]
            ),
            3,
        )

        self.assertEqual(
            groups[
                "TOP5_B"
            ],
            [],
        )

    def test_league_cap_applies_across_combined_top10(self):
        rows = []

        for i in range(
            1,
            7,
        ):
            rows.append(
                event(
                    f"eng{i}",
                    0.99 - i / 1000,
                    "England",
                )
            )

        for i in range(
            1,
            10,
        ):
            rows.append(
                event(
                    f"other{i}",
                    0.90 - i / 1000,
                    f"L{i}",
                )
            )

        ranked = select_ranked(
            rows
        )

        england = [
            item
            for item in ranked
            if item[
                "league"
            ]
            ==
            "England"
        ]

        self.assertEqual(
            len(
                england
            ),
            3,
        )

        validate_ranked(
            ranked
        )

    def test_deterministic_tie_break(self):
        rows = [
            event(
                "event-b",
                0.80,
                "L1",
                1.40,
            ),
            event(
                "event-a",
                0.80,
                "L2",
                1.40,
            ),
            event(
                "event-c",
                0.80,
                "L3",
                1.35,
            ),
        ]

        ranked = select_ranked(
            rows
        )

        self.assertEqual(
            [
                item[
                    "eventId"
                ]
                for item in ranked
            ],
            [
                "event-c",
                "event-a",
                "event-b",
            ],
        )

    def test_top5_a_equals_old_top5_algorithm(self):
        rows = [
            event(
                f"e{i:02d}",
                0.95 - i / 100,
                (
                    "England"
                    if i in {
                        1,
                        2,
                        3,
                        4,
                    }
                    else
                    f"L{i}"
                ),
            )
            for i in range(
                1,
                15,
            )
        ]

        old_top5 = pick_batch(
            rows,
            CONFIG,
            5,
        )

        new_top10 = select_ranked(
            rows,
            10,
        )

        self.assertEqual(
            [
                item[
                    "eventId"
                ]
                for item in old_top5
            ],
            [
                item[
                    "eventId"
                ]
                for item in new_top10[
                    :5
                ]
            ],
        )

    def test_no_duplicate_events(self):
        rows = [
            event(
                f"e{i:02d}",
                0.95 - i / 100,
                f"L{i}",
            )
            for i in range(
                1,
                11,
            )
        ]

        ranked = select_ranked(
            rows
        )

        ids = [
            item[
                "eventId"
            ]
            for item in ranked
        ]

        self.assertEqual(
            len(
                ids
            ),
            len(
                set(
                    ids
                )
            ),
        )

        validate_ranked(
            ranked
        )


if __name__ == "__main__":
    unittest.main()
