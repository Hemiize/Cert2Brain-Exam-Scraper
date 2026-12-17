"""Offline tests for the cert2brain_downloader fixes (no live site, no browser).
Usage: python test_fixes.py <path to cert2brain_downloader.py> <out dir>
"""
import importlib.util
import io
import json
import sys
import types
from pathlib import Path

script, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
out_dir.mkdir(parents=True, exist_ok=True)

# --- stub playwright (not installed in the test venv) ----------------------
pw = types.ModuleType("playwright")
api = types.ModuleType("playwright.sync_api")
api.sync_playwright = lambda: None
class _PWTimeout(Exception):
    pass
api.TimeoutError = _PWTimeout
sys.modules["playwright"] = pw
sys.modules["playwright.sync_api"] = api

spec = importlib.util.spec_from_file_location("c2b", script)
c2b = importlib.util.module_from_spec(spec)
_stdout = sys.stdout
sys.stdout = io.StringIO()          # swallow chcp noise during import
spec.loader.exec_module(c2b)
sys.stdout = _stdout
c2b.time.sleep = lambda *_: None

results = []
def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))

print("Python", sys.version.split()[0])

# 1) password input ignores special-key prefixes ----------------------------
import msvcrt
keys = iter(["a", "b", "\xe0", "K", "c", "\x00", "S", "\x08", "d", "\r"])
msvcrt.getwch = lambda: next(keys)
sys.stdout = io.StringIO()
pw_val = c2b._getpass_masked("")
sys.stdout = _stdout
check("password: arrow/F/Del keys don't add characters", pw_val == "abd", repr(pw_val))

# 2) question counts -------------------------------------------------------
html = """<table>
<tr><td>x</td><td><a href="Exam.aspx?Exam=AZ-104">AZ-104</a></td><td>y</td><td>508</td></tr>
<tr><td>x</td><td><a href="Exam.aspx?Exam=SY0-701&amp;l=en">SY0-701</a></td><td>y</td><td>1.024</td></tr>
<tr><td>x</td><td><a href="Exam.aspx?Exam=220-1101">220</a></td><td>y</td><td>412</td></tr>
<tr><td>x</td><td><a href="Exam.aspx?Exam=SAA-C03">SAA</a></td><td>y</td><td>1,300</td></tr>
<tr><td>x</td><td><a href="Exam.aspx?Exam=CISSP">CISSP</a></td><td>y</td><td>777</td></tr>
<tr><td>x</td><td><a href="Exam.aspx?Exam=AZ-1040">AZ-1040</a></td><td>y</td><td>99</td></tr>
</table>"""
class _Resp:
    ok = True
    def text(self): return html
class _Req:
    def get(self, url, timeout=0): return _Resp()
class _Ctx:
    request = _Req()
class _P:
    context = _Ctx()
counts = c2b.fetch_product_question_counts(_P())
check("products: codes of all shapes parsed",
      counts == {"AZ-104": 508, "SY0-701": 1024, "220-1101": 412,
                 "SAA-C03": 1300, "CISSP": 777, "AZ-1040": 99}, str(counts))
for name, want in [("SY0-701 CompTIA Security+", 1024), ("220-1101 A+ Core 1", 412),
                   ("SAA-C03 AWS Solutions Architect", 1300), ("CISSP (ISC)2", 777),
                   ("AZ-104 Microsoft Azure Administrator", 508),
                   ("AZ-1040 Something", 99), ("Unknown exam", 0)]:
    got = c2b.lookup_question_count(name, counts)
    check(f"count lookup: {name!r} -> {want}", got == want, str(got))

# 3) correct answers by position, explanation kept apart --------------------
class _El:
    def __init__(self, t): self.t = t
    def text_content(self): return self.t
class _Loc:
    def __init__(self, els): self.els = els
    def count(self): return len(self.els)
    def text_content(self): return self.els[0].t
    def all(self): return self.els
    @property
    def first(self): return self
class _CorrectPage:
    def __init__(self, green, css):
        self.green, self.css = green, css
    def evaluate(self, js, *a): return self.green
    def locator(self, sel):
        if sel == "#lblOutput":
            return _Loc([_El("Wrong. The answer is No because Azure Policy cannot ...")])
        if sel == ".correct":
            return _Loc([_El(t) for t in self.css])
        return _Loc([])
answers = ["Yes", "No", "Yes, but only with a license", "Azure Policy"]
idx, expl = c2b.scrape_correct(_CorrectPage([0, 2, 9], []), answers)
check("correct: colour strategy returns positions, drops out-of-range", idx == [0, 2], str(idx))
check("correct: explanation returned separately", expl.startswith("Wrong."), expl)
idx, _ = c2b.scrape_correct(_CorrectPage([], ["Yes"]), answers)
check("correct: CSS fallback is exact ('Yes' does not mark 'Yes, but ...')", idx == [0], str(idx))
idx, _ = c2b.scrape_correct(_CorrectPage([], []), answers)
check("correct: explanation text never marks answers", idx == [], str(idx))

