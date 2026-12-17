"""Emotion understanding.

Two layers:
1. `classify()` – instant local TF-IDF + Logistic Regression classifier (trained on
   the 6-class emotion dataset). Used before every reply, so the companion can
   react to the user's emotional state with zero added latency.
2. The post-turn LLM extraction (services/extraction.py) refines the label with a
   richer emotion set, an intensity and a cause, and overwrites the log entry.
"""
import logging
import re
import threading
import warnings
from pathlib import Path

import joblib

log = logging.getLogger("palora.emotion")

ML_DIR = Path(__file__).resolve().parent.parent / "ml"

# Label ids used by datasets/text.csv
CLASS_LABELS = {0: "sadness", 1: "joy", 2: "love", 3: "anger", 4: "fear", 5: "surprise"}

# Richer set the LLM may return; every label has a valence in [-1, 1].
VALENCE = {
    "joy": 0.8, "excitement": 0.85, "love": 0.75, "gratitude": 0.7, "pride": 0.7,
    "hope": 0.5, "relief": 0.5, "calm": 0.35, "surprise": 0.2, "neutral": 0.0,
    "confusion": -0.2, "nostalgia": -0.1, "boredom": -0.25, "tiredness": -0.3,
    "stress": -0.55, "anxiety": -0.6, "fear": -0.65, "frustration": -0.55,
    "loneliness": -0.65, "sadness": -0.7, "anger": -0.7, "guilt": -0.6,
    "grief": -0.85, "shame": -0.6,
}
EMOTIONS = sorted(VALENCE)

_MIN_CONFIDENCE = 0.65

# Clear emotional cues the 6-class dataset model handles poorly (it has no anxiety/loneliness/grief classes).
_LEXICON = [
    ("grief", r"\b(passed away|funeral|grieving|grief|lost my (mom|dad|mother|father|wife|husband|son|daughter|brother|sister|friend))\b"),
    ("anxiety", r"\b(nervous|anxious|anxiety|worried|worrying|panic(king)?|stressed out|overthinking|dread(ing)?)\b"),
    ("loneliness", r"\b(lonely|alone|no one to talk|nobody (cares|understands)|isolated)\b"),
    ("sadness", r"\b(i (really |so |still )?miss|missing (him|her|them|you|my)|miss (him|her|them|you)|heartbroken|depressed|crying|cried|so sad)\b"),
    ("stress", r"\b(overwhelmed|burn(ed|t) out|exhausted|too much work|deadline)\b"),
    ("excitement", r"\b(can'?t wait|so excited|thrilled|pumped)\b"),
    ("gratitude", r"\b(thank you so much|grateful|thankful)\b"),
]

_model = None
_vectorizer = None
_lock = threading.Lock()


def _load():
    global _model, _vectorizer
    if _model is None:
        with _lock:
            if _model is None:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    _vectorizer = joblib.load(ML_DIR / "vectorizer.pkl")
                    _model = joblib.load(ML_DIR / "emotion_model.pkl")
                log.info("Emotion classifier loaded")
    return _model, _vectorizer


def normalise_label(label: str | None) -> str:
    label = (label or "").strip().lower()
    return label if label in VALENCE else "neutral"


def classify(text: str) -> dict:
    """Return {"label", "confidence", "valence", "intensity", "source"}."""
    text = (text or "").strip()
    neutral = {"label": "neutral", "confidence": 1.0, "valence": 0.0, "intensity": 0.0, "source": "classifier"}
    if len(text.split()) < 3:
        return neutral
    for label, pattern in _LEXICON:
        if re.search(pattern, text.lower()):
            return {"label": label, "confidence": 0.9, "valence": VALENCE[label], "intensity": 0.7, "source": "lexicon"}
    try:
        model, vec = _load()
        probs = model.predict_proba(vec.transform([text.lower()]))[0]
    except Exception as e:  # model files missing/corrupt: never break a conversation
        log.error("Emotion classifier failed: %s", e)
        return neutral
    best = int(probs.argmax())
    conf = float(probs[best])
    if conf < _MIN_CONFIDENCE:
        return {**neutral, "confidence": conf}
    label = CLASS_LABELS.get(int(model.classes_[best]), "neutral")
    return {
        "label": label,
        "confidence": round(conf, 3),
        "valence": VALENCE[label],
        "intensity": round(min(1.0, conf), 3),
        "source": "classifier",
    }


# How the companion should respond to each emotional state.
GUIDANCE = {
    "sadness": "They seem down. Slow down, be gentle and present. Acknowledge the feeling before anything else; don't rush to fix it or force positivity.",
    "grief": "They're grieving. Be soft and patient, let them lead, share a warm memory only if it fits. No silver linings.",
    "loneliness": "They feel lonely. Be warm and engaged, show you genuinely enjoy talking with them, and stay with the conversation.",
    "anxiety": "They're anxious. Be calm and steady, keep sentences simple, validate the worry, and if it helps, gently ground them in what's in their control.",
    "fear": "They're scared. Be reassuring and steady; take their fear seriously.",
    "stress": "They're stressed. Be supportive and practical; offer to help them think it through rather than piling on.",
    "anger": "They're angry. Stay calm, don't argue or lecture, validate what's frustrating, and let them vent.",
    "frustration": "They're frustrated. Acknowledge it plainly, be on their side, keep it light only if they invite it.",
    "guilt": "They feel guilty. Be kind and non-judgmental; help them be fair to themselves.",
    "shame": "They feel ashamed. Be accepting and kind; never pile on.",
    "joy": "They're happy. Match their energy, celebrate with them, ask about the good stuff.",
    "excitement": "They're excited. Be enthusiastic with them and curious about the details.",
    "love": "They're feeling affectionate. Be warm and openly affectionate back, in a way that fits your relationship.",
    "gratitude": "They're grateful. Receive it warmly and sincerely.",
    "pride": "They're proud of something. Celebrate it specifically.",
    "hope": "They're hopeful. Encourage it genuinely.",
    "relief": "They're relieved. Share the relief with them.",
    "surprise": "They're surprised. React naturally and be curious.",
    "nostalgia": "They're nostalgic. Reminisce with them using shared memories if you have them.",
    "tiredness": "They're tired. Keep it short, cozy and low-effort for them.",
    "boredom": "They're bored. Be playful and bring some energy or an interesting idea.",
    "confusion": "They're confused. Be clear and patient.",
    "calm": "They're calm. Keep a relaxed, easy tone.",
    "neutral": "",
}
