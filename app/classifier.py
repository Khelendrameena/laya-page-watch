"""Laya classifier — page ka text padh kar batata hai ki baat
aadmi (man) ke baare me ho rahi hai, aurat (woman) ke baare me,
dono ke baare me (mixed), ya kisi ke baare me nahi (neutral).

Model: convaiinnovations/laya-multilingual (322M mmBERT, NON-generative) —
typed questions ka jawab probabilities ke saath deta hai:
  - choice: text mainly kis ke baare me hai (man / woman / both / neither)
  - noul x2: P(text mainly about a man), P(text mainly about a woman)

Production rule (Shorts Generator wali hi): final = 0.6 * Laya + 0.4 * heuristic.
Laya na mile / load fail ho to 1.0 * heuristic, aur result me engine
saaf likha jata hai — kuch fake nahi hota.

LAYA_MOCK=1 par deterministic fake agent (sirf plumbing test ke liye,
result me engine="mock" saaf dikhega).
"""
from __future__ import annotations

import os
import re
import threading

os.environ.setdefault("USE_TF", "0")  # model-card gotcha: TF probe deadlock

MODEL_ID = os.environ.get("LAYA_MODEL", "convaiinnovations/laya-multilingual")
MOCK = os.environ.get("LAYA_MOCK", "") == "1"

QUESTIONS: dict = {
    "about_whom": {
        "type": "choice",
        "instructions": "Who is the text in `body` mainly about?",
        "criteria": {
            "man": "a man, men, a boy or a male person",
            "woman": "a woman, women, a girl or a female person",
            "both": "both men and women, about equally",
            "neither": "neither — things, places, events, products or abstract topics",
        },
    },
    "about_man": {
        "type": "noul",
        "instructions": "Is `body` mainly about a man, men or a male person?",
    },
    "about_woman": {
        "type": "noul",
        "instructions": "Is `body` mainly about a woman, women or a female person?",
    },
}

# --- Heuristic (keyword) layer -------------------------------------------
# English + Hinglish (Roman) + Hindi (Devanagari) gender words.
_MAN_WORDS = [
    "he", "him", "his", "himself", "man", "men", "boy", "boys", "male",
    "mr", "actor", "king", "prince", "father", "brother", "son", "husband",
    "ladka", "ladke", "aadmi", "aadmiyon", "bhai", "beta", "pati",
    "लड़का", "लड़के", "आदमी", "पुरुष", "भाई", "बेटा", "पति", "राजा",
]
_WOMAN_WORDS = [
    "she", "her", "hers", "herself", "woman", "women", "girl", "girls",
    "female", "mrs", "miss", "ms", "actress", "queen", "princess", "mother",
    "sister", "daughter", "wife",
    "ladki", "ladkiyan", "aurat", "auraton", "behen", "beti", "patni",
    "लड़की", "लड़कियाँ", "लड़कियां", "औरत", "महिला", "बहन", "बेटी", "पत्नी", "रानी",
]
_MAN_RE = re.compile(r"\b(" + "|".join(map(re.escape, _MAN_WORDS)) + r")\b",
                     re.IGNORECASE)
_WOMAN_RE = re.compile(r"\b(" + "|".join(map(re.escape, _WOMAN_WORDS)) + r")\b",
                       re.IGNORECASE)


def heuristic_scores(text: str) -> tuple[float, float]:
    """(p_man, p_woman) sirf keyword counts se — dono ka yog <= 1."""
    m = len(_MAN_RE.findall(text))
    w = len(_WOMAN_RE.findall(text))
    total = m + w
    if total == 0:
        return 0.0, 0.0
    return m / total, w / total


# --- Chat declaration layer ----------------------------------------------
# Random-chat / comment style chhoti lines me log khud declare karte
# hain: "M", "F", "male hu", "ladki hu", "22 M", "i am female" ...
# Ye signal page ke BAARE me nahi, bolne wale ke baare me hai — Laya
# (jo 'text kis ke baare me hai' batata hai) isse miss kar deta hai,
# isliye alag deterministic layer. Sirf chhoti (<60 chars) lines par
# lagta hai taaki article ke lambe sentences isme na aayein — wo model
# aur heuristic ka kaam hai. "M or F?" jaise SAWAAL declaration nahi.
_DECL_LABEL = re.compile(r"^\s*(stranger|you|me|partner)\s*:\s*",
                         re.IGNORECASE)
_DECL_Q = re.compile(
    r"\b(m|male|boy)\b[^.\n]{0,8}\bor\b[^.\n]{0,8}\b(f|female|girl)\b"
    r"|\b(f|female|girl)\b[^.\n]{0,8}\bor\b[^.\n]{0,8}\b(m|male|boy)\b",
    re.IGNORECASE)
_MAN_DECL = [re.compile(p, re.IGNORECASE) for p in (
    r"^(m|male|boy|ladka|aadmi)[.!]*$",
    r"^(m|male)\s*\d{1,2}[.!]*$",
    r"^\d{1,2}\s*(m|male)[.!]*$",
    r"\b(male|ladka|boy|aadmi)\s+(hu|hun|hoon|here|this side)\b",
    r"\b(i am|i'm|im|mai|main|myself)\s+(a\s+)?(male|man|boy|ladka)\b",
)]
_WOMAN_DECL = [re.compile(p, re.IGNORECASE) for p in (
    r"^(f|female|girl|ladki|aurat)[.!]*$",
    r"^(f|female)\s*\d{1,2}[.!]*$",
    r"^\d{1,2}\s*(f|female)[.!]*$",
    r"\b(female|ladki|girl|aurat)\s+(hu|hun|hoon|here|this side)\b",
    r"\b(i am|i'm|im|mai|main|myself)\s+(a\s+)?(female|woman|girl|ladki)\b",
)]


