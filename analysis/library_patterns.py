"""Cross-exam pattern mining over the c2b-library JSON exports.
Usage: python library_patterns.py <library dir> <out.json>"""
import collections, json, math, random, re, sys
from pathlib import Path

lib = Path(sys.argv[1])
exams = []
for f in sorted(lib.rglob("*.json")):
    if f.name.endswith(".rules.json"):
        continue
    d = json.loads(f.read_text(encoding="utf-8"))
    exams.append(d)

STOP = set("""a an the to of and or in on for with is are be by that this you your must should do what which it as from
at can will need not using use each per all any its their they them into than then there these those has have
had was were been being also only one two more most so if when while such other new same both""".split())


def kind(q):
    texts = [a["text"] for a in q["answers"]]
    if texts and all(t.startswith("Sequence:") for t in texts):
        return "order"
    if sorted(t.strip().lower().rstrip(".") for t in texts) == ["no", "yes"]:
        return "yesno"
    if len(texts) >= 3 and all("\n" in t and ":" in t for t in texts):
        return "match"
    return "multi" if len(q["correct"]) > 1 else "single"


qs = []
for d in exams:
    for q in d["questions"]:
        if not q["correct"]:
            continue
        qs.append({"exam": d["exam"], "num": q["number"], "q": " ".join(q["question"].split()),
                   "ans": [" ".join(a["text"].split()) for a in q["answers"]],
                   "cor": [i for i, a in enumerate(q["answers"]) if a["correct"]], "kind": kind(q)})

out = {"exams": {}, "overall": {}}
print(f"{len(exams)} exams, {len(qs)} questions with a key")
kinds = collections.Counter(q["kind"] for q in qs)
print("question kinds:", dict(kinds))
for d in exams:
    ks = collections.Counter(q["kind"] for q in qs if q["exam"] == d["exam"])
    print(f"  {d['exam']:<8} {sum(ks.values()):>4}  " + "  ".join(f"{k}:{v}" for k, v in sorted(ks.items())))

plain = [q for q in qs if q["kind"] in ("single", "multi")]
single = [q for q in qs if q["kind"] == "single" and len(q["ans"]) >= 3]

# ── 1) letter position ────────────────────────────────────────────────────
print("\n== correct position, single-answer with 4 options ==")
four = [q for q in single if len(q["ans"]) == 4]
pos = collections.Counter(q["cor"][0] for q in four)
n4 = len(four)
chi = sum((pos[i] - n4 / 4) ** 2 / (n4 / 4) for i in range(4))
print(f"  n={n4}: " + "  ".join(f"{'ABCD'[i]} {pos[i]} ({pos[i] / n4:.0%})" for i in range(4)) + f"   chi2={chi:.1f} (5% limit 7.8)")
for d in exams:
    f4 = [q for q in four if q["exam"] == d["exam"]]
    if len(f4) >= 30:
        p = collections.Counter(q["cor"][0] for q in f4)
        print(f"  {d['exam']:<8} n={len(f4):>3}: " + " ".join(f"{'ABCD'[i]}{p[i] / len(f4):.0%}" for i in range(4)))

# ── 2) length cues ────────────────────────────────────────────────────────
print("\n== longest / shortest option (single answer, >=3 options) ==")
def length_stats(lst):
    lo = sh = 0; chance = 0.0
    for q in lst:
        L = [len(a) for a in q["ans"]]; c = q["cor"][0]
        if L[c] == max(L) and L.count(max(L)) == 1: lo += 1
        if L[c] == min(L) and L.count(min(L)) == 1: sh += 1
        chance += 1 / len(L)
    return lo / len(lst), sh / len(lst), chance / len(lst)
lo, sh, ch = length_stats(single)
print(f"  all n={len(single)}: longest correct {lo:.0%}, shortest correct {sh:.0%}, chance {ch:.0%}")
out["overall"]["length"] = {"longest": lo, "shortest": sh, "chance": ch}
for d in exams:
    s = [q for q in single if q["exam"] == d["exam"]]
    if len(s) >= 30:
        lo, sh, ch = length_stats(s)
        print(f"  {d['exam']:<8} n={len(s):>3}: longest {lo:.0%}  shortest {sh:.0%}  chance {ch:.0%}")

# option-level rate helper: observed correct among options with a feature vs expected (1/k per option, k = options)
def option_rate(pred, lst):
    obs = exp = n = 0
    for q in lst:
        k = len(q["ans"]); share = len(q["cor"]) / k
        for i, a in enumerate(q["ans"]):
            if pred(a, q):
                n += 1; exp += share; obs += i in q["cor"]
    return n, obs, exp

