"""ETA helpers, library resume logic and the site build.
Usage: python test_site.py <cert2brain_downloader.py> <AB-620 json> <rules json> <mock json> <workdir>"""
import importlib.util, io, json, re, shutil, sys, time, types
from pathlib import Path

script, ab620, rules, mock, work = map(Path, sys.argv[1:6])
api = types.ModuleType("playwright.sync_api"); api.sync_playwright = None; api.TimeoutError = type("T", (Exception,), {})
sys.modules["playwright"] = types.ModuleType("playwright"); sys.modules["playwright.sync_api"] = api
spec = importlib.util.spec_from_file_location("c2b", script); c2b = importlib.util.module_from_spec(spec)
_o = sys.stdout; sys.stdout = io.StringIO(); spec.loader.exec_module(c2b); sys.stdout = _o

ok = []
def check(name, cond, detail=""):
    ok.append(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"))

# ── ETA ────────────────────────────────────────────────────────────────────
check("fmt_duration", c2b.fmt_duration(95) == "1:35" and c2b.fmt_duration(3725) == "1:02:05" and c2b.fmt_duration(-4) == "0:00")
check("estimate: unknown pace -> None", c2b.estimate_remaining(0, 100, 50) is None and c2b.estimate_remaining(5, 100, 1) is None)
check("estimate: 10 of 100 in 50 s -> 450 s left", abs(c2b.estimate_remaining(10, 100, 50) - 450) < 1e-9)
check("estimate: finished -> 0", c2b.estimate_remaining(100, 100, 50) == 0.0)
buf = io.StringIO(); sys.stdout = buf
c2b._RUN.clear(); c2b._RUN.update(total=1000, done=200, start=time.time() - 600)
c2b.update_status(9, 10, 100, time.time() - 50)
sys.stdout = _o
line = re.sub(r"\x1b\[[0-9;]*m", "", buf.getvalue())
check("status line shows exam ETA and overall ETA",
      "ETA 7:30" in line and "ALL 21%" in line and bool(re.search(r"ALL 21% ETA 37:3[78]", line)), line)
c2b._RUN.clear()

# ── library ────────────────────────────────────────────────────────────────
if work.exists():
    shutil.rmtree(work)
lib = work / "c2b-library"
p1 = c2b.library_path(lib, "Microsoft", "AB-620")
p2 = c2b.library_path(lib, "Mock Provider", "MOCK-101 Mock Exam")
check("library paths are filesystem-safe",
      p1.as_posix().endswith("c2b-library/Microsoft/AB-620.json")
      and p2.as_posix().endswith("c2b-library/Mock_Provider/MOCK-101_Mock_Exam.json"), str(p2))
p1.parent.mkdir(parents=True); p2.parent.mkdir(parents=True)
shutil.copy(ab620, p1); shutil.copy(rules, p1.with_name("AB-620.rules.json"))
doc = json.loads(mock.read_text(encoding="utf-8")); doc["partial"] = True
p2.write_text(json.dumps(doc), encoding="utf-8")
jobs = [("Microsoft", "AB-620"), ("Mock Provider", "MOCK-101 Mock Exam"), ("Microsoft", "AZ-104")]
todo, done = c2b.split_done_jobs(jobs, lib)
check("resume: complete exam skipped, partial + missing redone",
      done == [("Microsoft", "AB-620")] and todo == [("Mock Provider", "MOCK-101 Mock Exam"), ("Microsoft", "AZ-104")], f"{todo} / {done}")
doc["partial"] = False; p2.write_text(json.dumps(doc), encoding="utf-8")

# ── site ───────────────────────────────────────────────────────────────────
site = work / "c2b-site"
sys.stdout = io.StringIO()
idx = c2b.build_site(lib, site)
sys.stdout = _o
page1 = site / "exams" / "Microsoft" / "AB-620.html"
page2 = site / "exams" / "Mock_Provider" / "MOCK-101_Mock_Exam.html"
check("site: index + exam pages + icons + manifest",
      idx.is_file() and page1.is_file() and page2.is_file() and (site / "icon-180.png").is_file()
      and json.loads((site / "manifest.webmanifest").read_text(encoding="utf-8"))["display"] == "standalone")
html = idx.read_text(encoding="utf-8")
data = json.loads(re.search(r'<script type="application/json" id="exams">(.*?)</script>', html, re.S).group(1))
check("site: catalogue data", sorted(d["exam"] for d in data) == ["AB-620", "MOCK-101 Mock Exam"]
      and {d["exam"]: d["href"] for d in data}["AB-620"] == "exams/Microsoft/AB-620.html", str(data)[:300])
p1html = page1.read_text(encoding="utf-8")
check("exam page: back link, site icon, rules", 'href="../../index.html"' in p1html
      and 'href="../../icon-180.png"' in p1html and p1html.count('class="why"') == 131)
m1 = page1.stat().st_mtime
time.sleep(1.1)
sys.stdout = io.StringIO(); c2b.build_site(lib, site); out = sys.stdout.getvalue(); sys.stdout = _o
check("site: unchanged exams are not rebuilt", page1.stat().st_mtime == m1 and "0 page(s) rebuilt" in out, out)
p2.touch()
sys.stdout = io.StringIO(); c2b.build_site(lib, site); out = sys.stdout.getvalue(); sys.stdout = _o
check("site: changed exam is rebuilt", "1 page(s) rebuilt" in out, out)
print(f"\n{sum(ok)}/{len(ok)} passed")