def chat_signals(text: str) -> tuple[int, int]:
    """(man_declarations, woman_declarations) — chhoti lines me khud
    bole gaye gender declarations ki ginti."""
    dm = dw = 0
    for raw in (text or "").split("\n"):
        line = _DECL_LABEL.sub("", raw).strip()
        if not line or len(line) > 60:
            continue
        if _DECL_Q.search(line):
            continue  # "M or F?" sawal hai, jawab nahi
        if any(p.search(line) for p in _MAN_DECL):
            dm += 1
        if any(p.search(line) for p in _WOMAN_DECL):
            dw += 1
    return dm, dw


def _noul_prob(ans: dict) -> float | None:
    if not isinstance(ans, dict):
        return None
    for k in ("noul", "probability", "p_true", "value"):
        v = ans.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def _choice_probs(ans: dict) -> dict:
    if not isinstance(ans, dict):
        return {}
    probs = ans.get("probabilities") or ans.get("probs") or {}
    return probs if isinstance(probs, dict) else {}


class _MockAgent:
    """Deterministic fake — keyword share ko hi probability bana deta hai."""

    def predict(self, state, questions):
        text = (state or {}).get("body", "")
        pm, pw = heuristic_scores(text)
        answers = {}
        for qid in questions:
            if qid == "about_whom":
                probs = {"man": pm, "woman": pw, "both": 0.0,
                         "neither": max(0.0, 1.0 - pm - pw)}
                pick = max(probs, key=probs.get)
                answers[qid] = {"type": "choice", "choice": pick,
                                "probabilities": probs, "confidence": 0.5}
            elif qid == "about_man":
                answers[qid] = {"type": "noul", "noul": pm}
            elif qid == "about_woman":
                answers[qid] = {"type": "noul", "noul": pw}
        return {"model": "mock", "answers": answers}


class GenderClassifier:
    """Background thread me model load; tab tak status 'loading'."""

    def __init__(self) -> None:
        self.status = "loading"  # loading | ready | error
        self.device = None
        self.error = None
        self.engine = "laya+heuristic"
        self._agent = None
        self._lock = threading.Lock()
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            if MOCK:
                self._agent = _MockAgent()
                self.status, self.device, self.engine = "ready", "mock", "mock"
                return
            import laya

            self._agent = laya.load(MODEL_ID)
            self.status = "ready"
            self.device = "auto"
        except Exception as exc:  # load fail = heuristic-only, saaf label
            self.status = "error"
            self.error = f"{type(exc).__name__}: {exc}"
            self.engine = "heuristic-only"

    def classify(self, text: str) -> dict:
        """Ek text chunk -> {verdict, p_man, p_woman, engine, detail}."""
        text = (text or "").strip()
        hm, hw = heuristic_scores(text)
        lm = lw = None
        choice = None
        if self._agent is not None and len(text) >= 20:
            try:
                with self._lock:  # ek time par ek predict — chhota model hai
                    result = self._agent.predict({"body": text[:6000]}, QUESTIONS)
                ans = result.get("answers", {})
                lm = _noul_prob(ans.get("about_man", {}))
                lw = _noul_prob(ans.get("about_woman", {}))
                cp = _choice_probs(ans.get("about_whom", {}))
                if cp:
                    # choice distribution ko bhi man/woman evidence me mila do
                    cm = float(cp.get("man", 0) or 0) + 0.5 * float(cp.get("both", 0) or 0)
                    cw = float(cp.get("woman", 0) or 0) + 0.5 * float(cp.get("both", 0) or 0)
                    lm = cm if lm is None else 0.5 * lm + 0.5 * cm
                    lw = cw if lw is None else 0.5 * lw + 0.5 * cw
                    choice = ans.get("about_whom", {}).get("choice")
            except Exception as exc:
                self.error = f"predict fail: {type(exc).__name__}: {exc}"

        if lm is None and lw is None:
            p_man, p_woman, engine = hm, hw, ("mock" if MOCK else "heuristic-only")
        else:
            p_man = 0.6 * (lm or 0.0) + 0.4 * hm
            p_woman = 0.6 * (lw or 0.0) + 0.4 * hw
            engine = self.engine

        # Chat declarations sabse pakka signal hain — kisi ne khud
        # "M" / "male hu" bola hai to wahi padho, model ke upar rakho.
        dm, dw = chat_signals(text)
        signal = None
        if dm + dw > 0:
            p_man = 0.65 * (dm / (dm + dw)) + 0.35 * p_man
            p_woman = 0.65 * (dw / (dm + dw)) + 0.35 * p_woman
            signal = ("declared-man" if dm > dw else
                      "declared-woman" if dw > dm else "declared-both")

        verdict = _verdict(p_man, p_woman)
        return {"verdict": verdict, "p_man": round(p_man, 3),
                "p_woman": round(p_woman, 3), "engine": engine,
                "choice": choice, "signal": signal, "chars": len(text)}


def _verdict(p_man: float, p_woman: float) -> str:
    top = max(p_man, p_woman)
    if top < 0.30:
        return "neutral"
    if p_man >= 0.30 and p_woman >= 0.30 and abs(p_man - p_woman) < 0.15:
        return "mixed"
    return "man" if p_man > p_woman else "woman"
