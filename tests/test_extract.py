import base64, json, re, sys
from pathlib import Path

S = Path(sys.argv[1]); export = Path(sys.argv[2])
ns = {"re": re, "sys": sys, "Path": Path}
exec((S / "interactive_py.py").read_text(encoding="utf-8"), ns)

doc = json.loads(export.read_text(encoding="utf-8"))
qs = []
for q in doc["questions"]:
    qs.append({"num": q["number"], "answers": [a["text"] for a in q["answers"]],
               "correct_idx": [i for i, a in enumerate(q["answers"]) if a["correct"]],
               "image_bytes": base64.b64decode(q["image"]["base64"]) if q["image"] else None})

match = {q["num"]: ns["parse_matching"](q) for q in qs}
m_ok = [n for n, v in match.items() if v]
print(f"matching parsed: {len(m_ok)}")
print("  with image but not matching / ordering:",
      [q["num"] for q in qs if q["image_bytes"] and not match[q["num"]] and not ns["_sequence"](q["answers"][0])])
for n in (2, 6, 85, 103):
    v = match[n]
    print(f"\nQ{n}:", json.dumps(v, ensure_ascii=False, indent=1)[:900] if v else None)

done = ns["add_exhibit_steps"](qs)
orders = {q["num"]: ns["parse_ordering"](q) for q in qs if ns["_sequence"](q["answers"][0])}
print(f"\nordering questions: {len(orders)}, steps read: {done}, usable: {sum(1 for v in orders.values() if v)}")
for n, v in orders.items():
    if not v:
        print(f"  Q{n}: FAILED"); continue
    print(f"  Q{n} [{v['title']}] answer={v['answer']}")
    for i, s in enumerate(v["steps"], 1):
        print(f"     {i}. {s}")
