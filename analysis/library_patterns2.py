"""Consensus heuristic, significance of the length effect, real repeats.
Usage: python library_patterns2.py <library dir>"""
import collections, json, math, re, sys
from pathlib import Path

exams = []
for f in sorted(Path(sys.argv[1]).rglob("*.json")):
    if not f.name.endswith(".rules.json"):
        exams.append(json.loads(f.read_text(encoding="utf-8")))


def binom_tail(k, n, p, upper=True):
    """P(X >= k) (upper) or P(X <= k) for Binomial(n, p)."""
    rng = range(k, n + 1) if upper else range(0, k + 1)
    lp = lambda i: (math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
                    + i * math.log(p) + (n - i) * math.log(1 - p))
    return min(1.0, sum(math.exp(lp(i)) for i in rng))


def kind(q):
    t = [a["text"] for a in q["answers"]]
    if t and all(x.startswith("Sequence:") for x in t): return "order"
    if sorted(x.strip().lower().rstrip(".") for x in t) == ["no", "yes"]: return "yesno"
    if len(t) >= 3 and all("\n" in x and ":" in x for x in t): return "match"
    return "multi" if sum(a["correct"] for a in q["answers"]) > 1 else "single"


rows = []
for d in exams:
    fam = d["exam"].split("-")[0]
    for q in d["questions"]:
        cor = [i for i, a in enumerate(q["answers"]) if a["correct"]]
        if cor:
            rows.append((d["exam"], fam, q, cor, kind(q)))

# ── length effect by exam family, with p-values ──────────────────────────
print("== longest option correct, single answer (>=3 options) ==")
for fam in ("AB", "AI", "AZ"):
    sub = [(q, c) for e, f, q, c, k in rows if f == fam and k == "single" and len(q["answers"]) >= 3]
    if not sub: continue
    hit = exp = 0
    for q, c in sub:
        L = [len(a["text"]) for a in q["answers"]]
        if L[c[0]] == max(L) and L.count(max(L)) == 1: hit += 1
        exp += 1 / len(L)
    p0 = exp / len(sub)
    p = binom_tail(hit, len(sub), p0, upper=hit / len(sub) > p0)
    print(f"  {fam}-exams n={len(sub)}: longest correct {hit} ({hit / len(sub):.0%}) vs chance {p0:.0%}  p={p:.2g}")
    # "if you pick the longest" vs "if you avoid the longest" expected score
for fam in ("AB", "AI", "AZ"):
    sub = [(q, c) for e, f, q, c, k in rows if f == fam and k == "single" and len(q["answers"]) == 4]
    if not sub: continue
    # rank of correct option by length (1 = longest)
    ranks = collections.Counter()
    for q, c in sub:
        L = [len(a["text"]) for a in q["answers"]]
        order = sorted(range(4), key=lambda i: -L[i])
        ranks[order.index(c[0]) + 1] += 1
    print(f"  {fam} 4-option: correct answer's length rank (1=longest): " + "  ".join(f"#{r}: {ranks[r] / len(sub):.0%}" for r in (1, 2, 3, 4)))

# ── consensus heuristic ───────────────────────────────────────────────────
def pairs_of(text):
    return [l.strip().rstrip(".").lower() for l in text.split("\n") if l.strip()]

print("\n== consensus: pick the option that shares the most parts with the other options ==")
for kname in ("match", "order", "single"):
    hit = ties = tot = 0; chance = 0.0
    per_fam = collections.defaultdict(lambda: [0, 0, 0.0])
    for e, fam, q, cor, k in rows:
        if k != kname or len(cor) != 1 or len(q["answers"]) < 3: continue
        opts = [a["text"] for a in q["answers"]]
        if k == "match":
            parts = [set(pairs_of(o)) for o in opts]
        elif k == "order":
            parts = [set(f"{i}:{x}" for i, x in enumerate(re.findall(r"\d+", o))) for o in opts]   # position:step
        else:
            parts = [set(re.findall(r"[a-z0-9]{3,}", o.lower())) for o in opts]
        score = [sum(len(parts[i] & parts[j]) for j in range(len(opts)) if j != i) for i in range(len(opts))]
        best = max(score)
        top = [i for i, s in enumerate(score) if s == best]
        tot += 1; chance += 1 / len(opts)
        f = per_fam[fam]; f[1] += 1; f[2] += 1 / len(opts)
        if len(top) == 1:
            if top[0] == cor[0]: hit += 1; f[0] += 1
        else:
            ties += 1
            if cor[0] in top: hit += 1 / len(top); f[0] += 1 / len(top)
    if tot:
        p = binom_tail(int(hit), tot, chance / tot)
        print(f"  {kname:<6} n={tot}: consensus option correct {hit:.0f} ({hit / tot:.0%}) vs chance {chance / tot:.0%}"
              f"  (ties {ties})  p={p:.2g}")
        for fam, (h, n, c) in sorted(per_fam.items()):
            print(f"          {fam}: {h / n:.0%} of {n} vs chance {c / n:.0%}")

# ── match questions: is the correct solution for a requirement the most frequent one across options? ──
print("\n== match questions, per requirement: does the most common choice across the options win? ==")
hit = tot = 0
for e, fam, q, cor, k in rows:
    if k != "match" or len(cor) != 1: continue
    opts = [pairs_of(a["text"]) for a in q["answers"]]
    if len({len(o) for o in opts}) != 1: continue
    for li in range(len(opts[0])):
        cnt = collections.Counter(o[li] for o in opts)
        best, n = cnt.most_common(1)[0]
        if list(cnt.values()).count(n) > 1: continue          # no clear favourite
        tot += 1; hit += best == opts[cor[0]][li]
print(f"  {tot} requirement slots with a clear favourite: favourite correct {hit} ({hit / max(1, tot):.0%})")

# ── real repeats: stem + answer set ──────────────────────────────────────
print("\n== real repeats (question text AND answers >= 85% alike) ==")
def toks(s): return set(re.findall(r"[a-z0-9]{3,}", s.lower()))
sig = collections.defaultdict(list)
for e, fam, q, cor, k in rows:
    t = toks(q["question"] + " " + " ".join(a["text"] for a in q["answers"]))
    sig[e].append((q["number"], t, [a["text"] for a in q["answers"]], cor))
within = {}
for e, lst in sig.items():
    groups = []
    for num, t, ans, cor in lst:
        for g in groups:
            if len(t & g[0][1]) / max(1, len(t | g[0][1])) >= 0.85:
                g.append((num, t, ans, cor)); break
        else:
            groups.append([(num, t, ans, cor)])
    dup_q = sum(len(g) - 1 for g in groups if len(g) > 1)
    # same question, different key?
    conflict = 0
    for g in groups:
        if len(g) > 1:
            keys = {tuple(sorted(" ".join(g2[2][i].split()).lower() for i in g2[3])) for g2 in g}
            if len(keys) > 1: conflict += 1
    within[e] = (dup_q, len(lst), sum(1 for g in groups if len(g) > 1), conflict)
for e, (d, n, gcount, conf) in within.items():
    print(f"  {e:<8} {d:>3} of {n} are repeats ({d / n:.0%}) in {gcount} groups; {conf} group(s) with a different key")
names = list(sig)
print("  across exams:")
for i, a in enumerate(names):
    for b in names[i + 1:]:
        c = sum(1 for _, ta, _, _ in sig[a] if any(len(ta & tb) / max(1, len(ta | tb)) >= 0.85 for _, tb, _, _ in sig[b]))
        if c: print(f"    {a} ~ {b}: {c}")