print("\n== wording cues inside options (all plain questions) ==")
CUES = {
    "absolute word (always/never/only/all/none/every/cannot)": r"\b(always|never|only|all|none|every|cannot|can't)\b",
    "hedge word (may/might/can/some/typically)": r"\b(may|might|some|typically|usually|can)\b",
    "legacy product name": r"\b(azure active directory|azure ad\b|power virtual agents|cognitive services|luis\b|qna maker|azure sentinel|security center|windows virtual desktop|classic|azure security center|azure ad connect)",
    "'manually' / 'custom script' / 'write code'": r"\b(manually|custom script|write (a )?(custom )?code|powershell script)\b",
    "'built-in' / 'managed' / 'automatic'": r"\b(built-in|managed identit|managed service|automatic|auto-?scale|policy)\b",
    "'disable' / 'delete' / 'remove'": r"\b(disable|delete|remove|turn off)\b",
}
cue_rows = []
for name, rx in CUES.items():
    r = re.compile(rx, re.I)
    n, obs, exp = option_rate(lambda a, q: bool(r.search(a)), plain)
    if n:
        cue_rows.append((name, n, obs, exp))
        print(f"  {name:<58} options {n:>4}  correct {obs:>4} vs expected {exp:6.1f}  -> x{obs / exp:.2f}")
out["overall"]["cues"] = cue_rows

# ── 3) yes/no series ──────────────────────────────────────────────────────
print("\n== Yes/No series ==")
yn = [q for q in qs if q["kind"] == "yesno"]
yes = sum(1 for q in yn if q["ans"][q["cor"][0]].lower().startswith("yes"))
print(f"  {len(yn)} questions: Yes {yes} ({yes / max(1, len(yn)):.0%}), No {len(yn) - yes}")
series = collections.defaultdict(list)
for q in yn:
    stem = re.split(r"\bSolution:", q["q"])[0]
    series[(q["exam"], stem[-300:])].append(q)
yes_per = collections.Counter(sum(1 for q in v if q["ans"][q["cor"][0]].lower().startswith("yes")) for v in series.values() if len(v) >= 2)
print(f"  {sum(1 for v in series.values() if len(v) >= 2)} series with 2+ parts; number of Yes answers per series: {dict(sorted(yes_per.items()))}")
out["overall"]["yesno"] = {"n": len(yn), "yes": yes, "yes_per_series": dict(yes_per)}

# ── 4) answer-term lift with split-half validation ────────────────────────
def grams(text):
    w = [t for t in re.findall(r"[a-z0-9][a-z0-9.+#\-]*", text.lower())]
    out_ = set()
    for n in (1, 2, 3):
        for i in range(len(w) - n + 1):
            g = w[i:i + n]
            if g[0] in STOP or g[-1] in STOP or all(x in STOP for x in g):
                continue
            out_.add(" ".join(g))
    return out_

def lift_table(lst):
    obs = collections.Counter(); exp = collections.Counter(); qn = collections.defaultdict(set)
    for q in lst:
        k = len(q["ans"]); share = len(q["cor"]) / k
        for i, a in enumerate(q["ans"]):
            for g in grams(a):
                exp[g] += share; obs[g] += i in q["cor"]; qn[g].add((q["exam"], q["num"]))
    return obs, exp, qn

