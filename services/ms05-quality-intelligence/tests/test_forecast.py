"""Exercise chronological validation and the evidence labels."""

from ms05_quality.forecast import evaluate


def test_simulation_is_explicit_and_validation_is_chronological():
    assert evaluate([], "operational")["status"] == "insufficient_data"
    result = evaluate([], "operational", simulate=True)
    assert result["source"] == "simulation"
    assert result["training_through"] < result["validation_from"] <= result["validation_through"]
    assert result["validation_count"] == 4
    assert 0 <= result["mae"] <= 1
