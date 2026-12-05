from analysis.recommendation_strategies import rank_candidates


def fixtures():
    return [
        {"direction": "wide", "coverage_rate": .8, "cooccurrence_count": 8,
         "features": [{"feature_key": "A", "work_count": 8}, {"feature_key": "B", "work_count": 8}]},
        {"direction": "rare-supported", "coverage_rate": .3, "cooccurrence_count": 0,
         "features": [{"feature_key": "C", "work_count": 3}, {"feature_key": "D", "work_count": 4}]},
    ]


def test_heat_prefers_wide_coverage_and_innovation_prefers_supported_rare_pair():
    assert rank_candidates(fixtures(), "heat", 10)[0]["direction"] == "wide"
    assert rank_candidates(fixtures(), "innovation", 10)[0]["direction"] == "rare-supported"


def test_robust_requires_stability_evidence_not_frequency():
    rows = fixtures()
    rows[0].update(stability_rate=.25, stable_work_count=1)
    rows[1].update(stability_rate=.9, stable_work_count=5)
    assert rank_candidates(rows, "robust", 10)[0]["direction"] == "rare-supported"


def test_explore_uses_positive_temporal_coverage_delta():
    rows = fixtures()
    deltas = {"A": {"coverage_rate_delta": -.1}, "B": {"coverage_rate_delta": -.1},
              "C": {"coverage_rate_delta": .2}, "D": {"coverage_rate_delta": .1}}
    assert rank_candidates(rows, "explore", 10, trend_deltas=deltas)[0]["direction"] == "rare-supported"


def test_innovation_rejects_single_work_accidents():
    rows = [{"direction": "one-off", "features": [{"feature_key": "X", "work_count": 1}, {"feature_key": "Y", "work_count": 4}]}]
    assert rank_candidates(rows, "innovation", 20) == []
