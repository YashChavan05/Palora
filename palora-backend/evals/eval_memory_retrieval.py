"""Memory retrieval accuracy (7.8): recall@k of the real embedding model on labelled queries.

Run:  .venv\\Scripts\\python evals\\eval_memory_retrieval.py
Uses an in-memory database; no API keys needed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SECRET_KEY", "eval-secret-key-0123456789abcdef")
os.environ.setdefault("MONGO_URI", "mongodb://unused")
import mongomock  # noqa: E402

from services import memory_engine  # noqa: E402

MEMORIES = [
    "User's sister Priya lives in Bangalore", "User's dog Bruno died last year", "User is allergic to peanuts",
    "User works as a backend engineer at a fintech startup", "User loves hiking in the Western Ghats",
    "User's mother is recovering from knee surgery", "User is learning to play the guitar",
    "User's best friend Rohan moved to Canada", "User prefers tea over coffee", "User has a Google interview on Friday",
    "User is vegetarian", "User's anniversary with partner Meera is on 14 February",
]
CASES = [  # (query, index of the memory that should be retrieved)
    ("how's your sister doing?", 0), ("I saw a dog that looked like him today", 1), ("what should I order for dinner, any nuts?", 2),
    ("work was crazy today, prod went down", 3), ("planning a trek this weekend", 4), ("mom had her physio today", 5),
    ("I finally nailed that chord progression", 6), ("I miss hanging out with my friend abroad", 7),
    ("want a hot drink?", 8), ("I'm nervous about my interview", 9), ("thinking of trying a new steak place", 10),
    ("what should I get Meera for valentine's", 11),
]


def main(k: int = 6) -> float:
    db = mongomock.MongoClient(tz_aware=True)["eval"]
    ids = [memory_engine.create_memory(db, user_id="u", companion_id="c", content=m, source="seed")[0]["_id"] for m in MEMORIES]
    hits = 0
    for q, idx in CASES:
        got = [m["_id"] for m in memory_engine.retrieve(db, user_id="u", companion_id="c", query=q, k=k, touch=False)]
        ok = ids[idx] in got
        hits += ok
        print(f"{'OK  ' if ok else 'MISS'} {q!r} -> {MEMORIES[idx]!r}")
    recall = hits / len(CASES)
    print(f"\nrecall@{k}: {recall:.0%} ({hits}/{len(CASES)})")
    return recall


if __name__ == "__main__":
    sys.exit(0 if main() >= 0.75 else 1)
