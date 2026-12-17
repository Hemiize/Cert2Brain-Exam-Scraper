"""Tests for the logo fix + writes cleaned copies of an existing JSON export.
Usage: python test_images.py <script> <exported json> <out dir for js snippet>
"""
import base64, importlib.util, io, json, sys, types
from pathlib import Path

api = types.ModuleType("playwright.sync_api")
api.sync_playwright = lambda: None
api.TimeoutError = type("T", (Exception,), {})
sys.modules["playwright"] = types.ModuleType("playwright")
sys.modules["playwright.sync_api"] = api
spec = importlib.util.spec_from_file_location("c2b", Path(sys.argv[1]))
c2b = importlib.util.module_from_spec(spec)
_o = sys.stdout; sys.stdout = io.StringIO(); spec.loader.exec_module(c2b); sys.stdout = _o

ok = []
def check(name, cond, detail=""):
    ok.append(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"))

export = Path(sys.argv[2])
doc = json.loads(export.read_text(encoding="utf-8"))
LOGO = base64.b64decode(doc["questions"][0]["image"]["base64"])
REAL = base64.b64decode(doc["questions"][1]["image"]["base64"])
BASE = "https://www.cert2brain.com/"

# --- fake exam page -----------------------------------------------------------
class Resp:
    def __init__(self, b): self.ok, self.b = b is not None, b
    def body(self): return self.b
class Req:
    def __init__(self, files): self.files = files
    def get(self, url, timeout=0): return Resp(self.files.get(url))
class Ctx:
    def __init__(self, files): self.request = Req(files)
class Img:
    def __init__(self, src): self.src = src
    def get_attribute(self, name): return self.src
class Loc:
    def __init__(self, items): self.items = items
    def count(self): return len(self.items)
    def all(self): return self.items
    def text_content(self): return "Question text long enough"
class Page:
    """td img = logo (relative src); optional real image found only by the JS scan."""
    def __init__(self, real_src=None):
        self.url = BASE + "Server/Exam.aspx"
        files = {BASE + "images/c2b_header.png": LOGO}
        self.scan = [BASE + "images/c2b_header.png"]
        if real_src:
            files[BASE + real_src] = REAL
            self.scan.append(BASE + real_src)
        self.context = Ctx(files)
        self.js = []
    def locator(self, sel):
        if sel == "#lblFrage":
            return Loc([object()])
        if sel == "td img":
            return Loc([Img("../images/c2b_header.png")])
        return Loc([])
    def evaluate(self, js, arg=None):
        self.js.append(js)
        if "document.images" in js:            # collect_site_images
            return [BASE + "images/c2b_header.png"]
        skip = arg or []
        cands = [s for s in self.scan if s not in skip]
        return cands[-1] if cands else None    # "largest" = last candidate

class CountingReq(Req):
    def __init__(self, files): super().__init__(files); self.calls = 0
    def get(self, url, timeout=0): self.calls += 1; return super().get(url, timeout)
class FPage:
    def __init__(self):
        self.url = BASE + "Server/Exam.aspx"
        self.context = Ctx({BASE + "images/c2b_header.png": LOGO, BASE + "ExamImages/q2.png": REAL})
        self.context.request = CountingReq(self.context.request.files)
site = {"urls": {BASE + "images/c2b_header.png"}, "hashes": {c2b._img_hash(LOGO)}}
fp = FPage()
check("no site info: first candidate (logo) taken",
      c2b.fetch_question_image(fp, ["../images/c2b_header.png"]) == LOGO)
check("logo skipped by hash even under another URL",
      c2b.fetch_question_image(FPage(), ["/other/logo-copy.png", "../images/c2b_header.png"], site) is None)
fp = FPage(); cache = {}
got1 = c2b.fetch_question_image(fp, ["../ExamImages/q2.png"], site, cache)
got2 = c2b.fetch_question_image(fp, ["../ExamImages/q2.png"], site, cache)
check("real exhibit returned; second question reuses the cached download",
      got1 == REAL and got2 == REAL and fp.context.request.calls == 1, str(fp.context.request.calls))
check("progress parser: 'of', 'von', '/'",
      c2b.parse_progress("12 of 141") == (12, 141) and c2b.parse_progress("Frage 3 von 9") == (3, 9)
      and c2b.parse_progress("7/20") == (7, 20) and c2b.parse_progress("") is None)

# --- repeated-image filter on the real AB-620 export ----------------------
def to_questions(d):
    qs = []
    for q in d["questions"]:
        qs.append({
            "num": q["number"], "question": q["question"],
            "answers": [a["text"] for a in q["answers"]],
            "correct_idx": [i for i, a in enumerate(q["answers"]) if a["correct"]],
            "explanation": q.get("explanation", ""),
            "image_bytes": base64.b64decode(q["image"]["base64"]) if q.get("image") else None,
        })
    return qs

qs = to_questions(doc)
dropped = c2b.drop_repeated_images(qs)
left = [q for q in qs if q["image_bytes"]]
check("AB-620: logo removed from 79 questions", dropped == 79, str(dropped))
check("AB-620: 62 real images kept, none of them the logo",
      len(left) == 62 and all(q["image_bytes"] != LOGO for q in left), str(len(left)))

small = [{"image_bytes": REAL}, {"image_bytes": REAL}, {"image_bytes": None}] + \
        [{"image_bytes": None} for _ in range(20)]
check("shared exhibit in 2 of 23 questions is kept", c2b.drop_repeated_images(small) == 0)

# --- cleaned copies of the export ---------------------------------------
stem = export.with_suffix("")
fixed = Path(str(stem) + "_fixed")
c2b.build_json(qs, doc["exam"], fixed.with_suffix(".json"), doc["provider"], partial=doc["partial"])
again = json.loads(fixed.with_suffix(".json").read_text(encoding="utf-8"))
check("cleaned JSON: 141 questions, 62 images, answers unchanged",
      again["total_questions"] == 141
      and sum(1 for q in again["questions"] if q["image"]) == 62
      and [q["correct"] for q in again["questions"]] == [q["correct"] for q in doc["questions"]])
print("wrote", fixed.with_suffix(".json").name)
print(f"\n{sum(ok)}/{len(ok)} passed")
