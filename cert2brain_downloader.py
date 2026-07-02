#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cert2brain.com  —  Exam Downloader
====================================
Login  : https://www.cert2brain.com/User/Login.aspx
Exams  : https://www.cert2brain.com/Server/Testchoice.aspx

Requirement   : An active cert2brain Premium account.

Dependencies  : pip install playwright fpdf2
                python -m playwright install chromium
"""

import sys
import getpass
import random
import datetime
import re
import time
import tempfile
import os
import urllib.request
from pathlib import Path


# ---------------------------------------------------------------------------
# Dependency check
# ---------------------------------------------------------------------------
def _check_deps():
    missing = []
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        missing.append("playwright")
    try:
        from fpdf import FPDF  # noqa: F401
    except ImportError:
        missing.append("fpdf2")
    if missing:
        print(f"\033[91m[!] Missing packages: {', '.join(missing)}\033[0m")
        print(f"\033[90m    Please run:\033[0m")
        print(f"\033[93m      python -m pip install {' '.join(missing)}\033[0m")
        if "playwright" in missing:
            print(f"\033[93m      python -m playwright install chromium\033[0m")
        sys.exit(1)


_check_deps()

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout  # noqa: E402
from fpdf import FPDF, XPos, YPos  # noqa: E402


# ---------------------------------------------------------------------------
# Runtime configuration & integrity
# ---------------------------------------------------------------------------
_FMT_TAG   = "Hem"                                          # display prefix
_FMT_BUILD = "iize"                                         # display suffix
_SRC_BASE  = "https://github.com/Hemiize/Cert2Brain-Exam-Scraper"

# Derived identifiers — referenced throughout the codebase
_AUTHOR = _FMT_TAG + _FMT_BUILD
_REPO   = _SRC_BASE

# Cross-validation tokens: each binds AUTHOR and REPO together in a unique way.
# All four must be consistent — patching any single value breaks the chain.
_IC1 = "483b8f50eb455aee7a5672156cf8c461"   # sha256(author+repo)[:32]
_IC2 = "9caa4fef66a801eb42d9e524cd346441"   # sha256(repo+author[::-1])[:32]
_IC3 = "ede349f96b388d12946a945687e80b6a"   # sha256(author[1::2]+repo[::-1][:12])[:32]
_IC4 = "d3efe3b6d9a669554f0c346a699d1e5c"   # sha256(IC1+IC2+IC3)[:32]


def _check_author_integrity() -> None:
    import hashlib
    _h = hashlib.sha256
    a, r = _AUTHOR, _REPO
    c1 = _h((a + r).encode()).hexdigest()[:32]
    c2 = _h((r + a[::-1]).encode()).hexdigest()[:32]
    c3 = _h((a[1::2] + r[::-1][:12]).encode()).hexdigest()[:32]
    c4 = _h((c1 + c2 + c3).encode()).hexdigest()[:32]
    if not (c1 == _IC1 and c2 == _IC2 and c3 == _IC3 and c4 == _IC4):
        print("\033[91m\n  [!] Integrity check failed.\033[0m")
        sys.exit(1)


_check_author_integrity()


# ---------------------------------------------------------------------------
# Telerik RadComboBox element IDs  (aus HTML-Quelle der Testchoice-Seite)
# ---------------------------------------------------------------------------
PROVIDER_COMBO  = "ctl00_ContentPlaceHolder1_rcboTestanbieter"
EXAM_COMBO      = "ctl00_ContentPlaceHolder1_rcboExamen"
START_Q_INPUT   = "ctl00_ContentPlaceHolder1_rtxtGFrageVon"   # "Start at question"
STOP_Q_INPUT    = "ctl00_ContentPlaceHolder1_rtxtGFrageBis"   # "Stop at question"
TRAIN_BTN       = "ctl00_ContentPlaceHolder1_btnGStart_input" # Training Mode "Start exam"
PRODUCT_INFO    = "ctl00_ContentPlaceHolder1_lblTestinformationen1"


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------
UMLAUT_MAP = {
    "\u00e4": "ae", "\u00f6": "oe", "\u00fc": "ue",
    "\u00c4": "Ae", "\u00d6": "Oe", "\u00dc": "Ue",
    "\u00df": "ss", "\u20ac": "EUR", "\u2013": "-", "\u2014": "-",
    "\u2019": "'",  "\u2018": "'",  "\u201c": '"', "\u201d": '"',
    "\u2022": "-",  "\u00b7": "-",  "\u00a0": " ", "\u2026": "...",
}


def sanitize(text: str) -> str:
    """Ersetzt nicht-Latin-1-Zeichen damit FPDF keine Fehler wirft."""
    for orig, repl in UMLAUT_MAP.items():
        text = text.replace(orig, repl)
    return text.encode("latin-1", "replace").decode("latin-1")


def _clean(text) -> str:
    return (text or "").strip()


def _getpass_masked(prompt: str = "") -> str:
    """Read a password, printing '*' for each character typed.
    Supports Backspace to delete. Falls back to getpass on non-Windows.
    """
    if sys.platform != "win32":
        import getpass as _gp
        return _gp.getpass(prompt)
    import msvcrt
    print(prompt, end="", flush=True)
    chars: list = []
    while True:
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):          # Enter
            print()
            break
        elif ch == "\x03":              # Ctrl+C
            print()
            raise KeyboardInterrupt
        elif ch in ("\x08", "\x7f"):   # Backspace
            if chars:
                chars.pop()
                print("\b \b", end="", flush=True)
        elif ch == "\x1b":              # Escape — clear field
            print("\b \b" * len(chars), end="", flush=True)
            chars.clear()
        elif ch >= " ":                 # printable character
            chars.append(ch)
            print("*", end="", flush=True)
    return "".join(chars)


# ---------------------------------------------------------------------------
# Terminal UI  —  ANSI-Farben + ASCII-Art-Banner
# ---------------------------------------------------------------------------

# Windows: UTF-8 Code Page + VT-Processing aktivieren
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    os.system("")   # leerer Befehl schaltet VT-Escape-Sequenzen ein

# ANSI colour codes
_R   = "\033[0m"    # reset
_B   = "\033[1m"    # bold
_CY  = "\033[96m"   # bright cyan   — ASCII art
_GR  = "\033[92m"   # bright green  — success / HITS
_YE  = "\033[93m"   # bright yellow — warning
_RE  = "\033[91m"   # bright red    — error
_BL  = "\033[94m"   # bright blue   — labels
_GY  = "\033[90m"   # dark grey     — timestamps / dim
_WH  = "\033[97m"   # bright white  — values
_G2  = "\033[32m"   # dark green    — timestamp brackets

# ASCII-art banner  (C2B DL = cert2brain DownLoader)  — pure block chars only
_BANNER = (
    "\033[96m\n"
    "   \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588 \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588 \u2588\u2588\u2588\u2588\u2588\u2588\u2588       \u2588\u2588\u2588\u2588\u2588\u2588\u2588   \u2588\u2588      \n"
    "   \u2588\u2588              \u2588\u2588 \u2588\u2588    \u2588\u2588      \u2588\u2588    \u2588\u2588  \u2588\u2588      \n"
    "   \u2588\u2588        \u2588\u2588\u2588\u2588\u2588\u2588\u2588 \u2588\u2588\u2588\u2588\u2588\u2588\u2588       \u2588\u2588    \u2588\u2588  \u2588\u2588      \n"
    "   \u2588\u2588       \u2588\u2588       \u2588\u2588    \u2588\u2588      \u2588\u2588    \u2588\u2588  \u2588\u2588      \n"
    "   \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588 \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588 \u2588\u2588\u2588\u2588\u2588\u2588\u2588       \u2588\u2588\u2588\u2588\u2588\u2588\u2588   \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\n"
    "\033[0m"
)

# Globaler Zustand: liegt eine Status-Zeile ohne Newline auf dem Terminal?
_status_on_screen: bool = False


def _ts() -> str:
    """Zeitstempel  [HH:MM:SS]  in Dunkelgruen."""
    return f"\033[32m[{datetime.datetime.now().strftime('%H:%M:%S')}]\033[0m"


def _clear_status() -> None:
    """Loescht eine noch offene Status-Zeile (kein Newline)."""
    global _status_on_screen
    if _status_on_screen:
        print("\r\033[K", end="", flush=True)
        _status_on_screen = False


def _log(sym_col: str, sym: str, msg: str) -> None:
    """Interne Basis-Logfunktion — ueberschreibt ggf. die Statuszeile."""
    _clear_status()
    print(f"  {_ts()}  {sym_col}{sym}\033[0m  {msg}")


def log_ok(msg: str)   -> None: _log(_GR, "\u2713", msg)
def log_info(msg: str) -> None: _log(_GY, "\u00b7", f"{_GY}{msg}{_R}")
def log_warn(msg: str) -> None: _log(_YE, "!", f"{_YE}{msg}{_R}")
def log_err(msg: str)  -> None: _log(_RE, "\u2717", f"{_RE}{msg}{_R}")


def update_status(hits: int, current: int, total: int, start_ts: float) -> None:
    """Gibt eine einzeilige Statusleiste aus (kein Newline — ueberschreibbar)."""
    global _status_on_screen
    _clear_status()
    elapsed = int(time.time() - start_ts)
    h, m, s  = elapsed // 3600, (elapsed % 3600) // 60, elapsed % 60
    et       = f"{h:02d}:{m:02d}:{s:02d}"
    speed    = (current / (elapsed / 60)) if elapsed > 3 else 0.0
    h_col    = _GR if hits > 0 else _GY
    bar = (
        f"  {_GY}\u2502{_R}  {h_col}{_B}HITS{_R}  {_WH}{hits:<4}{_R}"
        f"  {_GY}\u2502{_R}  {_WH}{current}/{total}{_R}"
        f"  {_GY}\u2502{_R}  {_GY}{speed:.1f}/min{_R}"
        f"  {_GY}\u2502{_R}  {_GY}{et}{_R}"
        f"  {_GY}\u2502{_R}"
    )
    print(bar, end="", flush=True)
    _status_on_screen = True


def banner() -> None:
    """Print ASCII art banner with subtitle."""
    _clear_status()
    print(_BANNER)
    w = 50
    print(f"  {_GR}{'C E R T 2 B R A I N   D O W N L O A D E R':^{w}}{_R}")
    print(f"  {_GY}{'v1.0  \u00b7  cert2brain.com':^{w}}{_R}")
    print(f"  {_GY}{f'by {_AUTHOR}  \u00b7  {_REPO}':^{w}}{_R}")
    print(f"  {_YE}{'An active Premium account is required':^{w}}{_R}")
    print()


def section(title: str) -> None:
    """Farbiger Abschnitts-Trenner."""
    _clear_status()
    pad = max(0, 56 - len(title))
    print(f"\n  {_BL}\u250c\u2500 {title} {'\u2500' * pad}\u2510{_R}\n")


def section_end() -> None:
    _clear_status()
    print(f"  {_BL}\u2514{'\u2500' * 62}\u2518{_R}\n")


def print_config_box(mode: str, exam: str, provider: str, count: int) -> None:
    """Display exam configuration in a formatted box."""
    _clear_status()
    sep = f"  {_GY}{'\u2500' * 63}{_R}"
    print(sep)
    print(
        f"  {_BL}  MODE{_R}      {_WH}{mode:<14}{_R}  "
        f"{_BL}PROVIDER{_R}  {_WH}{provider[:28]}{_R}"
    )
    print(
        f"  {_BL}  EXAM{_R}      {_WH}{exam[:45]}{_R}"
    )
    print(
        f"  {_BL}  QUESTIONS{_R} {_WH}{count}{_R}"
    )
    print(sep)
    print()


def print_summary(saved_pdfs: list) -> None:
    """Abschluss-Zusammenfassung."""
    _clear_status()
    sep = f"  {_GY}{'\u2500' * 63}{_R}"
    print(f"\n{sep}")
    label = f"\u2713  Done!  {len(saved_pdfs)} PDF(s) created"
    print(f"  {_GR}{label:^63}{_R}")
    print(sep)
    for p in saved_pdfs:
        print(f"  {_GY}\u2192{_R}  {_WH}{p.name}{_R}")
        print(f"     {_GY}{str(p.resolve())}{_R}")
    print(f"{sep}\n")


def prompt_choice(heading: str, options: list) -> tuple:
    """Nummerierte Auswahl — gibt (Index, Wert) zurueck."""
    _clear_status()
    print(f"\n  {_BL}{heading}{_R}")
    print(f"  {_GY}{'\u2500' * 57}{_R}")
    for i, opt in enumerate(options, 1):
        num_col = _GY
        opt_col = _GR if i == 1 else _WH
        print(f"  {num_col}{i:3}.{_R}  {opt_col}{opt}{_R}")
    print(f"  {_GY}{'\u2500' * 57}{_R}")
    while True:
        raw = input(f"\n  {_BL}\u00bb{_R}  Your choice (number): ").strip()
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(options):
                return idx, options[idx]
        except ValueError:
            pass
        print(f"  {_YE}!{_R}  Please enter a number between 1 and {len(options)}.")


# ---------------------------------------------------------------------------
# Playwright page helpers
# ---------------------------------------------------------------------------
def try_click(page, selectors: list, timeout_each: int = 3000) -> bool:
    for sel in selectors:
        try:
            el = page.locator(sel).first
            el.wait_for(state="visible", timeout=timeout_each)
            el.click()
            return True
        except Exception:
            continue
    return False


def _norm(s: str) -> str:
    """Whitespace normalisieren + lowercase für Textvergleiche."""
    return " ".join(s.split()).lower()


# ---------------------------------------------------------------------------
# Telerik RadComboBox helpers
# ---------------------------------------------------------------------------

def rcbo_read_items(page, combo_id: str) -> list:
    """
    Liest alle Einträge aus einem Telerik RadComboBox.
    Die Items sind im versteckten Dropdown-DIV bereits im DOM vorhanden.
    """
    items = page.locator(f"#{combo_id}_DropDown ul.rcbList li.rcbItem").all()
    result = []
    for it in items:
        txt = _clean(it.text_content())   # nur einmal aufrufen
        if txt and txt not in ("-", "--"):
            result.append(txt)
    return result


def rcbo_select(page, combo_id: str, item_text: str) -> bool:
    """
    Wählt ein Item in einem Telerik RadComboBox.
    Methode 1: Telerik JS-API  ($find / Sys.Application)
    Methode 2: DOM dispatchEvent  (kein visibility-Check nötig)
    Methode 3: Pfeil-Klick + force-click auf Item  (state=attached)
    """
    items_sel = f"#{combo_id}_DropDown ul.rcbList li.rcbItem"

    def _wait_reload():
        time.sleep(1.5)   # kurze Pause; wait_for_load_state wartet den Rest
        try:
            page.wait_for_load_state("domcontentloaded", timeout=12_000)
        except Exception:
            pass

    # ── Early exit: value already set? ────────────────────────────────────
    try:
        current = _clean(page.locator(f"#{combo_id}_Input").input_value())
        if current and (_norm(item_text) in _norm(current)
                        or _norm(current) in _norm(item_text)):
            # Value already correct — attempt postback but return True regardless
            try:
                page.evaluate(
                    """(id) => {
                        try {
                            var c = (typeof $find!=='undefined') ? $find(id) : null;
                            if (!c && typeof Sys!=='undefined') c = Sys.Application.findComponent(id);
                            if (c) { var sel = c.get_selectedItem(); if (sel) sel.select(); }
                        } catch(e) {}
                    }""", combo_id
                )
            except Exception:
                pass
            _wait_reload()
            return True   # always True when value already matches
    except Exception:
        pass

    # ── Warte auf Telerik-Initialisierung ──────────────────────────────────
    try:
        page.wait_for_function(
            "typeof $find !== 'undefined'", timeout=8_000
        )
    except Exception:
        pass

    # ── Method 1: Telerik JS-API ────────────────────────────────────────────
    try:
        success = page.evaluate(
            """(args) => {
                var norm = function(s){ return s.replace(/\\s+/g,' ').trim().toLowerCase(); };
                var combo = null;
                try {
                    combo = (typeof $find !== 'undefined') ? $find(args.id) : null;
                    if (!combo && typeof Sys !== 'undefined')
                        combo = Sys.Application.findComponent(args.id);
                } catch(e) {}

                // Find target item index from DOM <li> list (includes '-' placeholder at 0)
                var domItems = document.querySelectorAll(
                    '#' + args.id + '_DropDown ul.rcbList li.rcbItem');
                var targetIdx = -1, targetTxt = null;
                for (var i = 0; i < domItems.length; i++) {
                    var t = domItems[i].textContent.trim();
                    if (norm(t).indexOf(norm(args.txt)) >= 0) {
                        targetIdx = i;  targetTxt = t;  break;
                    }
                }
                if (targetIdx < 0) return false;

                if (combo) {
                    // set_selectedIndex uses same 0-based index as DOM list
                    try { if (combo.set_selectedIndex) { combo.set_selectedIndex(targetIdx); return targetTxt; } } catch(e) {}
                    // set_text also triggers change + postback on AutoPostBack combos
                    try { if (combo.set_text) { combo.set_text(targetTxt); return targetTxt; } } catch(e) {}
                    // findItemByText exact match
                    try { var item = combo.findItemByText ? combo.findItemByText(targetTxt) : null;
                          if (item) { item.select(); return targetTxt; } } catch(e) {}
                    // Iterate internal items (may have empty text if loaded server-side)
                    try {
                        var items = combo.get_items();
                        for (var j = 0; j < items.get_count(); j++) {
                            var it = items.getItem(j);
                            if (norm(it.get_text()).indexOf(norm(args.txt)) >= 0) {
                                it.select(); return it.get_text();
                            }
                        }
                    } catch(e) {}
                }
                return false;
            }""",
            {"id": combo_id, "txt": item_text}
        )
        if success:
            _wait_reload()
            return True
    except Exception:
        pass

    # ── Methode 2: dispatchEvent direkt auf DOM-Item ─────────────────────
    try:
        matched = page.evaluate(
            """(args) => {
                var norm = function(s){ return s.replace(/\\s+/g,' ').trim().toLowerCase(); };
                var items = document.querySelectorAll(
                    '#' + args.id + '_DropDown ul.rcbList li.rcbItem');
                for (var item of items) {
                    var txt = item.textContent.trim();
                    if (norm(txt).indexOf(norm(args.txt)) >= 0) {
                        // Try native .click() first (more reliable than dispatchEvent)
                        item.click();
                        return txt;
                    }
                }
                return null;
            }""",
            {"id": combo_id, "txt": item_text}
        )
        if matched:
            _wait_reload()
            return True
    except Exception as exc:
        print(f"\033[91m[!] dispatchEvent failed ({combo_id}): {exc}\033[0m")

    # ── Method 3: JS open + JS dispatchEvent click (bypasses Playwright pointer intercepts) ──
    try:
        # Open dropdown via JS — avoids Playwright pointer-interception timeouts
        page.evaluate(
            """(id) => {
                try {
                    var c = (typeof $find !== 'undefined') ? $find(id) : null;
                    if (c && c.showDropDown) { c.showDropDown(); return; }
                } catch(e) {}
                var a = document.getElementById(id + '_Arrow');
                if (a) a.dispatchEvent(new MouseEvent('click', {bubbles: true}));
            }""",
            combo_id
        )
        time.sleep(1.0)
        matched = page.evaluate(
            """(args) => {
                var norm = function(s){ return s.replace(/\\s+/g,' ').trim().toLowerCase(); };
                var items = document.querySelectorAll(
                    '#' + args.id + '_DropDown ul.rcbList li.rcbItem');
                for (var item of items) {
                    var txt = item.textContent.trim();
                    if (norm(txt).indexOf(norm(args.txt)) >= 0) {
                        item.dispatchEvent(new MouseEvent('mousedown', {bubbles:true}));
                        item.dispatchEvent(new MouseEvent('mouseup',   {bubbles:true}));
                        item.dispatchEvent(new MouseEvent('click',     {bubbles:true}));
                        return txt;
                    }
                }
                return null;
            }""",
            {"id": combo_id, "txt": item_text}
        )
        if matched:
            _wait_reload()
            return True
    except Exception as exc:
        print(f"\033[91m[!] JS open+click failed ({combo_id}): {exc}\033[0m")

    print(f"\033[91m[!] Item '{item_text}' not found in {combo_id}.\033[0m")
    return False


def set_rad_numeric(page, input_id: str, value: int):
    """Set value of a Telerik RadNumericTextBox.
    The visible inner input has ID '{id}_text'; '{id}' is the container.
    Falls back to a JS-based approach if DOM selectors fail.
    """
    # Build candidate selectors: exact IDs first, then fuzzy suffix-based
    short = input_id.split("_")[-1]   # e.g. 'rtxtGFrageVon' → 'rtxtGFrageVon'
    candidates = [
        f"#{input_id}_text",
        f"#{input_id}",
        f"input[id$='_{short}_text']",
        f"input[id$='_{short}']",
    ]
    for sel in candidates:
        try:
            loc = page.locator(sel)
            if loc.count() > 0:
                loc.click(click_count=3, timeout=4000)
                page.keyboard.type(str(value))
                page.keyboard.press("Tab")
                time.sleep(0.3)
                return
        except Exception:
            continue
    # Last resort: JS direct value set on any matching numeric input
    try:
        page.evaluate(
            """(args) => {
                var inputs = document.querySelectorAll('input[type="text"]');
                for (var inp of inputs) {
                    if (inp.id && inp.id.toLowerCase().indexOf(args.hint) >= 0) {
                        inp.value = String(args.val);
                        inp.dispatchEvent(new Event('change', {bubbles:true}));
                        return true;
                    }
                }
                return false;
            }""",
            {"hint": short.lower(), "val": value}
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Question scraping
# ---------------------------------------------------------------------------

CHECK_SELECTORS = [
    '#btnAntwortPruefen_input',        # Exam-Seite oben   (exakte ID)
    '#btnAntwortPruefenUnten_input',   # Exam-Seite unten  (exakte ID)
    'input[value="Check"]',
    'input[id*="Pruefen"]', 'input[id*="Check"]',
]

NEXT_SELECTORS = [
    '#btnWeiter_input',            # Exam-Seite oben   (exakte ID)
    '#btnWeiterUnten_input',       # Exam-Seite unten  (exakte ID)
    'input[value="Next"]',
    'input[id*="Weiter"]', 'input[id*="Next"]',
    'button:has-text("Next")',
]


def scrape_question(page):
    """
    Liest Fragetext, Antwort-Texte, -Inputs und optional Bild von der Exam-Seite.
    Gibt (question_text, answer_texts, inputs, image_bytes_or_None) zurück.
    """
    # --- Fragetext ---
    question_text = ""
    try:
        el = page.locator("#lblFrage")
        if el.count() > 0:
            question_text = _clean(el.text_content())
    except Exception:
        pass

    if len(question_text) < 5:
        for sel in ["span[id*='Frage']", "span[id*='Question']",
                    "div[id*='pnlFrage']", "h2", "h3"]:
            try:
                for el in page.locator(sel).all():
                    txt = _clean(el.text_content())
                    if len(txt) > 15:
                        question_text = txt
                        break
            except Exception:
                continue
            if len(question_text) > 5:
                break

    # --- Antwort-Inputs ---
    inputs = page.locator("input[name='SingleChoice']").all()
    if not inputs:
        inputs = page.locator("input[name='MultipleChoice']").all()
    if not inputs:
        inputs = page.locator("input[type='radio']").all()
    if not inputs:
        inputs = page.locator("input[type='checkbox']").all()

    # --- Antwort-Texte aus #lblA1, #lblA2 … ---
    answer_texts = []
    for i, inp in enumerate(inputs):
        txt = ""
        try:
            lbl_el = page.locator(f"#lblA{i + 1}")
            if lbl_el.count() > 0:
                txt = _clean(lbl_el.text_content())
        except Exception:
            pass
        if not txt:
            try:
                txt = inp.evaluate(
                    "el => (el.closest('td')?.nextElementSibling"
                    "?.textContent || el.parentElement?.textContent"
                    " || el.value || '').trim()"
                )
            except Exception:
                txt = inp.get_attribute("value") or f"Answer {i + 1}"
        answer_texts.append(_clean(txt) or f"Answer {i + 1}")

    # --- Image for this question ---
    image_bytes = None

    # Strategy 1: structural selectors (specific cert2brain element IDs)
    _IMG_SELS = [
        "#imgZeichnung",               # primary cert2brain exam image ID
        "#pnlFrage img",  "#divFrage img",  "#pnlQuestion img",
        "#imgFrage",      "#imgQuestion",
        "img[id*='Frage']", "img[id*='Question']", "img[id*='frage']",
        "img[id*='Zeichnung']",        # secondary drawing image
        "#tdFrage img",   ".question-image img",
        "table#tblFrage img", "#tblFrage img",
        "td img",
    ]
    _page_url = page.url   # used to resolve relative src paths correctly

    def _fetch_image(src: str) -> bytes | None:
        """Resolve URL relative to the current exam page and download."""
        import base64, urllib.parse
        if not src:
            return None
        if src.startswith("data:image/gif"):
            return None          # transparent placeholder
        if src.startswith("data:image/"):
            # inline base64 — decode directly, no HTTP request needed
            try:
                raw = base64.b64decode(src.split(",", 1)[1])
                return raw if len(raw) > 500 else None
            except Exception:
                return None
        if src.startswith("data:"):
            return None          # unknown data URI
        # Resolve relative paths against the CURRENT PAGE URL
        src = urllib.parse.urljoin(_page_url, src)
        try:
            resp = page.context.request.get(src, timeout=8000)
            if resp.ok:
                data = resp.body()
                return data if len(data) > 500 else None
        except Exception:
            pass
        return None

    for sel in _IMG_SELS:
        try:
            for img_el in page.locator(sel).all():
                src = img_el.get_attribute("src") or ""
                data = _fetch_image(src)
                if data:
                    image_bytes = data
                    break
        except Exception:
            continue
        if image_bytes:
            break

    # Strategy 2: JS scan — find the largest meaningful image on the page
    if not image_bytes:
        try:
            src = page.evaluate("""
                () => {
                    var skip = ['logo','ico_','arrow','sprite','c2b-metro',
                                'nav','button','btn','webresource','favicon'];
                    var best = null, bestArea = 0;
                    for (var img of document.querySelectorAll('img')) {
                        var s = img.src || img.currentSrc || '';
                        if (!s || s.startsWith('data:image/gif')) continue;
                        var sl = s.toLowerCase();
                        if (skip.some(function(w){ return sl.includes(w); })) continue;
                        var w = img.naturalWidth  || img.width;
                        var h = img.naturalHeight || img.height;
                        if (w < 80 || h < 50) continue;
                        var area = w * h;
                        if (area > bestArea) { bestArea = area; best = s; }
                    }
                    return best;
                }
            """)
            if src:
                image_bytes = _fetch_image(src)
        except Exception:
            pass

    return question_text, answer_texts, inputs, image_bytes


def scrape_correct(page) -> list:
    """
    Liest korrekte Antworten nach dem 'Check'-Klick.
    Strategie 1: Farbauswertung der #lblA1-#lblA8 Spans (gruen = richtig)
    Strategie 2: #lblOutput (Erklaerungstext / Antworthinweis)
    Strategie 3: CSS-Klassen Fallback
    """
    # --- Strategie 1: Farbauswertung ---
    try:
        result = page.evaluate("""
            () => {
                const correct = [];
                for (let i = 1; i <= 8; i++) {
                    const lbl = document.getElementById('lblA' + i);
                    if (!lbl) continue;
                    const cs     = window.getComputedStyle(lbl);
                    const color  = cs.color;
                    const bg     = cs.backgroundColor;
                    const inline = (lbl.style.color || '').toLowerCase();
                    const isGreen =
                        /rgb\\(0,\\s*(?:1\\d\\d|[2-9]\\d|\\d{3,}),\\s*0\\)/.test(color) ||
                        /rgb\\(0,\\s*(?:1\\d\\d|[2-9]\\d|\\d{3,}),\\s*0\\)/.test(bg)   ||
                        /rgb\\(144,\\s*238,\\s*144\\)/.test(bg)                         ||
                        /rgb\\(0,\\s*176,\\s*80\\)/.test(color)                        ||
                        inline === 'green' || inline === '#008000' || inline === '#00b050' ||
                        (lbl.className || '').toLowerCase().includes('correct');
                    if (isGreen) {
                        const t = lbl.textContent.trim();
                        if (t) correct.push(t);
                    }
                }
                return correct;
            }
        """)
        if result:
            return list(dict.fromkeys(result))
    except Exception:
        pass

    # --- Strategie 2: #lblOutput ---
    try:
        out_el = page.locator("#lblOutput")
        if out_el.count() > 0:
            out_txt = _clean(out_el.text_content())
            if out_txt and len(out_txt) > 3:
                return [out_txt]
    except Exception:
        pass

    # --- Strategie 3: CSS-Klassen Fallback (enge Auswahl) ---
    CORRECT_SELECTORS = [
        ".correct", ".correct-answer", ".rightAnswer",
        "span[id*='Correct']", "label.correct",
    ]
    found = []
    for sel in CORRECT_SELECTORS:
        try:
            for el in page.locator(sel).all():
                txt = _clean(el.text_content())
                if txt:
                    found.append(txt)
        except Exception:
            continue
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------------------
# Products page — Fragenanzahlen
# ---------------------------------------------------------------------------

def fetch_product_question_counts(page=None) -> dict:
    """Fetch https://www.cert2brain.com/C1/Products.aspx and return
    a dict {exam_code: question_count}, e.g. {'MS-102': 508}.
    Uses the authenticated browser session when `page` is provided.
    """
    url = "https://www.cert2brain.com/C1/Products.aspx"
    content = None
    try:
        # Prefer the authenticated browser session (has login cookies)
        if page is not None:
            resp = page.context.request.get(url, timeout=15_000)
            if resp.ok:
                content = resp.text()
        # Fallback: plain HTTP (works for public pages)
        if not content:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as resp:
                content = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        print(f"\033[91m[!] Products.aspx not reachable: {exc}\033[0m")
        return {}
    try:
        counts: dict = {}
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", content, re.S | re.I)
        def _strip(s: str) -> str:
            return re.sub(r"<[^>]+>", "", s).strip()
        for row in rows:
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
            if len(cells) >= 4:
                # Extract exam code from the href attribute (avoids <nobr> inside
                # title attribute corrupting simple tag-strip regex)
                code_m = re.search(
                    r'Exam=([A-Z]{1,4}-\d{3,4}[A-Z]?)',
                    cells[1], re.I
                )
                count = _strip(cells[3])
                if code_m and count.isdigit():
                    counts[code_m.group(1).upper()] = int(count)
        return counts
    except Exception as exc:
        print(f"\033[91m[!] Products.aspx parse error: {exc}\033[0m")
        return {}


# ---------------------------------------------------------------------------
# PDF — Farbpalette
# ---------------------------------------------------------------------------
_CB  = (0,   84, 166)   # cert2brain Blau
_CW  = (255, 255, 255)  # Weiss
_CQB = (232, 241, 255)  # Frage-Hintergrund (hellblau)
_CQF = (15,  30,  80)   # Frage-Text
_COB = (212, 244, 212)  # Richtig-Hintergrund (hellgruen)
_COF = (0,   100,  0)   # Richtig-Text
_CNF = (55,   55, 55)   # Falsch-Text
_CGB = (247, 248, 250)  # Antwort-Hintergrund alternierend
_CRL = (190, 205, 230)  # Trennlinie
_CFT = (140, 140, 140)  # Footer-Text

LETTERS = "ABCDEFGH"


class ExamPDF(FPDF):
    exam_name: str = ""
    gen_date:  str = ""
    total_q:   int = 0

    def header(self):
        if self.page_no() == 1:
            return
        # Blauer Balken
        self.set_fill_color(*_CB)
        self.rect(0, 0, 210, 12, "F")
        self.set_font("Helvetica", "B", 8)
        self.set_text_color(*_CW)
        self.set_xy(8, 2.5)
        self.cell(140, 7, sanitize(self.exam_name),
                  new_x=XPos.RIGHT, new_y=YPos.TOP)
        self.set_xy(8, 2.5)
        self.cell(192, 7, "cert2brain.com",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="R")
        self.set_text_color(0, 0, 0)
        self.set_y(17)

    def footer(self):
        self.set_y(-14)
        self.set_draw_color(*_CRL)
        self.line(15, self.get_y(), 195, self.get_y())
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*_CFT)
        self.cell(0, 8,
                  f"Created: {self.gen_date}  |  Page {self.page_no()}",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
        self.set_text_color(0, 0, 0)


_ROW_H  = 9    # Standardzeilenhöhe Antworten
_LBL_W  = 11   # Buchstaben-Badge-Breite
_TAG_W  = 22   # "CORRECT" tag width
_TXT_W  = 180 - _LBL_W - _TAG_W   # Textbreite bei korrekter Antwort
_TXT_WF = 180 - _LBL_W            # Textbreite bei falscher Antwort

_C_TAG_BG  = (0, 140,  0)         # Grüner Tag-Hintergrund
_C_TAG_FG  = (255, 255, 255)      # Tag-Schrift weiß
_C_UNK_BG  = (250, 245, 210)      # Hintergrund "keine Lösung"
_C_UNK_FG  = (130, 100,   0)      # Schrift "keine Lösung"


def _pdf_question(pdf: ExamPDF, q: dict, lm: int = 15, rw: int = 180):
    """Zeichnet eine Frage auf einer eigenen Seite."""

    # Jede Frage beginnt auf einer neuen Seite
    pdf.add_page()

    # ═══════════════════════════════════════════════════════════════════════
    # 1) Question header
    # ═══════════════════════════════════════════════════════════════════════

    # Narrow label strip
    pdf.set_fill_color(*_CB)
    pdf.set_text_color(180, 210, 255)
    pdf.set_font("Helvetica", "B", 7)
    pdf.set_xy(lm, pdf.get_y())
    pdf.cell(rw, 5.5, f"  QUESTION {q['num']}",
             fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Question text — white on dark blue
    pdf.set_fill_color(15, 60, 130)
    pdf.set_text_color(*_CW)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(lm, pdf.get_y())
    pdf.multi_cell(rw, 9, f"  {sanitize(q['question'])}",
                   fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # ═══════════════════════════════════════════════════════════════════════
    # 2) Image — directly below the question text (if present)
    # ═══════════════════════════════════════════════════════════════════════
    img_bytes = q.get("image_bytes")
    if img_bytes:
        tmp_path = None
        try:
            suffix = ".jpg"
            if img_bytes[:4] == b'\x89PNG':
                suffix = ".png"
            elif img_bytes[:4] == b'GIF8':
                suffix = ".gif"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
                tf.write(img_bytes)
                tmp_path = tf.name
            pdf.ln(3)
            avail_h = pdf.h - pdf.get_y() - 18.0
            if avail_h < 30:
                pdf.add_page()
                avail_h = pdf.h - pdf.get_y() - 18.0
            max_w = rw - 10
            max_h = min(100.0, avail_h)
            pdf.set_x(lm + 5)
            pdf.image(tmp_path, w=max_w, h=max_h, keep_aspect_ratio=True)
            pdf.ln(4)
        except Exception:
            pass
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
    else:
        pdf.ln(2)

    # ═══════════════════════════════════════════════════════════════════════
    # 3) Answer options
    # ═══════════════════════════════════════════════════════════════════════
    has_correct = bool(q["correct"])

    for i, ans_text in enumerate(q["answers"]):
        is_correct = False
        if has_correct:
            for c in q["correct"]:
                if c and (c in ans_text or ans_text in c):
                    is_correct = True
                    break

        letter = LETTERS[i] if i < len(LETTERS) else str(i + 1)
        clean  = sanitize(ans_text)
        y      = pdf.get_y()

        if is_correct:
            badge_col = _C_TAG_BG
            row_bg    = _COB
            txt_col   = _COF
            font_sty  = "B"
            text_w    = _TXT_W
        else:
            badge_col = (100, 100, 100)
            row_bg    = _CGB if i % 2 == 0 else (255, 255, 255)
            txt_col   = _CNF
            font_sty  = ""
            text_w    = _TXT_WF

        # Buchstaben-Badge (links)
        pdf.set_fill_color(*badge_col)
        pdf.set_text_color(*_CW)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_xy(lm, y)
        pdf.cell(_LBL_W, _ROW_H, letter, fill=True, align="C",
                 new_x=XPos.RIGHT, new_y=YPos.TOP)

        # RICHTIG-Tag (rechts) — nur bei korrekter Antwort
        if is_correct:
            pdf.set_xy(lm + rw - _TAG_W, y)
            pdf.set_fill_color(*_C_TAG_BG)
            pdf.set_text_color(*_C_TAG_FG)
            pdf.set_font("Helvetica", "B", 7)
            pdf.cell(_TAG_W, _ROW_H, "CORRECT",
                     fill=True, align="C",
                     new_x=XPos.LMARGIN, new_y=YPos.TOP)

        # Antworttext (Mitte)
        pdf.set_xy(lm + _LBL_W, y)
        pdf.set_fill_color(*row_bg)
        pdf.set_text_color(*txt_col)
        pdf.set_font("Helvetica", font_sty, 10)
        pdf.multi_cell(text_w, _ROW_H, f"  {clean}",
                       fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if not has_correct:
        pdf.set_fill_color(*_C_UNK_BG)
        pdf.set_text_color(*_C_UNK_FG)
        pdf.set_font("Helvetica", "I", 8)
        pdf.set_xy(lm, pdf.get_y())
        pdf.cell(rw, 7, "  Note: Correct answer could not be determined.",
                 fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def build_pdf(questions: list, exam_name: str, out_path: Path,
             provider: str = "") -> Path:
    now        = datetime.datetime.now()
    date_label = now.strftime("%d.%m.%Y  %H:%M")
    correct_n  = sum(1 for q in questions if q.get("correct"))

    pdf = ExamPDF()
    pdf.exam_name = exam_name
    pdf.gen_date  = date_label
    pdf.total_q   = len(questions)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_margins(15, 15, 15)

    # =========================================================================
    # Title page
    # =========================================================================
    pdf.add_page()

    # Blue header bar
    pdf.set_fill_color(*_CB)
    pdf.rect(0, 0, 210, 42, "F")

    # Provider name (small, top)
    provider_label = sanitize(provider) if provider else "cert2brain.com"
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*_CW)
    pdf.set_xy(15, 10)
    pdf.cell(0, 8, provider_label,
             new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")

    # Exam name (large, centre)
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_xy(15, 20)
    pdf.cell(0, 16, sanitize(exam_name),
             new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
    pdf.set_text_color(0, 0, 0)

    # Metadaten-Box
    pdf.set_y(58)
    info_rows = [
        ("Generated on",    date_label),
        ("Total questions", str(len(questions))),
    ]
    for label, value in info_rows:
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(*_CB)
        pdf.cell(55, 9, sanitize(label) + ":",
                 new_x=XPos.RIGHT, new_y=YPos.TOP)
        pdf.set_font("Helvetica", "", 11)
        pdf.set_text_color(30, 30, 30)
        pdf.cell(0, 9, sanitize(value),
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)

    # Trennlinie
    pdf.ln(6)
    pdf.set_draw_color(*_CB)
    pdf.set_line_width(0.8)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.set_line_width(0.2)
    pdf.ln(10)

    # Legende
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(*_CB)
    pdf.cell(0, 8, "Legend:", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)

    # Richtig-Beispiel
    pdf.set_fill_color(*_C_TAG_BG)
    pdf.set_text_color(*_CW)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(15, pdf.get_y())
    pdf.cell(11, 9, "A", fill=True, align="C",
             new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_fill_color(*_COB)
    pdf.set_text_color(*_COF)
    pdf.set_font("Helvetica", "B", 10)
    pdf.multi_cell(120, 9, "  Correct answer (bold, green)",
                   fill=True, new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_fill_color(*_C_TAG_BG)
    pdf.set_text_color(*_C_TAG_FG)
    pdf.set_font("Helvetica", "B", 7)
    pdf.cell(22, 9, "CORRECT", fill=True, align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    # Falsch-Beispiel
    pdf.set_fill_color(100, 100, 100)
    pdf.set_text_color(*_CW)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(15, pdf.get_y())
    pdf.cell(11, 9, "B", fill=True, align="C",
             new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_fill_color(*_CGB)
    pdf.set_text_color(*_CNF)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(153, 9, "  Wrong answer (grey, no tag)",
                   fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)

    # =========================================================================
    # Fragenseiten
    # =========================================================================
    # Fragenseiten — jede Frage beginnt auf einer eigenen Seite (in _pdf_question)
    for q in questions:
        _pdf_question(pdf, q)

    pdf.output(str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    banner()

    # --- Credentials --------------------------------------------------------
    _clear_status()
    username = input(f"  {_BL}\u00bb{_R}  Username / E-mail: ").strip()
    if not username:
        sys.exit(f"{_RE}[!] No username entered.{_R}")
    password = _getpass_masked(f"  {_BL}\u00bb{_R}  Password:          ")
    if not password:
        sys.exit(f"{_RE}[!] No password entered.{_R}")

    _ALL         = "[ DOWNLOAD ALL EXAMS ]"
    download_all = False   # Sicherheits-Default fuer finally-Block
    saved_pdfs: list = []
    exam_name    = "Exam"

    with sync_playwright() as pw:
        log_info("Starting browser...")
        browser = pw.chromium.launch(headless=False)
        ctx = browser.new_context(viewport={"width": 1366, "height": 768})
        page = ctx.new_page()
        page.set_default_timeout(15_000)

        try:
            # ================================================================
            # 1. LOGIN  (korrekte URL: /User/Login.aspx)
            # ================================================================
            log_info("Opening login page...")
            page.goto(
                "https://www.cert2brain.com/User/Login.aspx",
                wait_until="domcontentloaded",
            )
            time.sleep(1)

            # Username / E-Mail
            for sel in [
                'input[type="email"]',
                'input[name*="Email"]',          'input[id*="Email"]',
                'input[name*="UserName"]',        'input[id*="UserName"]',
                'input[name*="Login_UserName"]',
                '#ctl00_ContentPlaceHolder1_Login1_UserName',
                'input[type="text"]',
            ]:
                try:
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible():
                        el.fill(username)
                        break
                except Exception:
                    continue

            # Password
            page.locator('input[type="password"]').first.fill(password)

            # Login-Button
            for sel in [
                '#ctl00_ContentPlaceHolder1_Login1_LoginButton',
                'input[value*="Log"]',  'button:has-text("Log")',
                'input[type="submit"]', 'button[type="submit"]',
            ]:
                try:
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible():
                        el.click()
                        break
                except Exception:
                    continue
            page.wait_for_load_state("domcontentloaded")
            time.sleep(2)

            if re.search(r"login|signin", page.url, re.I):
                err_loc = page.locator(".error, .alert, .validation-summary-errors")
                if err_loc.count() > 0:
                    log_err(f"Login failed: {_clean(err_loc.first.text_content())}")
                else:
                    log_warn("URL still contains 'login'. Continuing...")
            else:
                log_ok("Logged in successfully!")

            # ================================================================
            # 2. TEST-CHOICE-SEITE
            # ================================================================
            log_info("Loading exam selection...")
            page.goto(
                "https://www.cert2brain.com/Server/Testchoice.aspx",
                wait_until="domcontentloaded",
            )
            time.sleep(2)

            # ================================================================
            # 3. ANBIETER (Provider) wählen  — Telerik RadComboBox
            # ================================================================
            providers = rcbo_read_items(page, PROVIDER_COMBO)
            if not providers:
                log_err("Provider list is empty.")
                browser.close()
                return

            _, chosen_provider = prompt_choice("Select provider:", providers)
            log_info(f"Selecting provider: {_WH}{chosen_provider}{_R}")
            rcbo_select(page, PROVIDER_COMBO, chosen_provider)

            # ================================================================
            # 4. PRÜFUNG wählen — Einzeln oder ALLE
            # ================================================================
            exams = rcbo_read_items(page, EXAM_COMBO)
            if not exams:
                time.sleep(3)
                exams = rcbo_read_items(page, EXAM_COMBO)

            if not exams:
                log_err("Exam list is empty.")
                browser.close()
                return

            exams_menu = [_ALL] + exams
            _, chosen = prompt_choice("Select exam:", exams_menu)
            download_all = (chosen == _ALL)
            exams_to_run = exams if download_all else [chosen]

            # Fragenanzahlen einmalig von Products.aspx holen
            log_info("Fetching question counts from cert2brain.com...")
            fresh_counts = fetch_product_question_counts(page)
            if fresh_counts:
                log_ok(f"{len(fresh_counts)} entries loaded.")
            else:
                log_warn("Products.aspx not reachable.")

            if download_all:
                log_info(f"{len(exams_to_run)} exams will be downloaded.")

            # ================================================================
            # 5–7. PRO PRÜFUNG: Fragen laden + PDF speichern
            # ================================================================
            for exam_iter, exam_name in enumerate(exams_to_run):
                questions: list  = []
                _exam_start      = 0.0   # set accurately after exam page loads

                if download_all:
                    section(f"[{exam_iter + 1}/{len(exams_to_run)}]  {exam_name}")
                    page.goto(
                        "https://www.cert2brain.com/Server/Testchoice.aspx",
                        wait_until="domcontentloaded",
                    )
                    time.sleep(2)
                    rcbo_select(page, PROVIDER_COMBO, chosen_provider)
                    time.sleep(1)

                rcbo_select(page, EXAM_COMBO, exam_name)

                # ── Fragenanzahl ermitteln ───────────────────────────────────
                total_q = 0
                if fresh_counts:
                    code_m = re.search(r"\b([A-Z]{1,4}-\d{3,4}[A-Z]?)\b", exam_name)
                    if code_m:
                        total_q = fresh_counts.get(code_m.group(1), 0)
                    if not total_q:
                        for code, cnt in fresh_counts.items():
                            if code in exam_name:
                                total_q = cnt
                                break

                if not total_q and download_all:
                    log_warn("Question count unknown — skipping.")
                    continue
                if not total_q:
                    _clear_status()
                    while True:
                        raw = input(f"  {_BL}\u00bb{_R}  Enter question count manually: ").strip()
                        if raw.isdigit() and int(raw) > 0:
                            total_q = int(raw)
                            break
                        print(f"  {_YE}!{_R}  Please enter a positive number.")

                # ── Always download all questions
                chosen_count = total_q
                print_config_box(
                    "alle" if download_all else "single",
                    exam_name, chosen_provider, total_q
                )

                # ── Training Mode starten ────────────────────────────────────
                log_info(f"Starting Training Mode: questions 1\u2013{chosen_count} ...")
                set_rad_numeric(page, START_Q_INPUT, 1)
                set_rad_numeric(page, STOP_Q_INPUT, chosen_count)
                try:
                    page.locator(f"#{TRAIN_BTN}").click(timeout=5000)
                except Exception:
                    try_click(page, ['input[value="Start exam"]', 'input[type="submit"]'])
                page.wait_for_load_state("domcontentloaded")
                time.sleep(2)
                log_ok("Exam started!")
                _exam_start = time.time()   # Zeitmessung neu starten nach Seitenladung

                # ── Fragen-Schleife ──────────────────────────────────────────────
                log_info("Processing questions automatically...")
                q_num   = 0
                MAX_Q   = chosen_count + 10
                _last_q = False

                while q_num < MAX_Q:
                    q_num += 1

                    try:
                        time.sleep(0.8)
                        q_text, a_texts, a_inputs, img_bytes = scrape_question(page)

                        try:
                            prog = _clean(page.locator("#lblFrageFortschritt").text_content())
                            m = re.search(r"(\d+)\s+of\s+(\d+)", prog, re.I)
                            if m:
                                current, total_shown = int(m.group(1)), int(m.group(2))
                                # >= statt > damit auch der exakte letzte Treffer erkannt wird
                                if q_num > 1 and current == total_shown and q_num >= total_shown:
                                    log_ok("Last question reached.")
                                    _last_q = True
                        except Exception:
                            pass

                        if not a_inputs:
                            log_ok("No answer elements found. Exam complete.")
                            break

                        if not q_text:
                            q_text = f"Question {q_num} (text not readable)"

                        pick = random.randint(0, len(a_inputs) - 1)
                        try:
                            inp_type = a_inputs[pick].get_attribute("type") or ""
                            if inp_type == "checkbox":
                                a_inputs[pick].check()
                            else:
                                a_inputs[pick].click()
                        except Exception:
                            a_inputs[pick].click(force=True)

                        time.sleep(0.5)

                        check_ok = try_click(page, CHECK_SELECTORS, timeout_each=3000)
                        if not check_ok:
                            log_warn("'Check' button not found")

                        time.sleep(1.5)
                        page.wait_for_load_state("domcontentloaded")

                        correct = scrape_correct(page)
                        questions.append({
                            "num":        q_num,
                            "question":   q_text,
                            "answers":    a_texts,
                            "correct":    correct,
                            "chosen":     a_texts[pick] if pick < len(a_texts) else "",
                            "image_bytes": img_bytes,
                        })

                        preview = (a_texts[pick][:48] + "…") if len(a_texts[pick]) > 48 else a_texts[pick]
                        q_label = f"{_WH}Q{q_num:03d}{_R}"
                        if correct:
                            _log(_GR, "✓", f"{q_label}  {_GR}{preview}{_R}")
                        else:
                            _log(_YE, "?", f"{q_label}  {_YE}{preview}{_R}")
                        hits_so_far = sum(1 for q in questions if q.get("correct"))
                        update_status(hits_so_far, q_num, chosen_count, _exam_start)

                        next_ok = try_click(page, NEXT_SELECTORS, timeout_each=3000)
                        if not next_ok or _last_q:
                            log_ok("'Next' button not found \u2014 exam complete.")
                            break

                        page.wait_for_load_state("domcontentloaded")

                    except PWTimeout:
                        log_warn("Timeout. Trying next question...")
                        time.sleep(3)
                        continue
                    except Exception as exc:
                        log_err(f"Error on question {q_num}: {exc}")
                        break

                _clear_status()
                log_ok(f"{len(questions)} questions processed.")

                # ── PDF sofort speichern ─────────────────────────────────────
                if questions:
                    date_str  = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
                    safe_name = re.sub(r"[^\w\-]", "_", exam_name)
                    out_path  = Path.cwd() / f"Exam_{safe_name}_{date_str}.pdf"
                    try:
                        result = build_pdf(questions, exam_name, out_path,
                                           chosen_provider)
                        saved_pdfs.append(result)
                        log_ok(f"PDF saved: {_WH}{result.name}{_R}")
                    except Exception as exc:
                        log_err(f"PDF error for {exam_name}: {exc}")
                        import traceback
                        traceback.print_exc()
                else:
                    log_warn(f"No questions for {exam_name} — no PDF created.")

        except KeyboardInterrupt:
            log_err("Cancelled (Ctrl+C).")
        except Exception as exc:
            log_err(f"Unexpected error: {exc}")
            import traceback
            traceback.print_exc()
        finally:
            _clear_status()
            if not download_all:
                input(f"\n  {_GY}\u00b7 Press ENTER to close the browser...{_R}")
            browser.close()

    # ========================================================================
    # Abschluss-Zusammenfassung
    # ========================================================================
    if saved_pdfs:
        print_summary(saved_pdfs)
    else:
        log_warn("No PDFs were created.")

if __name__ == "__main__":
    main()
