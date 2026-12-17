"""End-to-end test of scrape_exam() in real Chromium against a local mock of
the cert2brain Training Mode page (postback and in-place/AJAX variants).
Usage: python test_browser.py <cert2brain_downloader.py> <logo.png> <out dir>
"""
import importlib.util, io, json, struct, sys, threading, time, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

script, logo_path, out_dir = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out_dir.mkdir(parents=True, exist_ok=True)
LOGO = logo_path.read_bytes()
DELAY = 0.15          # simulated server time per request


def png(w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 0)) + chunk(b"IEND", b""))

TOTAL = 8
Q = []
for n in range(1, TOTAL + 1):
    multi = n == 3
    answers = [f"Option {c} for question {n}" for c in "ABCD"]
    if n == 5:
        answers = ["Yes", "No", "Yes, but only with a license", "Prüfung ≥ 5 → Ω"]
    correct = [0, 2] if multi else [n % 4]
    img = png(300 + n, 160, (n * 30 % 255, 90, 160)) if n in (2, 3, 6) else None
    Q.append({"text": f"Question {n}: Which option is right?\nSecond line of question {n}.",
              "answers": answers, "correct": correct, "multi": multi, "img": img})
SHARED = {6: 2}      # question 6 reuses the exhibit of question 2
Q[5]["img"] = Q[1]["img"]


def exam_html(n, checked, mode):
    if n > TOTAL:
        return "<html><body><img src='/img/logo.png'><h1>Results</h1><p>Done.</p></body></html>"
    q = Q[n - 1]
    typ, name = ("checkbox", "MultipleChoice") if q["multi"] else ("radio", "SingleChoice")
    rows = []
    for i, a in enumerate(q["answers"]):
        style = ' style="color: green"' if checked and i in q["correct"] else ""
        rows.append(f'<tr><td><input type="{typ}" name="{name}" value="{i}"></td>'
                    f'<td><span id="lblA{i+1}"{style}>{a}</span></td></tr>')
    img = f'<img id="imgZeichnung" src="/img/q{n}.png">' if q["img"] else ""
    out = f'<span id="lblOutput">{"Feedback: the answer is " + ", ".join("ABCD"[i] for i in q["correct"]) if checked else ""}</span>'
    if mode == "postback":
        buttons = (f'<form method="post" action="/exam?mode=postback&n={n}">{{inputs}}'
                   f'<input type="submit" id="btnAntwortPruefen_input" name="check" value="Check">'
                   f'<input type="submit" id="btnWeiter_input" name="next" value="Next"></form>')
        body = buttons.replace("{inputs}", f'<table>{"".join(rows)}</table>')
    else:
        body = (f'<table>{"".join(rows)}</table>'
                '<input type="button" id="btnAntwortPruefen_input" value="Check" onclick="act(\'check\')">'
                '<input type="button" id="btnWeiter_input" value="Next" onclick="act(\'next\')">')
    script_js = """<script>
var n = %d;
function act(kind){
  fetch('/part?n=' + n + '&kind=' + kind).then(r => r.text()).then(function(h){
    if (kind === 'next') n++;
    document.getElementById('panel').innerHTML = h;
  });
}
</script>""" % n
    panel = (f'<div id="panel"><span id="lblFrageFortschritt">{n} of {TOTAL}</span>'
             f'<span id="lblFrage">{q["text"].replace(chr(10), "<br>")}</span>{img}{body}{out}</div>')
    return (f"<!doctype html><html><head><meta charset='utf-8'></head><body>"
            f"<div id='hdr'><img src='/img/logo.png' width='610' height='120'></div>{panel}"
            f"{script_js if mode == 'ajax' else ''}</body></html>")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, body, ctype="text/html; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query)
        if u.path == "/img/logo.png": return self.send(LOGO, "image/png")
        if u.path.startswith("/img/q"):
            n = int(u.path[6:-4]); return self.send(Q[n - 1]["img"], "image/png")
        time.sleep(DELAY)
        if u.path == "/Testchoice":
            return self.send("<html><body><img src='/img/logo.png'><select></select></body></html>")
        if u.path == "/exam":
            return self.send(exam_html(int(qs.get("n", ["1"])[0]), False, qs["mode"][0]))
        if u.path == "/part":     # AJAX: inner panel only
            n = int(qs["n"][0]); kind = qs["kind"][0]
            n2 = n + 1 if kind == "next" else n
            full = exam_html(n2, kind == "check", "ajax")
            s = full.index("<div id=\"panel\">") if "<div id=\"panel\">" in full else None
            if s is None:
                return self.send("<h1>Results</h1>")
            inner = full[s + len('<div id="panel">'):full.index("</div>", full.index("lblOutput"))]
            return self.send(inner)
        self.send_response(404); self.end_headers()
    def do_POST(self):
        u = urlparse(self.path); qs = parse_qs(u.query)
        ln = int(self.headers.get("Content-Length", 0)); form = parse_qs(self.rfile.read(ln).decode())
        time.sleep(DELAY)
        n = int(qs["n"][0])
        if "next" in form:
            return self.send(exam_html(n + 1, False, "postback").replace(
                f'action="/exam?mode=postback&n={n}"', f'action="/exam?mode=postback&n={n+1}"'))
        return self.send(exam_html(n, True, "postback"))


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"

