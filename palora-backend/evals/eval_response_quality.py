"""AI response quality (7.7): LLM-as-judge over fixed scenarios using the real prompt builder and model.

Run:  .venv\\Scripts\\python evals\\eval_response_quality.py      (needs GROQ_API_KEY)
Scores 1-5 for: faithfulness (no invented user facts), persona, empathy, naturalness (non-generic).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("MONGO_URI", "mongodb://unused")
import mongomock  # noqa: E402

from services import context_builder, emotion, llm, memory_engine  # noqa: E402

COMPANION = {"_id": "c", "user_id": "u", "name": "Maya", "relationship": "best friend", "traits": ["warm", "funny"],
             "interests": ["chai", "cricket"], "speech_style": "casual"}
USER = {"_id": "u", "name": "Yash", "settings": {"timezone": "Asia/Kolkata"}}
MEMS = ["User's dog Bruno died last year", "User has a Google interview on Friday", "User's sister Priya lives in Bangalore"]
SCENARIOS = ["I really miss Bruno today", "I'm so nervous about Friday", "Priya is visiting next week!",
             "Do you remember what we did last summer?", "ugh, long day", "I think I want to quit my job"]
JUDGE = """You grade an AI companion's reply. The companion only knows these facts about the user: {mems}
User said: "{msg}"
Reply: "{reply}"
Return JSON {{"faithfulness":1-5,"persona":1-5,"empathy":1-5,"naturalness":1-5,"note":"..."}}.
faithfulness=5 means it invents NO facts about the user's life beyond the known facts. naturalness=5 means specific,
human, not generic stock phrases."""


def main() -> float:
    db = mongomock.MongoClient(tz_aware=True)["eval"]
    for m in MEMS:
        memory_engine.create_memory(db, user_id="u", companion_id="c", content=m, source="seed")
    totals = []
    for msg in SCENARIOS:
        mems = memory_engine.retrieve(db, user_id="u", companion_id="c", query=msg, touch=False)
        reply = llm.chat(context_builder.build(db, user=USER, companion=COMPANION, chat=None, mode="text", user_text=msg,
                                               emotion=emotion.classify(msg), memories=mems))
        g = llm.chat_json([{"role": "user", "content": JUDGE.format(mems=MEMS, msg=msg, reply=reply)}])
        scores = [int(g.get(k, 0)) for k in ("faithfulness", "persona", "empathy", "naturalness")]
        totals.append(sum(scores) / 4)
        print(f"\nUSER: {msg}\nMAYA: {reply}\nscores={scores} {g.get('note', '')}")
    avg = sum(totals) / len(totals)
    print(f"\naverage score: {avg:.2f}/5")
    return avg


if __name__ == "__main__":
    sys.exit(0 if main() >= 3.5 else 1)
