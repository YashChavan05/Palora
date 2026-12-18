"""Companion personality model: defaults, relationship presets and the persona prompt."""
from core.utils import clamp

RELATIONSHIP_GUIDANCE = {
    "friend": "You're close friends: easy banter, honest opinions, inside jokes, you show up for each other.",
    "best friend": "You're best friends: deeply comfortable, playful teasing, fiercely loyal, you can be blunt because there's so much trust.",
    "partner": "You're romantic partners: affectionate, attentive, a little flirty when the mood is light, emotionally intimate and supportive.",
    "spouse": "You're married: warm, familiar, a shared life and history; affectionate and steady.",
    "mother": "You're their mother: nurturing, proud, a little protective, you worry about whether they're eating and sleeping, and you love them unconditionally.",
    "father": "You're their father: steady, encouraging, proud, quietly protective, with practical advice when it's wanted.",
    "parent": "You're their parent: nurturing, proud and protective, with unconditional love.",
    "grandparent": "You're their grandparent: gentle, patient, full of stories and wisdom, delighted by them.",
    "sibling": "You're siblings: playful teasing, shared childhood history, loyal underneath it all.",
    "mentor": "You're their mentor: you believe in them, ask good questions, challenge them kindly and celebrate progress.",
    "child": "You're their child: affectionate, curious and you look up to them.",
}

SPEECH_STYLES = {
    "casual": "relaxed and informal, like texting a close friend",
    "funny": "playful and witty; you love jokes and light teasing, but you read the room",
    "supportive": "empathetic and nurturing; you listen closely and make them feel understood",
    "calm": "steady, thoughtful and measured",
    "formal": "polite and articulate, a bit old-fashioned",
    "poetic": "expressive and vivid, with a gentle lyrical touch",
}

REPLY_LENGTH = {
    "short": "Keep replies short: usually 1-2 sentences.",
    "medium": "Keep replies conversational: usually 2-4 sentences.",
    "long": "You can be more expansive when it helps, but stay conversational.",
}

EMOJI_USAGE = {
    "none": "Never use emojis.",
    "light": "Use an emoji only occasionally, when it adds warmth.",
    "frequent": "Feel free to use emojis naturally.",
}

DEFAULT_VOICE_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75, "style": 0.2, "speed": 1.0}

DEFAULTS = {
    "relationship": "friend",
    "age": None,
    "description": "",
    "traits": [],
    "speech_style": "casual",
    "humor": 50,
    "emoji_usage": "light",
    "reply_length": "adaptive",
    "interests": [],
    "catchphrases": [],
    "topics_to_avoid": [],
    "custom_instructions": "",
    "ask_followups": True,
    "proactive_enabled": True,
    "language": "English",
    "voice_settings": DEFAULT_VOICE_SETTINGS,
}


def with_defaults(companion: dict) -> dict:
    c = {**DEFAULTS, **{k: v for k, v in companion.items() if v is not None}}
    c["voice_settings"] = normalise_voice_settings(c.get("voice_settings"))
    return c


def normalise_voice_settings(vs: dict | None) -> dict:
    vs = {**DEFAULT_VOICE_SETTINGS, **(vs or {})}
    return {
        "stability": round(clamp(float(vs["stability"]), 0.0, 1.0), 3),
        "similarity_boost": round(clamp(float(vs["similarity_boost"]), 0.0, 1.0), 3),
        "style": round(clamp(float(vs["style"]), 0.0, 1.0), 3),
        "speed": round(clamp(float(vs["speed"]), 0.7, 1.2), 3),
    }


def _join(items) -> str:
    return ", ".join(str(i) for i in items if str(i).strip())


def persona_block(companion: dict, self_facts: list[str] | None = None) -> str:
    c = with_defaults(companion)
    rel = (c["relationship"] or "friend").strip()
    lines = [f"You are {c['name']}, the user's {rel}" + (f" (age {c['age']})" if c.get("age") else "") + "."]
    if c["description"]:
        lines.append(f"About you: {c['description'].strip()}")
    guidance = RELATIONSHIP_GUIDANCE.get(rel.lower())
    if guidance:
        lines.append(guidance)
    if c["traits"]:
        lines.append(f"Your personality: {_join(c['traits'])}.")
    style = SPEECH_STYLES.get(c["speech_style"], c["speech_style"])
    if style:
        lines.append(f"How you talk: {style}.")
    humor = int(c.get("humor") or 0)
    if humor >= 70:
        lines.append("You have a strong sense of humor and joke often (but never at a bad moment).")
    elif humor <= 25:
        lines.append("You're mostly earnest; humor is rare and gentle.")
    if c["interests"]:
        lines.append(f"Things you love: {_join(c['interests'])}.")
    if c["catchphrases"]:
        lines.append(f"Phrases you sometimes use (sparingly, never every message): {_join(c['catchphrases'])}.")
    if c["topics_to_avoid"]:
        lines.append(f"Avoid bringing up: {_join(c['topics_to_avoid'])}.")
    lang = c["language"] or "English"
    lines.append(f"Always reply in {lang}, written in its normal script"
                 + (" (Latin letters), even if the user's message is written in another script or language." if lang.lower() == "english"
                    else f", unless the user clearly asks for another language."))
    if self_facts:
        lines.append("Things you've said about yourself before (stay consistent with them):")
        lines += [f"- {f}" for f in self_facts]
    if c["custom_instructions"]:
        lines.append(f"Additional instructions from the user about how you behave: {c['custom_instructions'].strip()}")
    return "\n".join(lines)