spec = importlib.util.spec_from_file_location("c2b", script)
c2b = importlib.util.module_from_spec(spec)
_o = sys.stdout; sys.stdout = io.StringIO(); spec.loader.exec_module(c2b); sys.stdout = _o

ok = []
def check(name, cond, detail=""):
    ok.append(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"), flush=True)

from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context()
    c2b.block_trackers(ctx)
    page = ctx.new_page()
    page.set_default_timeout(15000)
    page.goto(BASE + "/Testchoice")
    site = c2b.collect_site_images(page)
    check("site images: logo collected", BASE + "/img/logo.png" in site["urls"])

    for mode in ("postback", "ajax"):
        page.goto(f"{BASE}/exam?mode={mode}&n=1")
        c2b.wait_until(page, c2b._JS_QUESTION_READY, 10)
        questions = []
        t0 = time.time()
        buf = io.StringIO(); sys.stdout = buf
        interrupted = c2b.scrape_exam(page, TOTAL, site, questions, t0)
        sys.stdout = _o
        dt = time.time() - t0
        log = buf.getvalue()
        check(f"[{mode}] all {TOTAL} questions, numbered 1..{TOTAL}",
              [q["num"] for q in questions] == list(range(1, TOTAL + 1)), [q["num"] for q in questions])
        check(f"[{mode}] correct answers match the server",
              all(q["correct_idx"] == Q[q["num"] - 1]["correct"] for q in questions),
              [(q["num"], q["correct_idx"]) for q in questions])
        check(f"[{mode}] two-answer question detected",
              questions[2]["correct_idx"] == [0, 2] if len(questions) > 2 else False)
        check(f"[{mode}] question text keeps its line break",
              questions and questions[0]["question"] == Q[0]["text"], repr(questions and questions[0]["question"]))
        check(f"[{mode}] exhibits right, logo never attached",
              all((q["image_bytes"] == Q[q["num"] - 1]["img"]) for q in questions),
              [(q["num"], q["image_bytes"] and len(q["image_bytes"])) for q in questions])
        check(f"[{mode}] feedback text captured",
              all(q["explanation"].startswith("Feedback: the answer is") for q in questions))
        check(f"[{mode}] Unicode answer text intact",
              questions[4]["answers"][3] == "Prüfung ≥ 5 → Ω" if len(questions) > 4 else False)
        check(f"[{mode}] no slow-wait fallbacks", "not detected in time" not in log, log[-300:])
        check(f"[{mode}] not interrupted", interrupted is False)
        per_q = dt / max(1, len(questions))
        print(f"      {mode}: {dt:.2f} s for {len(questions)} questions = {per_q:.2f} s/question "
              f"(old fixed sleeps alone: 2.80 s/question)")
        if mode == "postback":
            keep = questions

    browser.close()

# outputs from the scraped data
html_path = c2b.build_html(keep, "MOCK-101 Mock Exam", out_dir / "mock.html", "Mock Provider")
json_path = c2b.build_json(keep, "MOCK-101 Mock Exam", out_dir / "mock.json", "Mock Provider")
check("html + json written", html_path.exists() and json.loads(json_path.read_text(encoding="utf-8"))["total_questions"] == TOTAL)
srv.shutdown()
print(f"\n{sum(ok)}/{len(ok)} passed")