# 4) rcbo_select: '-' placeholder is not 'already selected'; result verified
class _Input:
    def __init__(self, page): self.page = page
    def input_value(self, timeout=0): return self.page.value
class _ComboPage:
    def __init__(self, value, select_works):
        self.value, self.select_works, self.calls = value, select_works, 0
    def locator(self, sel): return _Input(self)
    def wait_for_function(self, *a, **k): pass
    def wait_for_load_state(self, *a, **k): pass
    def evaluate(self, js, arg=None):
        self.calls += 1
        if isinstance(arg, dict) and self.select_works:
            self.value = arg["txt"]
        return arg["txt"] if isinstance(arg, dict) else None
sys.stdout = io.StringIO()
p1 = _ComboPage("-", select_works=False)
r1 = c2b.rcbo_select(p1, "combo", "AZ-104 Microsoft Azure Administrator")
p2 = _ComboPage("-", select_works=True)
r2 = c2b.rcbo_select(p2, "combo", "AZ-104 Microsoft Azure Administrator")
p3 = _ComboPage("AZ-104 Microsoft Azure Administrator", select_works=False)
r3 = c2b.rcbo_select(p3, "combo", "AZ-104 Microsoft Azure Administrator")
sys.stdout = _stdout
check("combo: '-' placeholder no longer counts as selected; failed select -> False",
      r1 is False and p1.calls >= 3, f"r={r1} calls={p1.calls}")
check("combo: working select is confirmed -> True", r2 is True, str(r2))
check("combo: exact current value -> early True", r3 is True, str(r3))

# 5) HTML page -------------------------------------------------------------
from PIL import Image
buf = io.BytesIO()
Image.new("RGB", (300, 150), (200, 30, 30)).save(buf, "PNG")
png = buf.getvalue()
questions = [
    {"num": 1, "question": "Welche Prüfung prüft Größen ≥ 5 → Ω? <script>alert(1)</script>",
     "answers": ["Ja", "Nein", "Ja, aber nur mit Lizenz"], "correct_idx": [0],
     "explanation": "", "image_bytes": png},
    {"num": 2, "question": "Which one?", "answers": ["A1", "B1"],
     "correct_idx": [], "explanation": "Wrong. The answer is B1.", "image_bytes": None},
    {"num": 3, "question": "Pick two", "answers": ["w", "x", "y", "z"],
     "correct_idx": [1, 3], "explanation": "", "image_bytes": None},
]
hp = c2b.build_html(questions, "Prüfung ÄÖÜ ≥ test", out_dir / "unicode.html", "Anbieter")
page = hp.read_text(encoding="utf-8")
check("html: Unicode kept as is", all(s in page for s in ["Prüfung", "Größen", "≥", "→", "Ω"]))
check("html: question text is escaped (no injected script)",
      "<script>alert(1)</script>" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page)
check("html: correct answers marked, multi-answer card",
      'data-correct="0"' in page and 'data-correct="1,3"' in page and "Choose 2" in page
      and page.count('class="ans is-correct"') == 3)
check("html: exhibit embedded as data URI", "data:image/png;base64," in page)
check("html: no-answer notice + feedback shown",
      "could not be detected" in page and "Wrong. The answer is B1." in page)
check("html: self-contained (no external URLs)",
      not any(x in page for x in ['src="http', "href=\"http", "@import", "url(http"]))

# 6) JSON export ------------------------------------------------------------
jp = c2b.build_json(questions, "Prüfung ≥", out_dir / "exam.json", "Anbieter", partial=True)
raw = jp.read_text(encoding="utf-8")
doc = json.loads(raw)
q1, q2 = doc["questions"][:2]
check("json: top-level fields",
      doc["exam"] == "Prüfung ≥" and doc["provider"] == "Anbieter" and doc["partial"] is True
      and doc["total_questions"] == 3 and doc["questions_with_answer"] == 2, str(doc)[:200])
check("json: answers with letters and correct flags",
      [a["letter"] for a in q1["answers"]] == ["A", "B", "C"]
      and [a["correct"] for a in q1["answers"]] == [True, False, False]
      and q1["correct"] == ["A"], str(q1["answers"]))
check("json: image embedded as base64 PNG",
      q1["image"]["mime_type"] == "image/png"
      and __import__("base64").b64decode(q1["image"]["base64"]) == png)
check("json: no image -> null, explanation kept",
      q2["image"] is None and q2["explanation"] == "Wrong. The answer is B1." and q2["correct"] == [])
check("json: written as real UTF-8, not \\u escapes", "Prüfung ≥" in raw)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
