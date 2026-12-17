"""Per-slot majority vote in combination (matching) questions: baseline,
whole-answer accuracy, split by exam family. Usage: python majority.py <library>"""
import collections, json, random, sys
from pathlib import Path

random.seed(3)
res = collections.defaultdict(lambda: {"slots": 0, "fav_ok": 0, "base": 0.0, "q": 0, "q_ok": 0.0, "q_chance": 0.0})
for f in sorted(Path(sys.argv[1]).rglob("*.json")):
    if f.name.endswith(".rules.json"):
        continue
    d = json.loads(f.read_text(encoding="utf-8"))
    fam = d["exam"].split("-")[0]
    for q in d["questions"]:
        texts = [a["text"] for a in q["answers"]]
        cor = [i for i, a in enumerate(q["answers"]) if a["correct"]]
        if len(cor) != 1 or len(texts) < 3 or not all("\n" in t and ":" in t for t in texts):
            continue
        opts = [[l.strip().rstrip(".").lower() for l in t.split("\n") if l.strip()] for t in texts]
        if len({len(o) for o in opts}) != 1:
            continue
        k, slots = len(opts), len(opts[0])
        r = res[fam]; r2 = res["all"]
        fav = []
        for li in range(slots):
            cnt = collections.Counter(o[li] for o in opts)
            right = opts[cor[0]][li]
            for rr in (r, r2):
                rr["base"] += cnt[right] / k           # chance a random option has the right value here
                rr["slots"] += 1
            top = cnt.most_common(1)[0][1]
            favs = [v for v, c in cnt.items() if c == top]
            fav.append(favs)
            ok = right in favs and 1 / len(favs)
            for rr in (r, r2):
                rr["fav_ok"] += ok
        # whole answer: option agreeing with the most slot favourites
        score = [sum(1 / len(fav[li]) for li in range(slots) if opts[i][li] in fav[li]) for i in range(k)]
        best = max(score); top = [i for i, s in enumerate(score) if abs(s - best) < 1e-9]
        for rr in (r, r2):
            rr["q"] += 1; rr["q_chance"] += 1 / k
            rr["q_ok"] += (cor[0] in top) / len(top)

for fam in ("all", "AB", "AI", "AZ"):
    r = res[fam]
    if not r["q"]:
        continue
    print(f"{fam:<4} {r['q']:>4} questions, {r['slots']:>4} slots | slot: favourite right {r['fav_ok'] / r['slots']:.0%}"
          f" vs random option {r['base'] / r['slots']:.0%} | whole answer by majority: {r['q_ok'] / r['q']:.0%}"
          f" vs chance {r['q_chance'] / r['q']:.0%}")
