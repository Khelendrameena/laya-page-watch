"""Classifier tests — heuristic + mock mode (asli model nahi chahiye).
Run: LAYA_MOCK=1 python -m pytest tests/ -q   (ya seedha python tests/test_classifier.py)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["LAYA_MOCK"] = "1"

from app.classifier import GenderClassifier, _verdict, heuristic_scores  # noqa: E402

MAN_TEXT = ("He is a great player. The boy scored a century and his father "
            "was proud of him. The king praised the young man.")
WOMAN_TEXT = ("She is a great player. The girl won the match and her mother "
              "was proud of her. The queen praised the young woman.")
NEUTRAL_TEXT = ("The weather in Jaipur is hot today. The new metro line "
                "will open next month and tickets will cost twenty rupees.")


def test_heuristic():
    m, w = heuristic_scores(MAN_TEXT)
    assert m > 0.8 and w == 0.0, (m, w)
    m, w = heuristic_scores(WOMAN_TEXT)
    assert w > 0.8 and m == 0.0, (m, w)
    m, w = heuristic_scores(NEUTRAL_TEXT)
    assert m == 0.0 and w == 0.0, (m, w)


def test_verdict_rules():
    assert _verdict(0.9, 0.05) == "man"
    assert _verdict(0.05, 0.9) == "woman"
    assert _verdict(0.1, 0.1) == "neutral"
    assert _verdict(0.5, 0.45) == "mixed"


def test_mock_classify():
    c = GenderClassifier()
    assert c.classify(MAN_TEXT)["verdict"] == "man"
    assert c.classify(WOMAN_TEXT)["verdict"] == "woman"
    assert c.classify(NEUTRAL_TEXT)["verdict"] == "neutral"


if __name__ == "__main__":
    test_heuristic()
    test_verdict_rules()
    test_mock_classify()
    print("ALL TESTS PASSED")
