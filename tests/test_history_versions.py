from repohealth.history import movement


def test_movement_compares_only_same_methodology():
    old = {"day": "2026-09-27", "total": 86.0, "rank": 3, "methodology_version": "1.1"}
    current = {"day": "2026-09-29", "total": 70.0, "rank": 10, "methodology_version": "1.2"}
    assert movement([old, current], 30)["score_delta"] is None
    assert movement([old, current], 30)["rank_delta"] is None
    next_day = {"day": "2026-09-30", "total": 73.0, "rank": 8, "methodology_version": "1.2"}
    assert movement([old, current, next_day], 30)["score_delta"] == 3.0
    assert movement([old, current, next_day], 30)["rank_delta"] == 2
