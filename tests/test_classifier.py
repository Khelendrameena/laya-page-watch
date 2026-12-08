"""Classifier tests — heuristic + mock mode (asli model nahi chahiye).
Run: LAYA_MOCK=1 python -m pytest tests/ -q   (ya seedha python tests/test_classifier.py)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["LAYA_MOCK"] = "1"

from app.classifier import GenderClassifier, _verdict, chat_signals, heuristic_scores  # noqa: E402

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


def test_chat_signals():
    assert chat_signals("Stranger: M") == (1, 0)
    assert chat_signals("Stranger: F") == (0, 1)
    assert chat_signals("You: male hu") == (1, 0)
    assert chat_signals("Stranger: ladki hu") == (0, 1)
    assert chat_signals("Stranger: 22 M") == (1, 0)
    assert chat_signals("Stranger: f 20") == (0, 1)
    assert chat_signals("Stranger: M or f") == (0, 0)  # sawal hai
    assert chat_signals("Stranger: Hi\nStranger: Ok") == (0, 0)
    # Lambi article line is layer me nahi aati
    long_line = ("The reporter wrote that the young male athlete said "
                 "he was happy and male hu is not a phrase here at all.")
    assert chat_signals(long_line) == (0, 0)


def test_chat_classify():
    c = GenderClassifier()
    chat = ("You're now chatting with a random stranger!\n"
            "Stranger: M\nYou: hi\nStranger: Hi\nYou: male hu\nStranger: Ok")
    r = c.classify(chat)
    assert r["verdict"] == "man" and r["signal"] == "declared-man", r
    chat_f = ("You're now chatting with a random stranger!\n"
              "Stranger: F\nYou: hello\nStranger: hi")
    r = c.classify(chat_f)
    assert r["verdict"] == "woman" and r["signal"] == "declared-woman", r


if __name__ == "__main__":
    test_heuristic()
    test_verdict_rules()
    test_mock_classify()
    test_chat_signals()
    test_chat_classify()
    print("ALL TESTS PASSED")