random.seed(7)
idx = list(range(len(plain))); random.shuffle(idx)
A = [plain[i] for i in idx[: len(idx) // 2]]; B = [plain[i] for i in idx[len(idx) // 2:]]
oA, eA, qA = lift_table(A); oB, eB, qB = lift_table(B); oAll, eAll, qAll = lift_table(plain)

def stable(min_q=8):
    win, lose = [], []
    for g in eAll:
        if len(qAll[g]) < min_q or eA[g] < 2 or eB[g] < 2:
            continue
        la, lb, l = oA[g] / eA[g], oB[g] / eB[g], oAll[g] / eAll[g]
        if la >= 1.8 and lb >= 1.8:
            win.append((l, g, int(oAll[g]), round(eAll[g], 1), len(qAll[g])))
        if la <= 0.35 and lb <= 0.35:
            lose.append((l, g, int(oAll[g]), round(eAll[g], 1), len(qAll[g])))
    return sorted(win, reverse=True), sorted(lose)

win, lose = stable()
# drop n-grams that are just parts of a stronger longer one with the same questions
def dedupe(rows):
    keep = []
    for r in rows:
        if any(r[1] != k[1] and r[1] in k[1] and r[4] <= k[4] + 1 for k in keep):
            continue
        keep.append(r)
    return keep
win, lose = dedupe(win), dedupe(lose)
print(f"\n== answer terms that win (lift >= 1.8 in BOTH random halves, >= 8 questions): {len(win)} ==")
for l, g, o, e, n in win[:45]:
    print(f"  x{l:4.2f}  {g:<40} correct {o:>3} / expected {e:5.1f}  ({n} questions)")
print(f"\n== answer terms that lose (lift <= 0.35 in both halves): {len(lose)} ==")
for l, g, o, e, n in lose[:45]:
    print(f"  x{l:4.2f}  {g:<40} correct {o:>3} / expected {e:5.1f}  ({n} questions)")
out["overall"]["win"] = win; out["overall"]["lose"] = lose

# ── 5) requirement wording -> winning answer terms ────────────────────────
print("\n== requirement wording in the question -> answer terms that win under it ==")
REQ = {
    "least administrative effort": r"(least|minimi[sz]e|minimum)\s+(the\s+)?(administrative|management|admin)\s+(effort|overhead)",
    "minimize cost": r"(minimi[sz]e|lowest|least|reduce)\s+(the\s+)?(costs?|spend)|cost[- ]effective",
    "most secure / least privilege": r"least[- ]privilege|most secure|principle of least",
    "least development effort": r"(least|minimi[sz]e|minimum)\s+(the\s+)?(development|coding|code)\s+(effort)?",
    "high availability / resiliency": r"high(ly)? availab|resilien|zone[- ]redundan|disaster recovery|failover",
    "real-time / latency": r"real[- ]time|low latency|near real[- ]time",
}
req_out = {}
for name, rx in REQ.items():
    r = re.compile(rx, re.I)
    sub = [q for q in plain if r.search(q["q"])]
    if len(sub) < 10:
        print(f"  {name}: {len(sub)} questions (too few)"); continue
    o, e, qn = lift_table(sub)
    rows = sorted(((o[g] / e[g], g, int(o[g]), len(qn[g])) for g in e if len(qn[g]) >= 4 and o[g] / e[g] >= 1.8), reverse=True)
    rows = dedupe([(l, g, c, 0, n) for l, g, c, n in rows])[:8]
    req_out[name] = {"n": len(sub), "top": rows}
    print(f"  {name} ({len(sub)} questions): " + "; ".join(f"{g} x{l:.1f} ({c}/{n}q)" for l, g, c, _, n in rows))
out["overall"]["req"] = req_out

# ── 6) repeats within and across exams ────────────────────────────────────
print("\n== repeated questions ==")
def toks(s): return set(re.findall(r"[a-z0-9]{3,}", s.lower()))
sig = [(q, toks(q["q"])) for q in qs if q["kind"] != "yesno"]
by_exam = collections.defaultdict(list)
for q, t in sig: by_exam[q["exam"]].append((q, t))
within = {}
for ex, lst in by_exam.items():
    dup = 0; seen = []
    for q, t in lst:
        if any(len(t & s) / max(1, len(t | s)) >= 0.9 for s in seen): dup += 1
        seen.append(t)
    within[ex] = (dup, len(lst))
print("  near-identical stems inside an exam: " + ", ".join(f"{e} {d}/{n}" for e, (d, n) in within.items()))
cross = collections.Counter(); examples = {}
names = list(by_exam)
for i, a in enumerate(names):
    for b in names[i + 1:]:
        cnt = 0
        for qa, ta in by_exam[a]:
            for qb, tb in by_exam[b]:
                if len(ta) > 8 and len(ta & tb) / len(ta | tb) >= 0.85:
                    cnt += 1; examples.setdefault((a, b), (qa["num"], qb["num"], qa["q"][:110])); break
        if cnt:
            cross[(a, b)] = cnt
print("  shared across exams (stem similarity >= 0.85):")
for (a, b), c in cross.most_common():
    print(f"    {a} ~ {b}: {c} questions   e.g. Q{examples[(a, b)][0]} ~ Q{examples[(a, b)][1]}: {examples[(a, b)][2]}...")
out["overall"]["cross"] = {f"{a}~{b}": c for (a, b), c in cross.items()}

Path(sys.argv[2]).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
