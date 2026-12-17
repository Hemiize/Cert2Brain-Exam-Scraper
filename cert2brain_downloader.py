#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cert2brain.com  —  Exam Downloader
====================================
Login  : https://www.cert2brain.com/User/Login.aspx
Exams  : https://www.cert2brain.com/Server/Testchoice.aspx

Requirement   : An active cert2brain Premium account.

Dependencies  : pip install playwright
                python -m playwright install chromium
"""

import sys
import getpass
import random
import datetime
import re
import time
import os
import urllib.parse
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
    if missing:
        print(f"\033[91m[!] Missing packages: {', '.join(missing)}\033[0m")
        print(f"\033[90m    Please run:\033[0m")
        print(f"\033[93m      python -m pip install {' '.join(missing)}\033[0m")
        if "playwright" in missing:
            print(f"\033[93m      python -m playwright install chromium\033[0m")
        sys.exit(1)


_check_deps()

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout  # noqa: E402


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
        if ch in ("\x00", "\xe0"):      # arrow/F/Del keys: prefix + scan code
            msvcrt.getwch()             # drop the scan code as well
            continue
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
# Saved account
# ---------------------------------------------------------------------------
# Windows: Windows Credential Manager (generic credential, encrypted for the
# current Windows user; visible and removable under "Windows Credentials").
# Other systems: the optional `keyring` package, if installed.
# The password is never written to a plain file.
CRED_TARGET = "cert2brain-downloader"


def _wincred():
    """ctypes bindings for CredReadW / CredWriteW / CredDeleteW / CredFree."""
    import ctypes
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD),
                    ("dwHighDateTime", wintypes.DWORD)]

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags",              wintypes.DWORD),
            ("Type",               wintypes.DWORD),
            ("TargetName",         wintypes.LPWSTR),
            ("Comment",            wintypes.LPWSTR),
            ("LastWritten",        FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob",     ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist",            wintypes.DWORD),
            ("AttributeCount",     wintypes.DWORD),
            ("Attributes",         ctypes.c_void_p),
            ("TargetAlias",        wintypes.LPWSTR),
            ("UserName",           wintypes.LPWSTR),
        ]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    PCRED = ctypes.POINTER(CREDENTIALW)
    adv.CredReadW.argtypes   = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.POINTER(PCRED)]
    adv.CredReadW.restype    = wintypes.BOOL
    adv.CredWriteW.argtypes  = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    adv.CredWriteW.restype   = wintypes.BOOL
    adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    adv.CredDeleteW.restype  = wintypes.BOOL
    adv.CredFree.argtypes    = [ctypes.c_void_p]
    adv.CredFree.restype     = None
    return ctypes, CREDENTIALW, PCRED, adv


_CRED_TYPE_GENERIC   = 1
_CRED_PERSIST_LOCAL  = 2      # this Windows user on this PC, survives reboots


def load_account(target: str = CRED_TARGET):
    """Return (username, password) or None."""
    if sys.platform == "win32":
        try:
            ctypes, _, PCRED, adv = _wincred()
            pcred = PCRED()
            if not adv.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
                return None
            try:
                c = pcred.contents
                blob = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
                return (c.UserName or ""), blob.decode("utf-16-le")
            finally:
                adv.CredFree(pcred)
        except Exception:
            return None
    try:
        import json
        import keyring
        raw = keyring.get_password(target, "account")
        if raw:
            d = json.loads(raw)
            return d["username"], d["password"]
    except Exception:
        pass
    return None


def save_account(username: str, password: str, target: str = CRED_TARGET) -> bool:
    if sys.platform == "win32":
        try:
            ctypes, CREDENTIALW, _, adv = _wincred()
            blob = password.encode("utf-16-le")
            buf = (ctypes.c_ubyte * max(1, len(blob))).from_buffer_copy(blob or b"\0")
            cred = CREDENTIALW()
            cred.Type               = _CRED_TYPE_GENERIC
            cred.TargetName         = target
            cred.Comment            = "cert2brain Exam Downloader login"
            cred.CredentialBlobSize = len(blob)
            cred.CredentialBlob     = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
            cred.Persist            = _CRED_PERSIST_LOCAL
            cred.UserName           = username
            return bool(adv.CredWriteW(ctypes.byref(cred), 0))
        except Exception:
            return False
    try:
        import json
        import keyring
        keyring.set_password(target, "account",
                             json.dumps({"username": username, "password": password}))
        return True
    except Exception:
        return False


def forget_account(target: str = CRED_TARGET) -> bool:
    if sys.platform == "win32":
        try:
            _, _, _, adv = _wincred()
            return bool(adv.CredDeleteW(target, _CRED_TYPE_GENERIC, 0))
        except Exception:
            return False
    try:
        import keyring
        keyring.delete_password(target, "account")
        return True
    except Exception:
        return False


def _ask_yes_no(question: str, default: bool = True) -> bool:
    hint = "Y/n" if default else "y/N"
    raw = input(f"  {_BL}»{_R}  {question} [{hint}]: ").strip().lower()
    return default if not raw else raw in ("y", "yes", "j", "ja")


def get_credentials(auto: bool = False) -> tuple:
    """Returns (username, password, from_saved). auto: use a saved account
    without asking (unattended runs)."""
    saved = load_account()
    if auto and saved and saved[0] and saved[1]:
        log_ok(f"Using the saved account {_WH}{saved[0]}{_R}.")
        return saved[0], saved[1], True
    if saved and saved[0] and saved[1]:
        raw = input(
            f"  {_BL}»{_R}  Use saved account {_WH}{saved[0]}{_R}? "
            f"[Y/n, f = forget]: "
        ).strip().lower()
        if raw in ("", "y", "yes", "j", "ja"):
            return saved[0], saved[1], True
        if raw in ("f", "forget"):
            forget_account()
            log_ok("Saved account removed.")

    username = input(f"  {_BL}»{_R}  Username / E-mail: ").strip()
    if not username:
        sys.exit(f"{_RE}[!] No username entered.{_R}")
    password = _getpass_masked(f"  {_BL}»{_R}  Password:          ")
    if not password:
        sys.exit(f"{_RE}[!] No password entered.{_R}")
    return username, password, False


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

_HL  = "─"     # box-drawing horizontal line
_DOT = "·"     # middle dot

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


# Progress of a multi-exam run, for the overall estimate:
# total = planned questions of all exams, done = questions of finished exams
_RUN: dict = {}


def fmt_duration(seconds) -> str:
    """3725 -> '1:02:05', 95 -> '1:35'."""
    s = int(max(0, seconds or 0))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def estimate_remaining(done: int, total: int, elapsed: float):
    """Seconds left at the pace so far, or None while the pace is unknown."""
    if done <= 0 or elapsed < 3:
        return None
    if total <= done:
        return 0.0
    return (total - done) * (elapsed / done)


def update_status(hits: int, current: int, total: int, start_ts: float) -> None:
    """Gibt eine einzeilige Statusleiste aus (kein Newline — ueberschreibbar)."""
    global _status_on_screen
    _clear_status()
    elapsed = time.time() - start_ts
    et       = fmt_duration(elapsed)
    speed    = (current / (elapsed / 60)) if elapsed > 3 else 0.0
    h_col    = _GR if hits > 0 else _GY
    left     = estimate_remaining(current, total, elapsed)
    eta      = fmt_duration(left) if left is not None else "--:--"
    bar = (
        f"  {_GY}\u2502{_R}  {h_col}{_B}HITS{_R}  {_WH}{hits:<4}{_R}"
        f"  {_GY}\u2502{_R}  {_WH}{current}/{total}{_R}"
        f"  {_GY}\u2502{_R}  {_GY}{speed:.1f}/min{_R}"
        f"  {_GY}\u2502{_R}  {_GY}{et}{_R}"
        f"  {_GY}\u2502{_R}  {_BL}ETA{_R} {_WH}{eta}{_R}"
    )
    if _RUN.get("total"):
        done_all = _RUN["done"] + current
        left_all = estimate_remaining(done_all, _RUN["total"], time.time() - _RUN["start"])
        bar += (f"  {_GY}\u2502{_R}  {_BL}ALL{_R} {_WH}{done_all * 100 // max(1, _RUN['total'])}%{_R}"
                f" {_GY}ETA{_R} {_WH}{fmt_duration(left_all) if left_all is not None else '--:--'}{_R}")
    bar += f"  {_GY}\u2502{_R}"
    print(bar, end="", flush=True)
    _status_on_screen = True


def banner() -> None:
    """Print ASCII art banner with subtitle."""
    _clear_status()
    print(_BANNER)
    w = 50
    # No backslashes inside f-string expressions: that is a SyntaxError
    # before Python 3.12, and the README promises 3.10+.
    title    = "C E R T 2 B R A I N   D O W N L O A D E R"
    version  = f"v1.0  {_DOT}  cert2brain.com"
    byline   = f"by {_AUTHOR}  {_DOT}  {_REPO}"
    required = "An active Premium account is required"
    print(f"  {_GR}{title:^{w}}{_R}")
    print(f"  {_GY}{version:^{w}}{_R}")
    print(f"  {_GY}{byline:^{w}}{_R}")
    print(f"  {_YE}{required:^{w}}{_R}")
    print()


def section(title: str) -> None:
    """Farbiger Abschnitts-Trenner."""
    _clear_status()
    pad = max(0, 56 - len(title))
    print(f"\n  {_BL}\u250c\u2500 {title} {_HL * pad}\u2510{_R}\n")


def section_end() -> None:
    _clear_status()
    print(f"  {_BL}\u2514{_HL * 62}\u2518{_R}\n")


def print_config_box(mode: str, exam: str, provider: str, count: int) -> None:
    """Display exam configuration in a formatted box."""
    _clear_status()
    sep = f"  {_GY}{_HL * 63}{_R}"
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


def print_summary(saved_files: list) -> None:
    """Abschluss-Zusammenfassung."""
    _clear_status()
    sep = f"  {_GY}{_HL * 63}{_R}"
    print(f"\n{sep}")
    label = f"\u2713  Done!  {len(saved_files)} file(s) created"
    print(f"  {_GR}{label:^63}{_R}")
    print(sep)
    for p in saved_files:
        print(f"  {_GY}\u2192{_R}  {_WH}{p.name}{_R}")
        print(f"     {_GY}{str(p.resolve())}{_R}")
    print(f"{sep}\n")


def prompt_choice(heading: str, options: list) -> tuple:
    """Nummerierte Auswahl — gibt (Index, Wert) zurueck."""
    _clear_status()
    print(f"\n  {_BL}{heading}{_R}")
    print(f"  {_GY}{_HL * 57}{_R}")
    for i, opt in enumerate(options, 1):
        num_col = _GY
        opt_col = _GR if i == 1 else _WH
        print(f"  {num_col}{i:3}.{_R}  {opt_col}{opt}{_R}")
    print(f"  {_GY}{_HL * 57}{_R}")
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


# JS helper shared by all selection methods: index of the item whose text
# equals the target (whitespace/case-insensitive); only if none does, the
# first item that contains it. Exact first so "PL-300" never picks
# "PL-300 Deutsch".
_JS_PICK = r"""
    var norm = function(s){ return (s || '').replace(/\s+/g,' ').trim().toLowerCase(); };
    var pick = function(texts, target){
        var t = norm(target);
        for (var i = 0; i < texts.length; i++) if (norm(texts[i]) === t) return i;
        for (var i = 0; i < texts.length; i++) if (norm(texts[i]).indexOf(t) >= 0) return i;
        return -1;
    };
"""


def rcbo_select(page, combo_id: str, item_text: str) -> bool:
    """
    Select an item in a Telerik RadComboBox and confirm it took effect.
    Method 1: Telerik client API  ($find / Sys.Application)
    Method 2: native click on the DOM item
    Method 3: open the dropdown via JS + dispatched mouse events
    Each method only counts when the combo's input afterwards shows exactly
    the requested text; otherwise the next method is tried.
    Returns False when no method worked, so callers can stop instead of
    running the wrong exam.
    """
    def _wait_reload():
        time.sleep(1.5)   # kurze Pause; wait_for_load_state wartet den Rest
        try:
            page.wait_for_load_state("domcontentloaded", timeout=12_000)
        except Exception:
            pass

    def _current() -> str:
        try:
            return _clean(page.locator(f"#{combo_id}_Input").input_value(timeout=5000))
        except Exception:
            return ""

    def _selected_ok() -> bool:
        return _norm(_current()) == _norm(item_text)

    # ── Early exit: value already set? ────────────────────────────────────
    # Exact match only: a substring test treats the "-" placeholder as
    # "already selected" for every exam name that contains a dash.
    if _selected_ok():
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
        return True

    # ── Warte auf Telerik-Initialisierung ──────────────────────────────────
    try:
        page.wait_for_function(
            "typeof $find !== 'undefined'", timeout=8_000
        )
    except Exception:
        pass

    # ── Method 1: Telerik JS-API ────────────────────────────────────────────
    # item.select() fires SelectedIndexChanged (and the AutoPostBack), so it
    # goes first; set_selectedIndex / set_text only change client state.
    try:
        success = page.evaluate(
            "(args) => {" + _JS_PICK + """
                var combo = null;
                try {
                    combo = (typeof $find !== 'undefined') ? $find(args.id) : null;
                    if (!combo && typeof Sys !== 'undefined')
                        combo = Sys.Application.findComponent(args.id);
                } catch(e) {}

                // DOM <li> list (includes '-' placeholder at 0)
                var domItems = Array.prototype.slice.call(document.querySelectorAll(
                    '#' + args.id + '_DropDown ul.rcbList li.rcbItem'));
                var targetIdx = pick(domItems.map(function(li){ return li.textContent; }), args.txt);
                if (targetIdx < 0 || !combo) return false;
                var targetTxt = domItems[targetIdx].textContent.trim();

                try { var item = combo.findItemByText ? combo.findItemByText(targetTxt) : null;
                      if (item) { item.select(); return targetTxt; } } catch(e) {}
                try {
                    var items = combo.get_items(), texts = [];
                    for (var j = 0; j < items.get_count(); j++) texts.push(items.getItem(j).get_text());
                    var k = pick(texts, args.txt);
                    if (k >= 0) { items.getItem(k).select(); return texts[k]; }
                } catch(e) {}
                try { if (combo.set_selectedIndex) { combo.set_selectedIndex(targetIdx); return targetTxt; } } catch(e) {}
                try { if (combo.set_text) { combo.set_text(targetTxt); return targetTxt; } } catch(e) {}
                return false;
            }""",
            {"id": combo_id, "txt": item_text}
        )
        if success:
            _wait_reload()
            if _selected_ok():
                return True
    except Exception:
        pass

    # ── Methode 2: native click auf DOM-Item ─────────────────────────────
    try:
        matched = page.evaluate(
            "(args) => {" + _JS_PICK + """
                var items = document.querySelectorAll(
                    '#' + args.id + '_DropDown ul.rcbList li.rcbItem');
                var texts = Array.prototype.map.call(items, function(li){ return li.textContent; });
                var i = pick(texts, args.txt);
                if (i < 0) return null;
                items[i].click();
                return texts[i].trim();
            }""",
            {"id": combo_id, "txt": item_text}
        )
        if matched:
            _wait_reload()
            if _selected_ok():
                return True
    except Exception as exc:
        print(f"\033[91m[!] DOM click failed ({combo_id}): {exc}\033[0m")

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
            "(args) => {" + _JS_PICK + """
                var items = document.querySelectorAll(
                    '#' + args.id + '_DropDown ul.rcbList li.rcbItem');
                var texts = Array.prototype.map.call(items, function(li){ return li.textContent; });
                var i = pick(texts, args.txt);
                if (i < 0) return null;
                items[i].dispatchEvent(new MouseEvent('mousedown', {bubbles:true}));
                items[i].dispatchEvent(new MouseEvent('mouseup',   {bubbles:true}));
                items[i].dispatchEvent(new MouseEvent('click',     {bubbles:true}));
                return texts[i].trim();
            }""",
            {"id": combo_id, "txt": item_text}
        )
        if matched:
            _wait_reload()
            if _selected_ok():
                return True
    except Exception as exc:
        print(f"\033[91m[!] JS open+click failed ({combo_id}): {exc}\033[0m")

    shown = _current() or "(empty)"
    print(f"\033[91m[!] Could not select '{item_text}' in {combo_id} "
          f"(combo shows '{shown}').\033[0m")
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


def _img_hash(data: bytes) -> str:
    import hashlib
    return hashlib.sha1(data).hexdigest()


def collect_site_images(page) -> dict:
    """Images on a non-question page (logo, header, icons). Anything found
    here is site decoration, never a question image.
    Returns {"urls": set of absolute URLs, "hashes": set of SHA-1 hashes}."""
    site = {"urls": set(), "hashes": set()}
    try:
        srcs = page.evaluate(
            "() => Array.from(document.images, i => i.currentSrc || i.src)"
        )
    except Exception:
        return site
    for src in srcs or []:
        if not src or src.startswith("data:"):
            continue
        site["urls"].add(src)
        try:
            resp = page.context.request.get(src, timeout=8000)
            if resp.ok:
                site["hashes"].add(_img_hash(resp.body()))
        except Exception:
            pass
    return site


def drop_repeated_images(questions: list) -> int:
    """Remove an image that shows up in many questions: that is the page
    logo or another decoration picked up because the question had no image
    of its own. A real exhibit is shared by a few questions at most.
    Returns how many questions lost their image."""
    counts = {}
    for q in questions:
        if q.get("image_bytes"):
            h = _img_hash(q["image_bytes"])
            counts[h] = counts.get(h, 0) + 1
    limit = max(3, len(questions) // 10 + 1)     # >= 3 and more than 10 %
    bad = {h for h, n in counts.items() if n >= limit}
    dropped = 0
    for q in questions:
        if q.get("image_bytes") and _img_hash(q["image_bytes"]) in bad:
            q["image_bytes"] = None
            dropped += 1
    return dropped


# ---------------------------------------------------------------------------
# Fast page access
# ---------------------------------------------------------------------------
# Everything the loop needs from a question page is read in ONE browser call,
# and instead of fixed sleeps the loop waits until the page has actually
# changed (new document loaded, or the answer feedback / next question shown
# in place). A question then costs about two server round trips (Check, Next)
# instead of 2.8 s of sleeps plus ~40 separate browser calls.

# Answer inputs, first selector that finds any wins (same order as before)
_JS_INPUTS = r"""
    var findInputs = function(){
        var sels = ["input[name='SingleChoice']", "input[name='MultipleChoice']",
                    "input[type='radio']", "input[type='checkbox']"];
        for (var k = 0; k < sels.length; k++) {
            var found = document.querySelectorAll(sels[k]);
            if (found.length) return Array.prototype.slice.call(found);
        }
        return [];
    };
"""

# Fingerprint of everything that changes when Check or Next takes effect
_JS_SNAP = r"""
    var snap = function(){
        var parts = [];
        ['lblFrageFortschritt', 'lblFrage', 'lblOutput'].forEach(function(id){
            var el = document.getElementById(id);
            parts.push(el ? el.textContent : '');
        });
        for (var i = 1; i <= 8; i++) {
            var l = document.getElementById('lblA' + i);
            if (!l) break;
            var cs = window.getComputedStyle(l);
            parts.push(cs.color + '|' + cs.backgroundColor + '|' + l.className);
        }
        return parts.join('\u0001');
    };
"""

_JS_MARK = "() => {" + _JS_SNAP + """
    window.__c2bMark = 1;
    window.__c2bSnap = snap();
}"""

# True once a new document has fully loaded, or the current one changed in place
_JS_CHANGED = "() => {" + _JS_SNAP + """
    if (window.__c2bMark !== 1) return document.readyState === 'complete';
    return snap() !== window.__c2bSnap;
}"""

_IMG_SELECTORS = [
    "#imgZeichnung",               # primary cert2brain exam image ID
    "#pnlFrage img", "#divFrage img", "#pnlQuestion img",
    "#imgFrage", "#imgQuestion",
    "img[id*='Frage']", "img[id*='Question']", "img[id*='frage']",
    "img[id*='Zeichnung']",        # secondary drawing image
    "#tdFrage img", ".question-image img",
    "table#tblFrage img", "#tblFrage img",
]

_JS_READ_QUESTION = "(args) => {" + _JS_INPUTS + r"""
    var clean = function(s){ return (s || '').replace(/ /g, ' ').trim(); };
    var text  = function(el){ return el ? clean(el.innerText || el.textContent) : ''; };
    var byId  = function(id){ return document.getElementById(id); };

    // question text (innerText keeps <br> line breaks)
    var q = text(byId('lblFrage'));
    if (q.length < 5) {
        var qs = ["span[id*='Frage']", "span[id*='Question']", "div[id*='pnlFrage']", "h2", "h3"];
        outer: for (var s = 0; s < qs.length; s++) {
            var els = document.querySelectorAll(qs[s]);
            for (var e = 0; e < els.length; e++) {
                var t = text(els[e]);
                if (t.length > 15) { q = t; break outer; }
            }
        }
    }

    var inputs = findInputs();
    var answers = inputs.map(function(inp, i){
        var t = text(byId('lblA' + (i + 1)));
        if (!t) {
            var td = inp.closest('td');
            t = text(td && td.nextElementSibling) || text(inp.parentElement) || clean(inp.value);
        }
        return t;
    });

    // image candidates, best first; site images (logo ...) never count
    var site = args.site || [];
    var seen = {}, images = [];
    var add = function(src){
        if (!src || src.indexOf('data:image/gif') === 0 || seen[src] || site.indexOf(src) >= 0) return;
        seen[src] = 1; images.push(src);
    };
    args.sels.forEach(function(sel){
        document.querySelectorAll(sel).forEach(function(img){ add(img.currentSrc || img.src); });
    });
    // then the largest meaningful image on the page (also covers "td img")
    var skip = ['logo','ico_','arrow','sprite','c2b-metro','nav','button','btn','webresource','favicon'];
    var scan = [];
    document.querySelectorAll('img').forEach(function(img){
        var src = img.currentSrc || img.src || '';
        var low = src.toLowerCase();
        if (!src || skip.some(function(w){ return low.indexOf(w) >= 0; })) return;
        var w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
        if (w < 80 || h < 50) return;
        scan.push([w * h, src]);
    });
    scan.sort(function(a, b){ return b[0] - a[0]; });
    scan.forEach(function(p){ add(p[1]); });

    return {
        question: q,
        answers:  answers,
        types:    inputs.map(function(i){ return i.type; }),
        progress: text(byId('lblFrageFortschritt')),
        images:   images
    };
}"""

_JS_CLICK_ANSWER = "(i) => {" + _JS_INPUTS + """
    var el = findInputs()[i];
    if (!el) return false;
    el.click();
    return true;
}"""

_JS_QUESTION_READY = """() => !!document.querySelector(
    "#lblFrage, input[name='SingleChoice'], input[name='MultipleChoice']")"""

# Third-party requests that only slow page loads down
_BLOCK_PATTERNS = [
    "**/*google-analytics.com/**", "**/*googletagmanager.com/**",
    "**/*doubleclick.net/**", "**/*googlesyndication.com/**",
    "**/*facebook.net/**", "**/*facebook.com/tr*", "**/*hotjar.com/**",
    "**/*clarity.ms/**", "**/*bing.com/bat*",
]


def block_trackers(context) -> None:
    for pattern in _BLOCK_PATTERNS:
        try:
            context.route(pattern, lambda route: route.abort())
        except Exception:
            pass


def mark_page(page) -> None:
    """Remember the current page state; call right before clicking."""
    try:
        page.evaluate(_JS_MARK)
    except Exception:
        pass


def wait_page_changed(page, timeout_s: float) -> bool:
    """Wait until the page navigated and finished loading, or changed in
    place, since mark_page(). Polls every 50 ms; survives navigations."""
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            if page.evaluate(_JS_CHANGED):
                return True
        except Exception:
            pass                 # context destroyed mid-navigation: retry
        time.sleep(0.05)
    return False


def wait_until(page, js: str, timeout_s: float) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            if page.evaluate(js):
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def read_question(page, site_images: dict | None = None) -> dict:
    """question, answers, input types, progress text and image candidates."""
    site = sorted((site_images or {}).get("urls", set()))
    return page.evaluate(_JS_READ_QUESTION, {"sels": _IMG_SELECTORS, "site": site})


def click_answer(page, index: int) -> bool:
    try:
        if page.evaluate(_JS_CLICK_ANSWER, index):
            return True
    except Exception:
        pass
    # fallback: a real mouse click through Playwright
    for sel in ("input[name='SingleChoice']", "input[name='MultipleChoice']",
                "input[type='radio']", "input[type='checkbox']"):
        try:
            loc = page.locator(sel)
            if loc.count() > index:
                loc.nth(index).click(force=True, timeout=3000)
                return True
        except Exception:
            continue
    return False


def fetch_question_image(page, srcs: list, site_images: dict | None = None,
                         cache: dict | None = None) -> bytes | None:
    """First candidate that is a real image (> 500 bytes, not a site image).
    Downloads are cached per URL, so an exhibit shared by several questions
    is fetched once."""
    import base64
    skip_hashes = (site_images or {}).get("hashes", set())
    cache = {} if cache is None else cache
    for src in srcs:
        if src.startswith("data:image/"):
            try:
                data = base64.b64decode(src.split(",", 1)[1])
            except Exception:
                continue
        elif src.startswith("data:"):
            continue
        else:
            src = urllib.parse.urljoin(page.url, src)
            if src not in cache:
                data = None
                try:
                    resp = page.context.request.get(src, timeout=8000)
                    if resp.ok:
                        data = resp.body()
                except Exception:
                    pass
                cache[src] = data
            data = cache[src]
        if data and len(data) > 500 and _img_hash(data) not in skip_hashes:
            return data
    return None


def parse_progress(text: str):
    """'12 of 141' (or German '12 von 141') -> (12, 141), else None."""
    m = re.search(r"(\d+)\s*(?:of|von|/)\s*(\d+)", text or "", re.I)
    return (int(m.group(1)), int(m.group(2))) if m else None


def scrape_correct(page, answer_texts: list) -> tuple:
    """
    Reads the correct answers after the 'Check' click.
    Returns (correct_indices, explanation): 0-based positions in
    answer_texts, plus the #lblOutput text (shown on the page, but never used
    to decide which answer is correct: matching answers against free text
    marked every answer whose words appeared in the explanation).
    Strategy 1: colour of the #lblA1-#lblA8 spans (green = correct)
    Strategy 2: CSS-class fallback, exact text match only
    """
    n = len(answer_texts)

    explanation = ""
    try:
        out_el = page.locator("#lblOutput")
        if out_el.count() > 0:
            explanation = _clean(out_el.text_content())
    except Exception:
        pass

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
                    if (isGreen) correct.push(i - 1);   // lblA1 = answer 0
                }
                return correct;
            }
        """)
        if result:
            return sorted(i for i in set(result) if 0 <= i < n), explanation
    except Exception:
        pass

    # --- Strategie 2: CSS-Klassen Fallback (enge Auswahl) ---
    # Only an exact text match counts, so "Yes" never marks "Yes, but ...".
    CORRECT_SELECTORS = [
        ".correct", ".correct-answer", ".rightAnswer",
        "span[id*='Correct']", "label.correct",
    ]
    wanted = set()
    for sel in CORRECT_SELECTORS:
        try:
            for el in page.locator(sel).all():
                txt = _norm(_clean(el.text_content()))
                if txt:
                    wanted.add(txt)
        except Exception:
            continue
    return [i for i, a in enumerate(answer_texts) if _norm(a) in wanted], explanation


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
                # title attribute corrupting simple tag-strip regex).
                # Take the whole parameter value: codes come in many shapes
                # (AZ-104, SY0-701, 220-1101, SAA-C03, CISSP ...).
                code_m = re.search(r'Exam=([^&"\'<>\s]+)', cells[1], re.I)
                # Allow thousands separators: "1.024", "1,024", "1 024"
                count = re.sub(r"[.,'\s ]", "", _strip(cells[3]))
                if code_m and count.isdigit():
                    code = urllib.parse.unquote_plus(code_m.group(1)).strip()
                    if code:
                        counts[code.upper()] = int(count)
        return counts
    except Exception as exc:
        print(f"\033[91m[!] Products.aspx parse error: {exc}\033[0m")
        return {}


def lookup_question_count(exam_name: str, counts: dict) -> int:
    """Find the question count for an exam name like 'SY0-701 CompTIA ...'.
    Matches any known code as a whole token (not inside a longer code, so
    'AZ-104' does not match 'AZ-1040'); longest code wins.
    """
    for code in sorted(counts, key=len, reverse=True):
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])",
                     exam_name, re.I):
            return counts[code]
    return 0


# ---------------------------------------------------------------------------
# HTML export  —  one self-contained study page per exam
# ---------------------------------------------------------------------------
# Everything (styles, script, images as data URIs) lives in the one file, so
# it opens offline and can be shared as is. Without JavaScript it is a plain
# readable page with the answers shown; with it there is a quiz mode, search,
# filters, a question navigator, marks and keyboard shortcuts. Printing it
# (Ctrl+P) gives a clean answer sheet, which replaces the old PDF output.

LETTERS = "ABCDEFGH"

_HTML_CSS = r"""
/* ── Tokens ─────────────────────────────────────────────────────────── */
:root{
  --bg:#f4f5f7; --surface:#ffffff; --surface-2:#eff1f4; --surface-3:#e6e9ee;
  --border:#e1e4e9; --border-strong:#c9ced6;
  --text:#14171c; --text-2:#545e6b; --text-3:#87909c;
  --accent:#1f5fd6; --accent-ink:#ffffff; --accent-soft:#e8effc; --accent-line:#b8cdf5;
  --ok:#17824a; --ok-soft:#e6f4ec; --ok-line:#a3d9b9;
  --bad:#c23b31; --bad-soft:#fcecea; --bad-line:#efb5b0;
  --warn:#8f5d00; --warn-soft:#fdf3de; --warn-line:#ecd29b;
  --star:#d99600;
  --shadow-1:0 1px 2px rgba(16,24,40,.05),0 1px 3px rgba(16,24,40,.04);
  --shadow-2:0 2px 6px rgba(16,24,40,.06),0 10px 28px rgba(16,24,40,.07);
  --shadow-3:0 24px 64px rgba(10,14,22,.28);
  --r-xs:6px; --r-sm:9px; --r:12px; --r-lg:16px; --r-pill:999px;
  --s1:4px; --s2:8px; --s3:12px; --s4:16px; --s5:24px; --s6:32px; --s7:48px;
  --ease:cubic-bezier(.2,.8,.2,1); --ease-in:cubic-bezier(.4,0,1,1);
  --t1:120ms; --t2:200ms; --t3:320ms;
  --font:"Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
  --font-display:"Segoe UI Variable Display","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
  --tb-h:112px;
  color-scheme:light;
}
@media (prefers-color-scheme:dark){
  :root:not([data-theme="light"]){
    --bg:#0e1014; --surface:#161920; --surface-2:#1d2129; --surface-3:#262b35;
    --border:#272c36; --border-strong:#39404d;
    --text:#e9ecf1; --text-2:#a2abb8; --text-3:#717a88;
    --accent:#6c9fff; --accent-ink:#0b1020; --accent-soft:rgba(108,159,255,.13); --accent-line:rgba(108,159,255,.45);
    --ok:#4fc887; --ok-soft:rgba(79,200,135,.12); --ok-line:rgba(79,200,135,.42);
    --bad:#ff7d72; --bad-soft:rgba(255,125,114,.12); --bad-line:rgba(255,125,114,.42);
    --warn:#f0b54d; --warn-soft:rgba(240,181,77,.11); --warn-line:rgba(240,181,77,.38);
    --star:#ffc23d;
    --shadow-1:0 1px 2px rgba(0,0,0,.3); --shadow-2:0 2px 8px rgba(0,0,0,.35),0 12px 32px rgba(0,0,0,.3);
    color-scheme:dark;
  }
}
:root[data-theme="dark"]{
  --bg:#0e1014; --surface:#161920; --surface-2:#1d2129; --surface-3:#262b35;
  --border:#272c36; --border-strong:#39404d;
  --text:#e9ecf1; --text-2:#a2abb8; --text-3:#717a88;
  --accent:#6c9fff; --accent-ink:#0b1020; --accent-soft:rgba(108,159,255,.13); --accent-line:rgba(108,159,255,.45);
  --ok:#4fc887; --ok-soft:rgba(79,200,135,.12); --ok-line:rgba(79,200,135,.42);
  --bad:#ff7d72; --bad-soft:rgba(255,125,114,.12); --bad-line:rgba(255,125,114,.42);
  --warn:#f0b54d; --warn-soft:rgba(240,181,77,.11); --warn-line:rgba(240,181,77,.38);
  --star:#ffc23d;
  --shadow-1:0 1px 2px rgba(0,0,0,.3); --shadow-2:0 2px 8px rgba(0,0,0,.35),0 12px 32px rgba(0,0,0,.3);
  color-scheme:dark;
}

/* ── Base ───────────────────────────────────────────────────────────── */
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 var(--font);
  font-feature-settings:"tnum" 0;-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
button,input{font:inherit;color:inherit}
button{cursor:pointer}
a{color:var(--accent)}
svg{display:block}
.icon{width:18px;height:18px;flex:none;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:var(--r-xs)}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.wrap{max-width:1200px;margin:0 auto;padding:0 var(--s5)}

/* ── Header ─────────────────────────────────────────────────────────── */
.hero{padding-block:var(--s7) var(--s5)}
.eyebrow{display:flex;flex-wrap:wrap;row-gap:4px;gap:var(--s2);align-items:center;color:var(--text-2);font-size:13px;font-weight:600;letter-spacing:.02em}
.eyebrow .dot{width:4px;height:4px;border-radius:50%;background:var(--text-3)}
.eyebrow .back{color:var(--accent);text-decoration:none;white-space:nowrap}
.eyebrow .back:hover{text-decoration:underline}
.hero h1{font:650 clamp(26px,3.4vw,36px)/1.15 var(--font-display);letter-spacing:-.02em;margin:var(--s2) 0 var(--s4)}
.stats{display:flex;flex-wrap:wrap;gap:var(--s2)}
.stat{display:inline-flex;align-items:baseline;gap:6px;padding:6px 12px;border:1px solid var(--border);
  border-radius:var(--r-pill);background:var(--surface);font-size:13px;color:var(--text-2);box-shadow:var(--shadow-1)}
.stat b{color:var(--text);font-weight:650;font-variant-numeric:tabular-nums}
.stat.is-warn{border-color:var(--warn-line);background:var(--warn-soft);color:var(--warn)}
.stat.is-warn b{color:var(--warn)}

/* ── Toolbar ────────────────────────────────────────────────────────── */
.toolbar{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--bg) 86%,transparent);
  -webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px);
  border-bottom:1px solid var(--border)}
.tb-row{display:flex;align-items:center;gap:var(--s3);padding-top:var(--s3)}
.tb-row + .tb-row{padding:var(--s2) 0 var(--s3)}
.search{position:relative;flex:1;max-width:420px}
.search .icon{position:absolute;left:12px;top:50%;transform:translateY(-50%);color:var(--text-3);pointer-events:none}
.search input{width:100%;height:38px;padding:0 64px 0 38px;border:1px solid var(--border);border-radius:var(--r-sm);
  background:var(--surface);box-shadow:var(--shadow-1);transition:border-color var(--t1),box-shadow var(--t1)}
.search input::placeholder{color:var(--text-3)}
.search input:focus{outline:none;border-color:var(--accent-line);box-shadow:0 0 0 4px var(--accent-soft)}
.search kbd{position:absolute;right:10px;top:50%;transform:translateY(-50%)}
kbd{display:inline-grid;place-items:center;min-width:22px;height:22px;padding:0 6px;border:1px solid var(--border);
  border-bottom-width:2px;border-radius:6px;background:var(--surface-2);color:var(--text-2);font:600 11.5px/1 var(--font)}
.seg{position:relative;display:inline-grid;grid-template-columns:1fr 1fr;padding:3px;border-radius:var(--r-sm);
  background:var(--surface-3);flex:none}
.seg button{position:relative;z-index:1;height:32px;padding:0 18px;border:0;background:none;border-radius:7px;
  font-weight:600;font-size:13.5px;color:var(--text-2);transition:color var(--t2) var(--ease)}
.seg button[aria-selected="true"]{color:var(--text)}
.seg-thumb{position:absolute;top:3px;bottom:3px;left:3px;width:calc(50% - 3px);border-radius:7px;background:var(--surface);
  box-shadow:var(--shadow-1)}
.ready .seg-thumb{transition:transform var(--t3) var(--ease)}
[data-mode="quiz"] .seg-thumb{transform:translateX(100%)}
.spacer{flex:1}
.score{display:none;align-items:center;gap:var(--s3);font-size:13px;color:var(--text-2);font-variant-numeric:tabular-nums;white-space:nowrap}
[data-mode="quiz"] .score{display:flex}
.score .pill{display:inline-flex;align-items:center;gap:5px}
.score .pill i{width:8px;height:8px;border-radius:50%;display:inline-block}
.score .ok i{background:var(--ok)} .score .bad i{background:var(--bad)} .score .left i{background:var(--border-strong)}
.icon-btn{display:inline-grid;place-items:center;width:38px;height:38px;flex:none;border:1px solid var(--border);
  border-radius:var(--r-sm);background:var(--surface);color:var(--text-2);box-shadow:var(--shadow-1);
  transition:color var(--t1),border-color var(--t1),background var(--t1)}
.icon-btn:hover{color:var(--text);border-color:var(--border-strong)}
.nav-toggle{display:none}
.chips{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;flex:1;padding:2px}
.chips::-webkit-scrollbar{display:none}
.chip{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 12px;flex:none;border:1px solid var(--border);
  border-radius:var(--r-pill);background:var(--surface);font-size:13px;font-weight:550;color:var(--text-2);
  transition:background var(--t1),border-color var(--t1),color var(--t1)}
.chip:hover{border-color:var(--border-strong);color:var(--text)}
.chip[aria-pressed="true"]{background:var(--text);border-color:var(--text);color:var(--bg)}
.chip .n{font-variant-numeric:tabular-nums;opacity:.65;font-weight:600}
.chip.quiz-only{display:none}
[data-mode="quiz"] .chip.quiz-only{display:inline-flex}
.chip[hidden]{display:none!important}
.showing{font-size:12.5px;color:var(--text-3);white-space:nowrap;font-variant-numeric:tabular-nums}
.btn-ghost{height:30px;padding:0 10px;border:0;border-radius:var(--r-xs);background:none;color:var(--text-2);font-size:13px;font-weight:600;display:none}
.btn-ghost:hover{background:var(--surface-3);color:var(--text)}
[data-mode="quiz"] .btn-ghost.reset{display:inline-block}
.progress{position:absolute;left:0;right:0;bottom:-1px;height:2px;background:transparent;overflow:hidden;display:none}
[data-mode="quiz"] .progress{display:block}
.progress span{display:block;height:100%;width:0;background:var(--accent);transition:width var(--t3) var(--ease)}

/* ── Layout ─────────────────────────────────────────────────────────── */
.layout{display:grid;grid-template-columns:248px minmax(0,1fr);gap:var(--s6);align-items:start;padding-block:var(--s5) var(--s7)}
.sidenav{position:sticky;top:calc(var(--tb-h) + var(--s5));max-height:calc(100vh - var(--tb-h) - var(--s6));display:flex;flex-direction:column;
  border:1px solid var(--border);border-radius:var(--r-lg);background:var(--surface);box-shadow:var(--shadow-1);overflow:hidden}
.nav-head{display:flex;justify-content:space-between;align-items:center;padding:var(--s3) var(--s4);border-bottom:1px solid var(--border);
  font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--text-3)}
.nav-grid{display:grid;grid-template-columns:repeat(6,1fr);gap:5px;padding:var(--s3);overflow:auto;overscroll-behavior:contain;
  scrollbar-width:thin;scrollbar-color:var(--border-strong) transparent}
.nav-grid a{position:relative;display:grid;place-items:center;height:30px;border-radius:7px;background:var(--surface-2);
  color:var(--text-2);font-size:12px;font-weight:600;text-decoration:none;font-variant-numeric:tabular-nums;
  transition:background var(--t2) var(--ease),color var(--t2) var(--ease),opacity var(--t2),box-shadow var(--t1)}
.nav-grid a:hover{background:var(--surface-3);color:var(--text)}
.nav-grid a.is-right{background:var(--ok-soft);color:var(--ok)}
.nav-grid a.is-wrong{background:var(--bad-soft);color:var(--bad)}
.nav-grid a.is-noans{color:var(--warn)}
.nav-grid a.is-marked::after{content:"";position:absolute;top:3px;right:3px;width:6px;height:6px;border-radius:50%;background:var(--star)}
.nav-grid a.is-current{box-shadow:inset 0 0 0 2px var(--accent);color:var(--text)}
.nav-grid a.is-filtered{opacity:.28}
.legend{display:flex;flex-wrap:wrap;gap:6px 12px;padding:var(--s3) var(--s4);border-top:1px solid var(--border);font-size:11.5px;color:var(--text-3)}
.legend span{display:inline-flex;align-items:center;gap:5px}
.legend i{width:8px;height:8px;border-radius:2px;display:inline-block}
.legend .l-ok{background:var(--ok)} .legend .l-bad{background:var(--bad)} .legend .l-star{background:var(--star);border-radius:50%}
.legend .l-warn{background:var(--warn)}
.legend .quiz-only{display:none}
[data-mode="quiz"] .legend .quiz-only{display:inline-flex}
.scrim{display:none}

/* ── Cards ──────────────────────────────────────────────────────────── */
.questions{display:flex;flex-direction:column;gap:var(--s4);max-width:840px}
.card{position:relative;padding:var(--s5);border:1px solid var(--border);border-radius:var(--r-lg);background:var(--surface);
  box-shadow:var(--shadow-1);scroll-margin-top:calc(var(--tb-h) + var(--s4));content-visibility:auto;contain-intrinsic-size:auto 420px;
  transition:border-color var(--t2),box-shadow var(--t2)}
.card[hidden]{display:none}
.card.is-current{border-color:var(--border-strong);box-shadow:var(--shadow-2)}
.js .card.enter{animation:cardIn var(--t3) var(--ease) both}
@keyframes cardIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.card-head{display:flex;align-items:center;gap:var(--s2);margin-bottom:var(--s3);min-height:30px}
.q-num{font-size:12.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--text-3);font-variant-numeric:tabular-nums}
.tag{display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:var(--r-pill);background:var(--surface-2);
  color:var(--text-2);font-size:11.5px;font-weight:600}
.tag.multi{background:var(--accent-soft);color:var(--accent)}
.result{margin-left:auto;display:none;align-items:center;gap:5px;height:24px;padding:0 10px;border-radius:var(--r-pill);
  font-size:12px;font-weight:700;animation:pop var(--t3) var(--ease) both}
.result::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.card[data-result="right"] .result{display:inline-flex;background:var(--ok-soft);color:var(--ok)}
.card[data-result="right"] .result::after{content:"Correct"}
.card[data-result="wrong"] .result{display:inline-flex;background:var(--bad-soft);color:var(--bad)}
.card[data-result="wrong"] .result::after{content:"Wrong"}
@keyframes pop{from{opacity:0;transform:scale(.85)}to{opacity:1;transform:none}}
.mark-btn{margin-left:auto;display:grid;place-items:center;width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--text-3);
  transition:color var(--t1),background var(--t1),transform var(--t2) var(--ease)}
.card[data-result] .mark-btn{margin-left:0}
.mark-btn:hover{background:var(--surface-2);color:var(--text-2)}
.mark-btn[aria-pressed="true"]{color:var(--star)}
.mark-btn[aria-pressed="true"] .icon{fill:currentColor}
.mark-btn:active{transform:scale(.88)}
.q-text{margin:0 0 var(--s4);font-size:16.5px;line-height:1.6;overflow-wrap:anywhere;letter-spacing:-.003em}
.q-text p{margin:0;white-space:pre-wrap}
.q-text p + p{margin-top:.55em}
.exhibit{margin:0 0 var(--s4);border:1px solid var(--border);border-radius:var(--r);background:var(--surface-2);overflow:hidden}
.exhibit button{display:block;width:100%;padding:0;border:0;background:none;cursor:zoom-in}
.exhibit img{display:block;max-width:100%;max-height:520px;margin:0 auto;object-fit:contain}
.exhibit figcaption{display:flex;justify-content:space-between;align-items:center;padding:6px 12px;border-top:1px solid var(--border);
  font-size:12px;color:var(--text-3);background:var(--surface)}
.answers{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.ans{display:flex;align-items:flex-start;gap:var(--s3);padding:11px 14px;border:1px solid var(--border);border-radius:var(--r);
  background:var(--surface);transition:background var(--t2) var(--ease),border-color var(--t2) var(--ease),box-shadow var(--t1),transform var(--t1)}
.letter{flex:none;display:grid;place-items:center;width:26px;height:26px;border-radius:50%;background:var(--surface-2);
  color:var(--text-2);font-size:12.5px;font-weight:700;transition:background var(--t2) var(--ease),color var(--t2) var(--ease),transform var(--t2) var(--ease)}
.ans-text{flex:1;min-width:0;padding-top:2px;white-space:pre-wrap;overflow-wrap:anywhere}
.ans-state{flex:none;align-self:center;display:inline-flex;align-items:center;gap:4px;font-size:12px;font-weight:700;
  opacity:0;transform:translateX(-4px);transition:opacity var(--t2) var(--ease),transform var(--t2) var(--ease)}
.ans-state .icon{width:15px;height:15px;stroke-width:2.4}
.ans-state .i-x{display:none}
/* answer revealed */
.revealed .ans.is-correct{background:var(--ok-soft);border-color:var(--ok-line)}
.revealed .ans.is-correct .letter{background:var(--ok);color:#fff}
.revealed .ans.is-correct .ans-state{opacity:1;transform:none;color:var(--ok)}
.revealed .ans.is-correct .ans-state::after{content:"Correct"}
.revealed .ans.is-wrong-pick{background:var(--bad-soft);border-color:var(--bad-line)}
.revealed .ans.is-wrong-pick .letter{background:var(--bad);color:#fff}
.revealed .ans.is-wrong-pick .ans-state{opacity:1;transform:none;color:var(--bad)}
.revealed .ans.is-wrong-pick .ans-state::after{content:"Your pick"}
.revealed .ans.is-wrong-pick .i-check{display:none}
.revealed .ans.is-wrong-pick .i-x{display:block}
.revealed .ans.is-correct.is-picked .ans-state::after{content:"Your pick"}
.card.just-revealed .ans.is-correct .letter,.card.just-revealed .ans.is-wrong-pick .letter{animation:pop var(--t3) var(--ease) both}
/* quiz, not answered yet */
[data-mode="quiz"] .card.quizzable:not(.revealed) .ans{cursor:pointer;user-select:none}
[data-mode="quiz"] .card.quizzable:not(.revealed) .ans:hover{border-color:var(--border-strong);background:var(--surface-2)}
[data-mode="quiz"] .card.quizzable:not(.revealed) .ans:active{transform:scale(.995)}
.ans.is-picked{border-color:var(--accent-line);box-shadow:0 0 0 3px var(--accent-soft)}
.ans.is-picked .letter{background:var(--accent);color:var(--accent-ink)}
.revealed .ans.is-picked{box-shadow:none}
.notice{display:flex;gap:var(--s2);align-items:flex-start;margin-top:var(--s3);padding:10px 14px;border:1px solid var(--warn-line);
  border-radius:var(--r);background:var(--warn-soft);color:var(--warn);font-size:13.5px}
.feedback{margin-top:var(--s3);padding:12px 14px;border-left:3px solid var(--border-strong);border-radius:0 var(--r-sm) var(--r-sm) 0;
  background:var(--surface-2);font-size:14px;color:var(--text-2)}
.feedback b{display:block;margin-bottom:2px;font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--text-3)}
.feedback p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.card-foot{display:flex;align-items:center;gap:var(--s3);margin-top:var(--s4);padding-top:var(--s3);border-top:1px dashed var(--border);
  font-size:13px;color:var(--text-2)}
.card-foot:empty{display:none}
.key b{color:var(--ok);font-weight:700;letter-spacing:.04em}
[data-mode="quiz"] .card:not(.revealed) .key{visibility:hidden}
.hint{display:none;color:var(--text-3)}
[data-mode="quiz"] .card.quizzable:not(.revealed) .hint{display:inline}
.retry{display:none;margin-left:auto;height:28px;padding:0 10px;border:1px solid var(--border);border-radius:var(--r-xs);background:var(--surface);
  font-size:12.5px;font-weight:600;color:var(--text-2)}
.retry:hover{border-color:var(--border-strong);color:var(--text)}
[data-mode="quiz"] .card.revealed.quizzable .retry{display:inline-flex;align-items:center;gap:6px}
.empty{display:none;padding:var(--s7) var(--s5);border:1px dashed var(--border-strong);border-radius:var(--r-lg);text-align:center;color:var(--text-2)}
.empty.show{display:block}
.empty b{display:block;color:var(--text);font-size:16px;margin-bottom:4px}

/* ── Drag and drop ──────────────────────────────────────────────────── */
.dd{display:grid;grid-template-columns:minmax(0,.95fr) minmax(0,1.25fr);gap:var(--s4);align-items:start}
.dd-h{margin:0 0 var(--s2);font-size:11.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--text-3)}
.dd-pool{display:flex;flex-direction:column;gap:8px;padding:var(--s3);border:1px solid transparent;border-radius:var(--r);background:var(--surface-2);
  transition:border-color var(--t1),background var(--t1)}
.dd-pool.drop-hover{border-color:var(--accent-line);background:var(--accent-soft)}
.tile{display:flex;align-items:flex-start;gap:10px;width:100%;padding:9px 12px;border:1px solid var(--border);border-radius:var(--r-sm);
  background:var(--surface);color:var(--text);font-size:14px;line-height:1.45;text-align:left;user-select:none;
  transition:border-color var(--t1),box-shadow var(--t1),transform var(--t2) var(--ease),opacity var(--t2)}
.tile-k{flex:none;display:grid;place-items:center;min-width:20px;height:20px;padding:0 5px;margin-top:1px;border-radius:5px;
  background:var(--surface-2);color:var(--text-3);font-size:11px;font-weight:700;font-variant-numeric:tabular-nums}
.tile-t{min-width:0;overflow-wrap:anywhere}
.dd-open .tile{cursor:grab;box-shadow:var(--shadow-1)}
.dd-open .tile:hover{border-color:var(--accent-line);transform:translateY(-1px);box-shadow:var(--shadow-2)}
.dd-open .tile:active{cursor:grabbing}
.tile.dragging,.slot.dragging{opacity:.4}
.tile.is-used{opacity:.4;box-shadow:none!important;transform:none!important;cursor:default!important}
.tile.is-used .tile-t{text-decoration:line-through;text-decoration-color:var(--text-3)}
.dd-rows{display:flex;flex-direction:column;gap:14px}
.dd-row{display:flex;flex-direction:column;gap:6px}
.dd-req{font-size:14px;font-weight:600;line-height:1.45;color:var(--text)}
.dd-slots{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px;counter-reset:step}
.slot{position:relative;display:block;min-height:44px;padding:10px 36px 10px 12px;border:1.5px dashed var(--border-strong);border-radius:var(--r-sm);
  font-size:14px;line-height:1.45;color:var(--text);transition:border-color var(--t2) var(--ease),background var(--t2) var(--ease),box-shadow var(--t1)}
.dd-slots .slot{padding-left:46px;counter-increment:step}
.dd-slots .slot::before{content:counter(step);position:absolute;left:10px;top:9px;display:grid;place-items:center;width:24px;height:24px;border-radius:50%;
  background:var(--surface-3);color:var(--text-2);font-size:12px;font-weight:700;transition:background var(--t2),color var(--t2)}
.slot-v{display:block;overflow-wrap:anywhere}
.slot:not(.filled) .slot-v::before{content:attr(data-ph);color:var(--text-3)}
.slot:not(.filled) .slot-v{min-height:1.45em}
.dd-open .slot{cursor:pointer}
.dd-open .slot:hover{border-color:var(--accent-line)}
.slot.filled{border-style:solid;border-color:var(--border);background:var(--surface)}
.dd-open .slot.filled{cursor:grab;box-shadow:var(--shadow-1)}
.slot.is-active{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)!important}
.slot.drop-hover{border-style:solid;border-color:var(--accent);background:var(--accent-soft)}
.slot.is-ok{border-color:var(--ok-line);background:var(--ok-soft)}
.slot.is-bad{border-color:var(--bad-line);background:var(--bad-soft)}
.dd-slots .slot.is-ok::before{background:var(--ok);color:#fff}
.dd-slots .slot.is-bad::before{background:var(--bad);color:#fff}
.slot.is-ok::after,.slot.is-bad::after{position:absolute;right:12px;top:10px;font-size:14px;font-weight:800;line-height:1.45}
.slot.is-ok::after{content:"\2713";color:var(--ok)}
.slot.is-bad::after{content:"\2715";color:var(--bad)}
.slot-key{display:block;margin-top:6px;padding-top:6px;border-top:1px dashed var(--bad-line);color:var(--ok);font-size:13px;font-weight:600}
.slot-key:empty{display:none}
.slot-key::before{content:"Correct: ";color:var(--text-3)}
.slot.pop{animation:pop var(--t3) var(--ease) both}
.dd-foot{flex-wrap:wrap}
.dd-actions{margin-left:auto;display:inline-flex;align-items:center;gap:8px}
.dd-foot .retry{margin-left:0}
.orig{height:28px;padding:0 10px;border:0;border-radius:var(--r-xs);background:none;color:var(--text-3);font-size:12.5px;font-weight:600}
.orig:hover{background:var(--surface-2);color:var(--text-2)}
.dd-check{display:none;height:30px;padding:0 16px;border:0;border-radius:var(--r-xs);background:var(--accent);color:var(--accent-ink);
  font-size:13px;font-weight:650;transition:opacity var(--t1),transform var(--t1)}
[data-mode="quiz"] .card.dd-open .dd-check{display:inline-block}
.dd-check:disabled{opacity:.4;cursor:default}
.dd-check:not(:disabled):active{transform:scale(.97)}
.tag.dd-tag{background:var(--accent-soft);color:var(--accent)}
@media (max-width:760px){.dd{grid-template-columns:minmax(0,1fr)}}

/* ── Lightbox ───────────────────────────────────────────────────────── */
.lightbox{position:fixed;inset:0;z-index:50;display:grid;place-items:center;padding:var(--s6);background:rgba(8,10,14,.78);
  opacity:0;pointer-events:none;transition:opacity var(--t2) var(--ease);cursor:zoom-out}
.lightbox.open{opacity:1;pointer-events:auto}
.lightbox img{max-width:min(1400px,100%);max-height:100%;border-radius:var(--r);background:#fff;box-shadow:var(--shadow-3);
  transform:scale(.96);transition:transform var(--t3) var(--ease)}
.lightbox.open img{transform:none}
.lightbox .icon-btn{position:absolute;top:var(--s4);right:var(--s4);background:rgba(20,22,28,.7);border-color:rgba(255,255,255,.15);color:#fff}

/* ── Footer ─────────────────────────────────────────────────────────── */
.foot{padding-block:0 var(--s7);color:var(--text-3);font-size:12.5px}
.foot .keys{display:flex;flex-wrap:wrap;gap:6px 16px;margin-bottom:var(--s3)}
.foot .keys span{display:inline-flex;align-items:center;gap:6px}

/* ── Rule to remember ───────────────────────────────────────────────── */
.why{margin-top:var(--s3);padding:12px 14px 12px 16px;border:1px solid var(--accent-line);border-left-width:3px;
  border-radius:var(--r-xs) var(--r) var(--r) var(--r-xs);background:var(--accent-soft)}
.why-h{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;font-size:11.5px;font-weight:700;
  letter-spacing:.06em;text-transform:uppercase;color:var(--accent)}
.why-t{font-size:12px;font-weight:600;letter-spacing:0;text-transform:none;color:var(--text-3);text-align:right}
.why ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}
.why li{display:grid;gap:3px;font-size:14px;line-height:1.45}
.why-w{color:var(--text-2)}
.why-w::before{content:"When ";font-size:11.5px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--text-3)}
.why-a{color:var(--text)}
.why-a::before{content:"\2192\00a0";font-weight:700;color:var(--accent)}
.why strong{font-weight:650}
[data-mode="quiz"] .card:not(.revealed) .why{display:none}
.card.just-revealed .why{animation:cardIn var(--t3) var(--ease) both}

/* ── Learn: button, sheet, sessions ─────────────────────────────────── */
.learn-btn{position:relative;display:inline-flex;align-items:center;gap:7px;height:38px;padding:0 14px;flex:none;border:0;border-radius:var(--r-sm);
  background:var(--accent);color:var(--accent-ink);font-size:13.5px;font-weight:650;box-shadow:var(--shadow-1);transition:transform var(--t1),filter var(--t1)}
.learn-btn:active{transform:scale(.97)}
.learn-btn .icon{width:16px;height:16px;stroke-width:2.2}
.learn-btn .badge{display:inline-grid;place-items:center;min-width:19px;height:19px;padding:0 5px;border-radius:999px;background:var(--accent-ink);
  color:var(--accent);font-size:11px;font-weight:800;font-variant-numeric:tabular-nums}
.learn-btn .badge:empty{display:none}
.sheet-wrap{position:fixed;inset:0;z-index:60;display:grid;place-items:center;padding:var(--s5);background:rgba(8,10,14,.5);
  opacity:0;transition:opacity var(--t2) var(--ease)}
.sheet-wrap[hidden]{display:none}
.sheet-wrap.open{opacity:1}
.sheet{width:min(560px,100%);max-height:min(88vh,880px);overflow:auto;overscroll-behavior:contain;border:1px solid var(--border);border-radius:var(--r-lg);
  background:var(--surface);box-shadow:var(--shadow-3);transform:translateY(14px) scale(.985);transition:transform var(--t3) var(--ease)}
.sheet-wrap.open .sheet{transform:none}
.sheet-grab{display:none}
.sheet-body{padding:var(--s5)}
.sh-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:var(--s4)}
.sh-head h2{margin:0;font:650 24px/1.15 var(--font-display);letter-spacing:-.02em}
.sh-sub{margin:var(--s5) 0 var(--s2);font-size:11.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--text-3)}
.mastery{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 10px}
.mastery b{font:650 42px/1 var(--font-display);letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.mastery span{font-size:14px;color:var(--text-2)}
.stack{display:flex;gap:2px;height:10px;margin:12px 0 8px;border-radius:999px;overflow:hidden;background:var(--surface-3)}
.stack i{display:block;flex-basis:0;min-width:0;height:100%;transition:flex-grow var(--t3) var(--ease)}
.stack .m{background:var(--ok)} .stack .l{background:var(--accent)} .stack .n{background:var(--border-strong)}
.legend2{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;color:var(--text-2);font-variant-numeric:tabular-nums}
.legend2 span{display:inline-flex;align-items:center;gap:6px}
.legend2 i{width:9px;height:9px;border-radius:3px}
.nums{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:var(--s4) 0}
.nums div{padding:10px 12px;border:1px solid var(--border);border-radius:var(--r);background:var(--surface-2)}
.nums b{display:block;font:650 24px/1.1 var(--font-display);font-variant-numeric:tabular-nums}
.nums span{font-size:12.5px;color:var(--text-2)}
.sizes{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:var(--s3);font-size:13px;color:var(--text-2)}
.sizes span{margin-right:6px}
.go{display:flex;flex-direction:column;gap:8px}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.btn-primary{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;min-height:54px;padding:10px 16px;border:0;
  border-radius:var(--r);background:var(--accent);color:var(--accent-ink);font-size:15.5px;font-weight:700;box-shadow:var(--shadow-2);transition:transform var(--t1)}
.btn-primary small{font-size:12.5px;font-weight:500;opacity:.85}
.btn-primary:active{transform:scale(.985)}
.btn-sec{min-height:46px;padding:8px 14px;border:1px solid var(--border);border-radius:var(--r);background:var(--surface);color:var(--text);font-size:14px;font-weight:600}
.btn-sec:disabled{opacity:.45;cursor:default}
.topic{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:2px 12px;padding:12px 0;border-top:1px solid var(--border)}
.topic-n{font-size:14px;font-weight:600}
.topic button{grid-row:1/4;grid-column:2;height:36px;padding:0 14px;border:1px solid var(--border);border-radius:var(--r-sm);background:var(--surface);
  color:var(--text-2);font-size:13px;font-weight:600}
.topic .stack{grid-column:1;height:6px;margin:6px 0 2px}
.topic-p{grid-column:1;font-size:12.5px;color:var(--text-2);font-variant-numeric:tabular-nums}
.topic-n small{margin-left:8px;font-size:12px;font-weight:650;color:var(--text-3);font-variant-numeric:tabular-nums}
.top-btn{display:flex;flex-direction:column;align-items:flex-start;gap:2px;width:100%;margin-bottom:var(--s3);text-align:left}
.top-btn small{font-size:12.5px;font-weight:500;color:var(--text-2)}
.obj{margin-top:var(--s3);padding:14px 14px 2px;border:1px solid var(--border);border-radius:var(--r);background:var(--surface-2)}
.obj-h{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:2px 12px;padding-bottom:10px}
.obj-n{font-size:15px;font-weight:700;line-height:1.3}
.obj-w{font-size:12.5px;color:var(--text-2);font-variant-numeric:tabular-nums}
.obj-w b{color:var(--text);font-weight:700}
.obj-h button{grid-row:1/4;grid-column:2;height:38px;padding:0 15px;border:0;border-radius:var(--r-sm);background:var(--accent);
  color:var(--accent-ink);font-size:13px;font-weight:700}
.obj-h .stack{grid-column:1;height:6px;margin:6px 0 2px}
.obj .topic{padding:10px 0}
.obj .topic-n{font-size:13.5px}
.cases{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.cases .btn-sec{display:flex;flex-direction:column;align-items:flex-start;gap:1px;text-align:left}
.cases small{font-size:12px;font-weight:500;color:var(--text-2)}
.sh-note{margin:var(--s4) 0 0;padding:10px 12px;border:1px solid var(--warn-line);border-radius:var(--r-sm);background:var(--warn-soft);color:var(--warn);font-size:13px}
.sh-foot{display:flex;flex-wrap:wrap;gap:6px;margin-top:var(--s5);padding-top:var(--s3);border-top:1px solid var(--border)}
.sh-foot button{height:36px;padding:0 12px;border:0;border-radius:var(--r-xs);background:none;color:var(--text-2);font-size:13px;font-weight:600}
.sh-foot button:last-child{margin-left:auto;color:var(--bad)}
.sh-help{margin:var(--s3) 0 0;font-size:12.5px;line-height:1.5;color:var(--text-3)}
.sum{display:flex;align-items:center;gap:var(--s5);margin-bottom:var(--s2)}
.sum-ring{--p:0;flex:none;display:grid;place-items:center;align-content:center;width:112px;height:112px;border-radius:50%;
  background:radial-gradient(closest-side,var(--surface) 78%,transparent 79%),conic-gradient(var(--ok) calc(var(--p)*1%),var(--surface-3) 0)}
.sum-ring b{font:650 28px/1 var(--font-display);font-variant-numeric:tabular-nums}
.sum-ring span{font-size:12px;color:var(--text-2)}
.sum-facts{display:grid;gap:4px;font-size:14px;color:var(--text-2);font-variant-numeric:tabular-nums}
.sum-facts b{color:var(--text)}
.weak{display:flex;flex-direction:column;gap:6px}
.toast{position:fixed;left:50%;bottom:calc(24px + env(safe-area-inset-bottom));z-index:70;max-width:calc(100vw - 32px);padding:10px 16px;border-radius:999px;
  background:var(--text);color:var(--bg);font-size:13.5px;font-weight:600;opacity:0;pointer-events:none;transform:translate(-50%,16px);
  transition:opacity var(--t2),transform var(--t2) var(--ease)}
.toast.show{opacity:1;transform:translate(-50%,0)}
.s-top,.s-foot{display:none}
.in-session .card .retry,.in-session .card .hint{display:none!important}
.in-session .hero,.in-session .toolbar,.in-session .sidenav,.in-session .scrim,.in-session .foot,.in-session .empty{display:none!important}
.in-session .layout{display:block;max-width:800px;margin:0 auto;padding-top:var(--s4);padding-bottom:calc(132px + env(safe-area-inset-bottom))}
.in-session .questions{max-width:none}
.in-session .card{display:none!important}
.in-session .card.s-show{display:block!important;content-visibility:visible;scroll-margin-top:80px}
.in-session .s-top{display:flex;position:sticky;top:0;z-index:30;align-items:center;gap:var(--s3);
  padding:calc(10px + env(safe-area-inset-top)) max(16px,env(safe-area-inset-right)) 10px max(16px,env(safe-area-inset-left));
  background:color-mix(in srgb,var(--bg) 88%,transparent);-webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px);
  border-bottom:1px solid var(--border)}
.s-mid{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
.s-label{overflow:hidden;font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--text-3);white-space:nowrap;text-overflow:ellipsis}
.s-track{height:6px;border-radius:999px;background:var(--surface-3);overflow:hidden}
.s-track i{display:block;width:0;height:100%;border-radius:999px;background:var(--accent);transition:width var(--t3) var(--ease)}
.s-count{font-size:13px;font-weight:650;color:var(--text-2);font-variant-numeric:tabular-nums;white-space:nowrap}
.in-session .s-foot{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:30;align-items:center;gap:10px;
  padding:12px max(16px,env(safe-area-inset-right)) calc(12px + env(safe-area-inset-bottom)) max(16px,env(safe-area-inset-left));
  background:color-mix(in srgb,var(--surface) 92%,transparent);-webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px);
  border-top:1px solid var(--border);box-shadow:0 -8px 28px rgba(10,14,22,.08)}
.s-foot [hidden]{display:none!important}
.s-res{flex:1;min-width:0;font-size:14.5px;font-weight:650;line-height:1.3}
.s-res:empty::before{content:"Pick your answer";font-weight:500;color:var(--text-3)}
.s-res.ok{color:var(--ok)} .s-res.bad{color:var(--bad)}
.s-guess{height:46px;padding:0 14px;flex:none;border:1px solid var(--border);border-radius:var(--r-sm);background:var(--surface);color:var(--text-2);font-size:13.5px;font-weight:600}
.s-guess[aria-pressed="true"]{border-color:var(--warn-line);background:var(--warn-soft);color:var(--warn)}
.s-skip{height:46px;padding:0 16px;flex:none;border:0;border-radius:var(--r-sm);background:none;color:var(--text-2);font-size:14px;font-weight:600}
.s-next{height:50px;min-width:120px;padding:0 24px;flex:none;border:0;border-radius:var(--r);background:var(--accent);color:var(--accent-ink);
  font-size:15.5px;font-weight:700;box-shadow:var(--shadow-2);animation:pop var(--t3) var(--ease) both}
.drag-ghost{position:fixed!important;z-index:80;margin:0!important;pointer-events:none;opacity:.96;box-shadow:var(--shadow-3)!important;transition:none!important}
.tile,.slot{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
.touch-dragging,.touch-dragging *{-webkit-user-select:none;user-select:none}

/* ── Today, readiness, mock exam ───────────────────────────────────── */
.plan{margin-bottom:var(--s4);padding:12px 14px;border:1px solid var(--accent-line);border-radius:var(--r);background:var(--accent-soft)}
.plan-h{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px 12px;font-size:14px;color:var(--text-2)}
.plan-h b{display:block;font:650 17px/1.25 var(--font-display);color:var(--text)}
.plan-h input{height:38px;padding:0 10px;border:1px solid var(--border-strong);border-radius:var(--r-sm);background:var(--surface);color:var(--text);
  font:inherit;font-size:16px;color-scheme:inherit}
.plan ol{display:grid;gap:7px;margin:12px 0 0;padding:0;list-style:none}
.plan li{position:relative;padding-left:23px;font-size:14px;line-height:1.35;color:var(--text)}
.plan li::before{content:"";position:absolute;left:0;top:2px;box-sizing:border-box;width:14px;height:14px;border:2px solid var(--accent);border-radius:50%;background:var(--surface)}
.plan li.done{color:var(--text-3)}
.plan li.done::before{border-color:var(--ok);background:var(--ok);box-shadow:inset 0 0 0 2px var(--surface)}
.plan li small{display:block;font-size:12.5px;color:var(--text-2)}
.plan a{color:var(--accent);font-weight:650}
.plan-note{margin:10px 0 0;font-size:12.5px;line-height:1.45;color:var(--text-2)}
.today{display:flex;align-items:center;gap:12px;margin-bottom:var(--s4);padding:12px 14px;border:1px solid var(--border);border-radius:var(--r);background:var(--surface-2)}
.today-ring{--p:0;flex:none;display:grid;place-items:center;width:48px;height:48px;border-radius:50%;font-size:13px;font-weight:750;font-variant-numeric:tabular-nums;
  background:radial-gradient(closest-side,var(--surface-2) 72%,transparent 73%),conic-gradient(var(--ok) calc(var(--p)*1%),var(--surface-3) 0)}
.today-t{display:flex;flex-direction:column;gap:2px;min-width:0}
.today-t b{font-size:14.5px}
.today-t span{font-size:12.5px;color:var(--text-2)}
.rd{margin-bottom:var(--s4)}
.rd-top{display:flex;align-items:baseline;justify-content:space-between;gap:10px;font-size:13.5px;color:var(--text-2)}
.rd-top b{font:650 24px/1 var(--font-display);color:var(--text);font-variant-numeric:tabular-nums}
.rd-top b.ok{color:var(--ok)}
.rd-bar{position:relative;height:10px;margin:8px 0 6px;border-radius:999px;background:var(--surface-3)}
.rd-bar.small{grid-column:1/-1;height:6px;margin:4px 0 0}
.rd-bar i{display:block;height:100%;border-radius:999px;background:var(--accent);transition:width var(--t3) var(--ease)}
.rd-bar i.ok{background:var(--ok)} .rd-bar i.bad{background:var(--bad)}
.rd-bar .pass{position:absolute;top:-3px;bottom:-3px;left:70%;width:2px;border-radius:2px;background:var(--text-2)}
.rd-note{font-size:12px;color:var(--text-3)}
.rd-note b{color:var(--text-2)}
.exam-btn{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px}
.exam-btn small{font-size:12px;font-weight:500;color:var(--text-3)}
.sum-ring.fail{background:radial-gradient(closest-side,var(--surface) 78%,transparent 79%),conic-gradient(var(--bad) calc(var(--p)*1%),var(--surface-3) 0)}
.e-time{display:none;padding:6px 10px;border-radius:999px;background:var(--surface-2);color:var(--text);font-size:14px;font-weight:700;font-variant-numeric:tabular-nums}
.exam-mode .e-time{display:inline-block}
.e-time.low{background:var(--bad-soft);color:var(--bad)}
.e-btn{display:none}
.exam-mode .s-foot .s-res,.exam-mode .s-foot .s-guess,.exam-mode .s-foot .s-skip,.exam-mode .s-foot .s-next{display:none!important}
.exam-mode .s-foot .e-btn{display:inline-flex;align-items:center;justify-content:center;height:46px;padding:0 14px;flex:none;
  border:1px solid var(--border);border-radius:var(--r-sm);background:var(--surface);color:var(--text-2);font-size:14px;font-weight:600}
.exam-mode .s-foot .e-prev{width:46px;padding:0;font-size:24px;line-height:1}
.exam-mode .s-foot .e-btn:disabled{opacity:.4}
.exam-mode .s-foot .e-flag[aria-pressed="true"]{border-color:var(--warn-line);background:var(--warn-soft);color:var(--warn)}
.exam-mode .s-foot .e-next{margin-left:auto;min-width:110px;border-color:var(--accent);background:var(--accent);color:var(--accent-ink);font-weight:700}
.exam-mode .card .dd-check,.exam-mode .card .card-foot{display:none!important}
.e-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(46px,1fr));gap:6px;margin:var(--s3) 0 var(--s4)}
.e-grid button{position:relative;height:44px;border:1px solid var(--border);border-radius:var(--r-sm);background:var(--surface);color:var(--text-2);
  font-weight:650;font-variant-numeric:tabular-nums}
.e-grid button.done{border-color:var(--accent-line);background:var(--accent-soft);color:var(--accent)}
.e-grid button.flag::after{content:"";position:absolute;top:4px;right:4px;width:7px;height:7px;border-radius:50%;background:var(--warn)}
.e-grid button.cur{box-shadow:inset 0 0 0 2px var(--accent)}
@media (max-width:640px){.exam-mode .s-foot .e-over{padding:0 10px}}

/* ── iPhone and touch ───────────────────────────────────────────────── */
html{-webkit-tap-highlight-color:transparent}
body{padding-left:env(safe-area-inset-left);padding-right:env(safe-area-inset-right)}
.foot{padding-bottom:calc(var(--s7) + env(safe-area-inset-bottom))}
@media (pointer:coarse){
  .kh,.foot .keys,.search kbd{display:none!important}
  .search input{font-size:16px}
  .nav-grid a{height:40px;font-size:13px}
  .mark-btn{width:42px;height:42px}
  .retry,.orig{height:38px}
  .chip{height:34px}
  .slot{min-height:50px}
  .tile{padding:11px 12px}
}
@media (hover:none){
  .dd-open .tile:hover{transform:none;border-color:var(--border);box-shadow:var(--shadow-1)}
  [data-mode="quiz"] .card.quizzable:not(.revealed) .ans:hover{border-color:var(--border);background:var(--surface)}
  .chip:hover{border-color:var(--border);color:var(--text-2)}
  .chip[aria-pressed="true"]:hover{border-color:var(--text);color:var(--bg)}
  .icon-btn:hover{color:var(--text-2);border-color:var(--border)}
  .dd-open .slot:hover{border-color:var(--border-strong)}
}

/* ── Small screens ──────────────────────────────────────────────────── */
@media (max-width:1060px){
  .layout{grid-template-columns:minmax(0,1fr)}
  .questions{max-width:none}
  .nav-toggle{display:inline-grid}
  .sidenav{position:fixed;top:0;right:0;bottom:0;z-index:40;width:min(320px,86vw);max-height:none;border-radius:var(--r-lg) 0 0 var(--r-lg);
    transform:translateX(104%);visibility:hidden;box-shadow:none;
    transition:transform var(--t3) var(--ease),visibility 0s linear var(--t3),box-shadow var(--t3)}
  .nav-open .sidenav{transform:none;visibility:visible;box-shadow:var(--shadow-3);
    transition:transform var(--t3) var(--ease),visibility 0s,box-shadow var(--t3)}
  .scrim{display:block;position:fixed;inset:0;z-index:35;background:rgba(8,10,14,.4);opacity:0;pointer-events:none;transition:opacity var(--t2)}
  .nav-open .scrim{opacity:1;pointer-events:auto}
}
@media (max-width:640px){
  .wrap{padding:0 var(--s4)}
  .hero{padding-top:var(--s6)}
  .tb-row{flex-wrap:wrap}
  .search{max-width:none;flex-basis:100%;order:-1}
  .search kbd{display:none}
  .card{padding:var(--s4)}
  .q-text{font-size:15.5px}
  .score{gap:10px}
  .score .lbl,.showing{display:none}
  .tb-row{gap:var(--s2)}
  .tb-row + .tb-row{padding-top:var(--s2)}
  .score .pill{gap:4px}
}
@media (max-width:640px){
  .score{display:none!important}
  .sheet-wrap{place-items:end center;padding:0}
  .sheet{width:100%;max-height:92vh;border-bottom:0;border-radius:22px 22px 0 0;transform:translateY(48px)}
  .sheet-grab{display:block;width:40px;height:5px;margin:8px auto 0;border-radius:999px;background:var(--border-strong)}
  .sheet-body{padding:var(--s4) var(--s4) calc(var(--s5) + env(safe-area-inset-bottom))}
  .sum{gap:var(--s4)}
  .sum-ring{width:96px;height:96px}
  .in-session .layout{padding-top:var(--s3)}
  .in-session .card{padding:var(--s4)}
  .s-next{min-width:100px;padding:0 18px}
  .s-res{font-size:13.5px}
}
@media (prefers-reduced-motion:reduce){
  *,*::before,*::after{animation-duration:1ms!important;transition-duration:1ms!important;scroll-behavior:auto!important}
}

/* ── Print: a clean answer sheet ────────────────────────────────────── */
@media print{
  :root{--bg:#fff;--surface:#fff;--surface-2:#f3f4f6;--border:#d9dce1;--text:#000;--text-2:#333;--text-3:#666;
    --ok:#0f6b3a;--ok-soft:#eaf6ee;--ok-line:#9cc9ad;color-scheme:light}
  body{font-size:11pt;background:#fff}
  .toolbar,.sidenav,.scrim,.mark-btn,.retry,.hint,.foot .keys,.lightbox,.result,.empty{display:none!important}
  .layout{display:block;padding-block:0}
  .hero{padding-block:0 12pt}
  .card{break-inside:avoid;box-shadow:none;content-visibility:visible;padding:12pt 14pt;margin-bottom:8pt;animation:none!important}
  .card[hidden]{display:block}
  .questions{gap:0;max-width:none}
  .exhibit img{max-height:9cm}
  .exhibit figcaption{display:none}
  .dd-pool,.dd-actions,.dd-foot .hint,.s-top,.s-foot,.sheet-wrap,.toast,.learn-btn{display:none!important}
  .card .why{display:block!important}
  .dd{display:block}
  .slot{break-inside:avoid}
  .ans{break-inside:avoid;padding:6pt 10pt}
  .card .ans.is-correct{background:var(--ok-soft)!important;border-color:var(--ok-line)!important}
  .card .ans.is-correct .letter{background:var(--ok)!important;color:#fff!important}
  .card .ans.is-correct .ans-state{opacity:1!important;transform:none!important;color:var(--ok)!important}
  .card .ans.is-correct .ans-state::after{content:"Correct"!important}
  .card .ans.is-wrong-pick{background:none!important;border-color:var(--border)!important}
  .card .ans.is-wrong-pick .letter{background:var(--surface-2)!important;color:var(--text-2)!important}
  .card .ans.is-wrong-pick .ans-state{opacity:0!important}
  .key{visibility:visible!important}
  *{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
"""

_HTML_JS = r"""
(function () {
  "use strict";
  var root = document.documentElement;
  root.classList.add("js");

  /* storage (per exam, per browser) — never required */
  var KEY = "c2b:" + document.body.getAttribute("data-exam-key");
  var saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { saved = {}; }
  function persist() { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} }

  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };

  var cards = $$(".card");
  var nav = {};
  $$(".nav-grid a").forEach(function (a) { nav[a.getAttribute("data-num")] = a; });
  var search = $("#search");
  var chips = $$(".chips .chip");
  var showing = $(".showing");
  var empty = $(".empty");
  var progressBar = $(".progress span");

  cards.forEach(function (c) {
    c._num = c.getAttribute("data-num");
    c._correct = (c.getAttribute("data-correct") || "").split(",").filter(Boolean).map(Number);
    c._ans = $$(".ans", c);
    var parts = [$(".q-text", c).textContent].concat(c._ans.map(function (li) { return $(".ans-text", li).textContent; }));
    var fb = $(".feedback p", c); if (fb) parts.push(fb.textContent);
    var ddEl = $(".dd", c); if (ddEl) parts.push(ddEl.textContent);
    c._text = parts.join(" ").replace(/\s+/g, " ").toLowerCase();
    if (c._correct.length) c.classList.add("quizzable");
  });

  /* theme: auto -> light -> dark */
  var themeBtn = $("#theme");
  function applyTheme(t) {
    if (t === "light" || t === "dark") root.setAttribute("data-theme", t); else root.removeAttribute("data-theme");
    themeBtn.setAttribute("title", "Theme: " + (t || "auto") + " (T)");
    themeBtn.setAttribute("data-theme-state", t || "auto");
  }
  applyTheme(saved.theme);
  themeBtn.addEventListener("click", function () {
    var order = ["", "light", "dark"];
    saved.theme = order[(order.indexOf(saved.theme || "") + 1) % 3];
    applyTheme(saved.theme); persist();
  });

  /* marks */
  var marked = {};
  (saved.marked || []).forEach(function (n) { marked[n] = 1; });
  function renderMark(c) {
    var on = !!marked[c._num];
    $(".mark-btn", c).setAttribute("aria-pressed", on ? "true" : "false");
    if (nav[c._num]) nav[c._num].classList.toggle("is-marked", on);
  }
  function toggleMark(c) {
    if (marked[c._num]) delete marked[c._num]; else marked[c._num] = 1;
    saved.marked = Object.keys(marked); persist(); renderMark(c); updateCounts();
    if (filter === "marked") applyFilter();
  }

  /* quiz state: num -> {p:[picked], r:"right"|"wrong"} */
  var quiz = saved.quiz || {};
  var mode = saved.mode === "quiz" ? "quiz" : "study";

  function renderCard(c, animate, popSlot) {
    var st = quiz[c._num] || {};
    var quizzing = mode === "quiz" && c._correct.length > 0;
    var revealed = !quizzing || !!st.r;
    c.classList.toggle("revealed", revealed);
    if (quizzing && st.r) c.setAttribute("data-result", st.r); else c.removeAttribute("data-result");
    if (c._dd) renderDD(c, st, quizzing, popSlot);
    if (session && session.kind === "exam" && session.cur === c) examUpdate();
    c._ans.forEach(function (li, i) {
      var picked = quizzing && (st.p || []).indexOf(i) >= 0;
      li.classList.toggle("is-picked", picked);
      li.classList.toggle("is-wrong-pick", quizzing && !!st.r && picked && c._correct.indexOf(i) < 0);
      if (quizzing && !st.r) { li.setAttribute("role", "button"); li.tabIndex = 0; li.setAttribute("aria-pressed", picked ? "true" : "false"); }
      else { li.removeAttribute("role"); li.removeAttribute("tabindex"); li.removeAttribute("aria-pressed"); }
    });
    var a = nav[c._num];
    if (a) {
      a.classList.toggle("is-right", mode === "quiz" && st.r === "right");
      a.classList.toggle("is-wrong", mode === "quiz" && st.r === "wrong");
    }
    if (animate) {
      c.classList.remove("just-revealed"); void c.offsetWidth; c.classList.add("just-revealed");
    }
  }

  function pick(c, i) {
    if (mode !== "quiz" || !c._correct.length) return;
    var st = quiz[c._num] || (quiz[c._num] = { p: [] });
    if (st.r) return;
    var need = c._correct.length, inExam = !!(session && session.kind === "exam");
    var at = st.p.indexOf(i);
    if (need === 1) st.p = [i];
    else if (at >= 0) st.p.splice(at, 1);
    else { st.p.push(i); if (inExam && st.p.length > need) st.p.shift(); }
    if (!inExam && st.p.length >= need) {
      var a = st.p.slice().sort().join(","), b = c._correct.slice().sort().join(",");
      st.r = a === b ? "right" : "wrong";
    }
    persist(); renderCard(c, !!st.r);
    if (inExam) return;
    if (st.r) onAnswered(c);
    if (st.r) { updateScore(); updateCounts(); if (filter === "wrong" || filter === "open") applyFilter(); }
  }
  function retry(c) {
    delete quiz[c._num]; c._active = 0;
    persist(); renderCard(c); updateScore(); updateCounts();
    var first = c._ans[0] || (c._dd && c._dd.tiles[0]); if (first) first.focus({ preventScroll: true });
  }

  function updateScore() {
    var right = 0, wrong = 0, total = 0;
    cards.forEach(function (c) {
      if (!c._correct.length) return;
      total++;
      var r = (quiz[c._num] || {}).r;
      if (r === "right") right++; else if (r === "wrong") wrong++;
    });
    $("#s-ok").textContent = right;
    $("#s-bad").textContent = wrong;
    $("#s-left").textContent = total - right - wrong;
    progressBar.style.width = total ? ((right + wrong) / total * 100) + "%" : "0";
  }

  function setMode(m) {
    mode = m; saved.mode = m; persist();
    root.setAttribute("data-mode", m);
    $$(".seg button").forEach(function (b) { b.setAttribute("aria-selected", b.getAttribute("data-mode") === m ? "true" : "false"); });
    cards.forEach(function (c) { renderCard(c); });
    if (m === "study" && (filter === "wrong" || filter === "open")) setFilter("all");
    updateScore(); updateCounts();
  }
  $$(".seg button").forEach(function (b) {
    b.addEventListener("click", function () { setMode(b.getAttribute("data-mode")); });
  });
  $(".reset").addEventListener("click", function () {
    if (!confirm("Reset all quiz answers for this exam?")) return;
    quiz = saved.quiz = {}; persist(); cards.forEach(function (c) { renderCard(c); }); updateScore(); updateCounts(); applyFilter();
  });
  saved.quiz = quiz;

  /* drag-and-drop tasks (matching and ordering) */
  cards.forEach(function (c) {
    var dd = $(".dd", c); if (!dd) return;
    c._dd = { kind: dd.getAttribute("data-kind"), answer: JSON.parse(dd.getAttribute("data-answer")),
              tiles: $$(".tile", dd), slots: $$(".slot", dd), check: $(".dd-check", c) };
    c._active = 0;
  });
  function ddText(d, v) {
    for (var i = 0; i < d.tiles.length; i++)
      if (+d.tiles[i].getAttribute("data-v") === v) return $(".tile-t", d.tiles[i]).textContent;
    return "";
  }
  function ddVals(c) { var st = quiz[c._num]; return (st && st.m) || []; }
  function ddFirstEmpty(c, from) {
    var m = ddVals(c), n = c._dd.slots.length;
    for (var k = 0; k < n; k++) { var i = ((from || 0) + k) % n; if (m[i] === undefined || m[i] === null) return i; }
    return -1;
  }
  function ddOpen(c) { var st = quiz[c._num]; return mode === "quiz" && !!c._dd && !(st && st.r); }
  function renderDD(c, st, quizzing, popSlot) {
    var d = c._dd, open = quizzing && !st.r;
    var vals = quizzing ? (st.m || []) : d.answer;
    var revealed = !quizzing || !!st.r;
    if (open && (c._active == null || c._active >= d.slots.length)) c._active = Math.max(0, ddFirstEmpty(c, 0));
    d.slots.forEach(function (s, i) {
      var v = vals[i], has = v !== undefined && v !== null, ok = has && v === d.answer[i];
      s.classList.toggle("filled", has);
      $(".slot-v", s).textContent = has ? ddText(d, v) : "";
      s.classList.toggle("is-ok", revealed && ok);
      s.classList.toggle("is-bad", revealed && quizzing && !ok);
      $(".slot-key", s).textContent = revealed && quizzing && !ok ? ddText(d, d.answer[i]) : "";
      s.classList.toggle("is-active", open && i === c._active);
      s.draggable = open && has;
      if (open) {
        s.tabIndex = 0; s.setAttribute("role", "button");
        s.setAttribute("aria-label", has ? "Slot " + (i + 1) + ": " + ddText(d, v) + ". Press to clear." : "Slot " + (i + 1) + ", empty. Press to select.");
      } else { s.removeAttribute("tabindex"); s.removeAttribute("role"); s.removeAttribute("aria-label"); }
      if (popSlot === i) { s.classList.remove("pop"); void s.offsetWidth; s.classList.add("pop"); }
    });
    d.tiles.forEach(function (tl) {
      var v = +tl.getAttribute("data-v");
      var used = open && d.kind === "order" && vals.indexOf(v) >= 0;
      tl.classList.toggle("is-used", used);
      tl.draggable = open && !used;
      tl.tabIndex = open && !used ? 0 : -1;
      tl.setAttribute("aria-disabled", open && !used ? "false" : "true");
    });
    var full = d.slots.every(function (s, i) { return vals[i] !== undefined && vals[i] !== null; });
    d.check.disabled = !(open && full);
    c.classList.toggle("dd-open", open);
  }
  function ddPlace(c, v, at) {
    if (!ddOpen(c)) return;
    var st = quiz[c._num] || (quiz[c._num] = {}), m = st.m || (st.m = []), d = c._dd;
    if (at == null) {
      at = (c._active != null && (m[c._active] === undefined || m[c._active] === null)) ? c._active : ddFirstEmpty(c, c._active || 0);
      if (at < 0) at = c._active != null ? c._active : 0;      // all full: replace the selected slot
    }
    if (at < 0 || at >= d.slots.length) return;
    if (d.kind === "order") { var prev = m.indexOf(v); if (prev >= 0 && prev !== at) m[prev] = null; }
    m[at] = v;
    var nx = ddFirstEmpty(c, at + 1); c._active = nx >= 0 ? nx : at;
    persist(); renderCard(c, false, at);
  }
  function ddSlot(c, i) {
    if (!ddOpen(c)) return;
    var st = quiz[c._num];
    if (st && st.m && st.m[i] !== undefined && st.m[i] !== null) { st.m[i] = null; persist(); }
    c._active = i; renderCard(c, false);
  }
  function ddCheck(c) {
    if (!ddOpen(c)) return;
    var d = c._dd, m = ddVals(c);
    if (!d.slots.every(function (s, i) { return m[i] !== undefined && m[i] !== null; })) return;
    quiz[c._num].r = d.answer.every(function (v, i) { return m[i] === v; }) ? "right" : "wrong";
    persist(); renderCard(c, true); updateScore(); updateCounts();
    onAnswered(c);
    if (filter === "wrong" || filter === "open") applyFilter();
  }

  /* native drag and drop for mouse; clicking works everywhere, incl. touch */
  var drag = null;
  document.addEventListener("dragstart", function (e) {
    var el = e.target.closest && e.target.closest(".tile, .slot"), c = el && el.closest(".card");
    if (!c || !ddOpen(c)) return;
    var from = el.classList.contains("slot") ? +el.getAttribute("data-i") : null;
    drag = { c: c, from: from, v: from === null ? +el.getAttribute("data-v") : ddVals(c)[from] };
    el.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    try { e.dataTransfer.setData("text/plain", String(drag.v)); } catch (x) {}
  });
  document.addEventListener("dragend", function () {
    $$(".dragging, .drop-hover").forEach(function (x) { x.classList.remove("dragging", "drop-hover"); });
    drag = null;
  });
  function dropTarget(e) {
    var s = e.target.closest && e.target.closest(".slot, .dd-pool");
    return drag && s && s.closest(".card") === drag.c ? s : null;
  }
  document.addEventListener("dragover", function (e) {
    var s = dropTarget(e); if (!s) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "move";
    $$(".drop-hover").forEach(function (x) { if (x !== s) x.classList.remove("drop-hover"); });
    s.classList.add("drop-hover");
  });
  document.addEventListener("dragleave", function (e) {
    var s = e.target.closest && e.target.closest(".slot, .dd-pool");
    if (s && !s.contains(e.relatedTarget)) s.classList.remove("drop-hover");
  });
  function doDrop(s) {
    var c = drag.c, st = quiz[c._num] || (quiz[c._num] = {}), m = st.m || (st.m = []);
    if (s.classList.contains("dd-pool")) {
      if (drag.from !== null) { m[drag.from] = null; c._active = drag.from; persist(); renderCard(c, false); }
    } else {
      var i = +s.getAttribute("data-i");
      if (drag.from !== null) {
        if (i !== drag.from) { var tmp = m[i]; m[i] = m[drag.from]; m[drag.from] = tmp === undefined ? null : tmp; persist(); renderCard(c, false, i); }
      } else ddPlace(c, drag.v, i);
    }
    s.classList.remove("drop-hover");
  }
  document.addEventListener("drop", function (e) {
    var s = dropTarget(e); if (!s) return;
    e.preventDefault(); doDrop(s); drag = null;
  });

  /* touch dragging (iPhone/iPad): hold briefly, then drag. A quick swipe
     still scrolls, a tap still places the tile. */
  var td = null;
  function tdClean() {
    if (!td) return;
    clearTimeout(td.timer);
    if (td.ghost) td.ghost.remove();
    if (td.el) td.el.classList.remove("dragging");
    $$(".drop-hover").forEach(function (x) { x.classList.remove("drop-hover"); });
    root.classList.remove("touch-dragging");
    td = null; drag = null;
  }
  function tdBegin() {
    var el = td.el, r = el.getBoundingClientRect();
    var from = el.classList.contains("slot") ? +el.getAttribute("data-i") : null;
    drag = { c: td.c, from: from, v: from === null ? +el.getAttribute("data-v") : ddVals(td.c)[from] };
    var g = el.cloneNode(true);
    g.classList.remove("is-active", "pop", "dragging", "drop-hover");
    g.classList.add("drag-ghost");
    g.style.width = r.width + "px"; g.style.left = r.left + "px"; g.style.top = r.top + "px";
    document.body.appendChild(g);
    td.ghost = g; td.on = true;
    el.classList.add("dragging"); root.classList.add("touch-dragging");
  }
  document.addEventListener("touchstart", function (e) {
    if (td) tdClean();
    if (e.touches.length !== 1) return;
    var el = e.target.closest && e.target.closest(".tile, .slot.filled"), c = el && el.closest(".card");
    if (!c || !ddOpen(c) || el.getAttribute("aria-disabled") === "true") return;
    var p = e.touches[0];
    td = { el: el, c: c, x: p.clientX, y: p.clientY, on: false };
    td.timer = setTimeout(function () { if (td && !td.on) tdBegin(); }, 200);
  }, { passive: true });
  document.addEventListener("touchmove", function (e) {
    if (!td) return;
    var p = e.touches[0];
    if (!td.on) {
      if (Math.abs(p.clientX - td.x) + Math.abs(p.clientY - td.y) > 10) { clearTimeout(td.timer); td = null; }
      return;
    }
    e.preventDefault();
    td.ghost.style.transform = "translate(" + (p.clientX - td.x) + "px," + (p.clientY - td.y) + "px) scale(1.03)";
    var under = document.elementFromPoint(p.clientX, p.clientY), s = under && under.closest(".slot, .dd-pool");
    $$(".drop-hover").forEach(function (x) { if (x !== s) x.classList.remove("drop-hover"); });
    if (s && s.closest(".card") === td.c) s.classList.add("drop-hover");
    var bar = root.classList.contains("in-session") ? $(".s-top") : $(".toolbar");
    var topEdge = (bar ? bar.getBoundingClientRect().bottom : 0) + 56;
    var bottomEdge = innerHeight - (root.classList.contains("in-session") ? $(".s-foot").offsetHeight : 0) - 56;
    if (p.clientY < topEdge) window.scrollBy(0, -14); else if (p.clientY > bottomEdge) window.scrollBy(0, 14);
  }, { passive: false });
  document.addEventListener("touchend", function (e) {
    if (!td) return;
    if (td.on) {
      e.preventDefault();                      // no synthetic click after a drag
      var p = e.changedTouches[0], under = document.elementFromPoint(p.clientX, p.clientY);
      var s = under && under.closest(".slot, .dd-pool");
      if (s && s.closest(".card") === td.c) doDrop(s);
      else if (drag && drag.from !== null) doDrop($(".dd-pool", td.c));   // dropped elsewhere: back to the pool
    }
    tdClean();
  }, { passive: false });
  document.addEventListener("touchcancel", tdClean);

  /* print the answer sheet, whatever the mode */
  var printMode = null;
  window.addEventListener("beforeprint", function () {
    printMode = mode; if (mode !== "study") { mode = "study"; cards.forEach(function (c) { renderCard(c); }); }
  });
  window.addEventListener("afterprint", function () {
    if (printMode && printMode !== mode) { mode = printMode; cards.forEach(function (c) { renderCard(c); }); }
    printMode = null;
  });

  /* filters + search */
  var filter = "all";
  var tests = {
    all: function () { return true; },
    marked: function (c) { return !!marked[c._num]; },
    wrong: function (c) { return (quiz[c._num] || {}).r === "wrong"; },
    open: function (c) { return c._correct.length > 0 && !(quiz[c._num] || {}).r; },
    multi: function (c) { return c._correct.length > 1; },
    image: function (c) { return c.hasAttribute("data-image"); },
    noans: function (c) { return !c._correct.length; },
    dd: function (c) { return !!c._dd; }
  };
  function updateCounts() {
    chips.forEach(function (ch) {
      var f = ch.getAttribute("data-filter"), n = 0;
      cards.forEach(function (c) { if (tests[f](c)) n++; });
      $(".n", ch).textContent = n;
      if (ch.hasAttribute("data-hide-empty")) ch.hidden = n === 0 && filter !== f;
    });
  }
  function setFilter(f) {
    filter = f;
    chips.forEach(function (ch) { ch.setAttribute("aria-pressed", ch.getAttribute("data-filter") === f ? "true" : "false"); });
    applyFilter();
  }
  function applyFilter() {
    var q = (search.value || "").trim().toLowerCase().replace(/\s+/g, " ");
    var terms = q ? q.split(" ") : [];
    var shown = 0;
    cards.forEach(function (c) {
      var ok = tests[filter](c) && terms.every(function (t) { return c._text.indexOf(t) >= 0 || c._num === t; });
      c.hidden = !ok;
      if (nav[c._num]) nav[c._num].classList.toggle("is-filtered", !ok);
      if (ok) shown++;
    });
    showing.textContent = shown === cards.length ? cards.length + " questions" : shown + " of " + cards.length + " shown";
    empty.classList.toggle("show", shown === 0);
  }
  chips.forEach(function (ch) { ch.addEventListener("click", function () { setFilter(ch.getAttribute("data-filter")); }); });
  var searchTimer;
  search.addEventListener("input", function () { clearTimeout(searchTimer); searchTimer = setTimeout(applyFilter, 90); });
  $(".clear-filters").addEventListener("click", function () { search.value = ""; setFilter("all"); });

  /* clicks inside cards */
  document.addEventListener("click", function (e) {
    var t = e.target;
    var c = t.closest && t.closest(".card");
    if (t.closest(".mark-btn")) { toggleMark(c); return; }
    if (t.closest(".retry")) { retry(c); return; }
    if (c && c._dd) {
      var tile = t.closest(".tile"), slot = t.closest(".slot");
      if (tile) { if (tile.getAttribute("aria-disabled") !== "true") ddPlace(c, +tile.getAttribute("data-v")); return; }
      if (slot) { ddSlot(c, +slot.getAttribute("data-i")); return; }
      if (t.closest(".dd-check")) { ddCheck(c); return; }
    }
    var li = t.closest(".ans");
    if (li && c) { pick(c, c._ans.indexOf(li)); return; }
    var zoom = t.closest(".zoom");
    if (zoom) { openLightbox($("img", zoom).src, $("img", zoom).alt); return; }
  });
  document.addEventListener("keydown", function (e) {
    if ((e.key === "Enter" || e.key === " ") && e.target.classList && e.target.classList.contains("ans")) {
      e.preventDefault(); var c = e.target.closest(".card"); pick(c, c._ans.indexOf(e.target));
    } else if ((e.key === "Enter" || e.key === " ") && e.target.classList &&
               (e.target.classList.contains("tile") || e.target.classList.contains("slot"))) {
      e.preventDefault(); e.stopImmediatePropagation(); e.target.click();
    }
  });

  /* lightbox */
  var lb = $(".lightbox"), lbImg = $("img", lb), lastFocus = null;
  function openLightbox(src, alt) {
    lastFocus = document.activeElement;
    lbImg.src = src; lbImg.alt = alt || ""; lb.classList.add("open"); lb.setAttribute("aria-hidden", "false");
    $(".icon-btn", lb).focus({ preventScroll: true });
  }
  function closeLightbox() {
    if (!lb.classList.contains("open")) return false;
    lb.classList.remove("open"); lb.setAttribute("aria-hidden", "true");
    if (lastFocus) lastFocus.focus({ preventScroll: true });
    return true;
  }
  lb.addEventListener("click", closeLightbox);

  /* navigator drawer (small screens) */
  function setNav(open) { root.classList.toggle("nav-open", open); }
  $(".nav-toggle").addEventListener("click", function () { setNav(!root.classList.contains("nav-open")); });
  $(".scrim").addEventListener("click", function () { setNav(false); });
  $$(".nav-grid a").forEach(function (a) { a.addEventListener("click", function () { setNav(false); }); });

  /* current card + entrance animation */
  var current = null;
  function setCurrent(c) {
    if (current === c) return;
    if (current) { current.classList.remove("is-current"); if (nav[current._num]) nav[current._num].classList.remove("is-current"); }
    current = c;
    if (!c) return;
    c.classList.add("is-current");
    var a = nav[c._num];
    if (a) {
      a.classList.add("is-current");
      var grid = a.parentNode, top = a.offsetTop - grid.offsetTop;
      if (top < grid.scrollTop || top > grid.scrollTop + grid.clientHeight - a.offsetHeight)
        grid.scrollTop = top - grid.clientHeight / 2;
    }
  }
  if ("IntersectionObserver" in window) {
    var seen = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add("enter"); seen.unobserve(en.target); }
      });
    }, { rootMargin: "0px 0px -6% 0px" });
    var focusLine = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { if (en.isIntersecting) setCurrent(en.target); });
    }, { rootMargin: "-35% 0px -60% 0px" });
    cards.forEach(function (c, i) { if (i > 2) seen.observe(c); focusLine.observe(c); });
  }
  if (cards.length) setCurrent(cards[0]);

  function visibleCards() { return cards.filter(function (c) { return !c.hidden; }); }
  function go(step) {
    var list = visibleCards(); if (!list.length) return;
    var i = list.indexOf(current);
    var next = list[Math.max(0, Math.min(list.length - 1, (i < 0 ? 0 : i + step)))];
    next.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    setCurrent(next);
  }

  /* keyboard */
  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
    if (e.key === "Escape") {
      if (closeLightbox()) return;
      if (root.classList.contains("nav-open")) { setNav(false); return; }
      if (typing) { search.value = ""; applyFilter(); search.blur(); }
      return;
    }
    if (typing) return;
    var k = e.key.toLowerCase();
    if (k === "/") { e.preventDefault(); search.focus(); search.select(); }
    else if (k === "j") go(1);
    else if (k === "k") go(-1);
    else if (k === "m" && current) toggleMark(current);
    else if (k === "q") setMode(mode === "quiz" ? "study" : "quiz");
    else if (k === "t") themeBtn.click();
    else if (k === "r" && current && mode === "quiz") retry(current);
    else if (current && mode === "quiz") {
      var idx = "123456789".indexOf(k); if (idx < 0 && !current._dd) idx = "abcdefgh".indexOf(k);
      if (current._dd) {
        if (k === "enter") ddCheck(current);
        else if (idx >= 0 && idx < current._dd.tiles.length) current._dd.tiles[idx].click();
      } else if (idx >= 0 && idx < current._ans.length) pick(current, idx);
    }
  });


  /* ── Learning: spaced repetition, practice sessions, progress ───────── */
  var DAY = 864e5, BOX_DAYS = [0, 1, 3, 7, 16, 35], RELEARN_MS = 10 * 60 * 1000;
  var srs = saved.srs || (saved.srs = {});
  var topicList = [];
  try { topicList = JSON.parse(($("#c2b-topics") || { textContent: "[]" }).textContent) || []; } catch (e) { topicList = []; }
  var topicName = {}; topicList.forEach(function (x) { topicName[x.id] = x.name; });
  var outline = { objectives: [], cases: [], change: null };
  try { outline = JSON.parse(($("#c2b-outline") || { textContent: "{}" }).textContent) || outline; } catch (e) { /* keep empty */ }
  outline.objectives = outline.objectives || []; outline.cases = outline.cases || [];
  cards.forEach(function (c) { c._topic = c.getAttribute("data-topic") || ""; });
  var learnable = cards.filter(function (c) { return c._correct.length > 0; });
  var session = null, lastRec = null;
  function h(s) { return String(s).replace(/[&<>"]/g, function (ch) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]; }); }
  function reduced() { return matchMedia("(prefers-reduced-motion: reduce)").matches; }

  /* Leitner boxes: right -> next box (1, 3, 7, 16, 35 days); wrong -> box 0,
     back in 10 minutes; "I guessed" -> box 1 (tomorrow). Box 3+ = mastered. */
  function dayKey(d) { d = d || new Date(); return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); }
  function todayLog() { var days = saved.days || (saved.days = {}), k = dayKey(); return days[k] || (days[k] = { a: 0, r: 0, n: 0 }); }
  function streak() {
    var days = saved.days || {}, d = new Date(), n = 0;
    if (!(days[dayKey(d)] || {}).a) d.setDate(d.getDate() - 1);        // today not started yet: count up to yesterday
    while ((days[dayKey(d)] || {}).a) { n++; d.setDate(d.getDate() - 1); }
    return n;
  }
  /* rough chance of answering right, by Leitner box; unseen = guessing level */
  var P_BOX = [0.35, 0.65, 0.78, 0.88, 0.93, 0.96], P_NEW = 0.3;
  function readiness(list) {
    var s = 0; list.forEach(function (c) { var r = srs[c._num]; s += r ? P_BOX[r.b] : P_NEW; });
    return list.length ? s / list.length : 0;
  }
  function record(c, ok, guessed) {
    var n = c._num, now = Date.now(), lg = todayLog();
    lg.a++; if (ok) lg.r++; if (!srs[n]) lg.n++;
    var s = srs[n] ? JSON.parse(JSON.stringify(srs[n])) : { b: 0, n: 0, ok: 0, bad: 0 };
    s.n++; s.last = now;
    if (ok) { s.ok++; s.b = guessed ? 1 : Math.min(5, s.b + 1); s.due = now + BOX_DAYS[s.b] * DAY; }
    else { s.bad++; s.b = 0; s.due = now + RELEARN_MS; }
    srs[n] = s; persist(); renderLearnBadge();
  }
  function onAnswered(c) {
    var r = (quiz[c._num] || {}).r; if (!r || !c._correct.length) return;
    lastRec = { n: c._num, prev: srs[c._num] ? JSON.parse(JSON.stringify(srs[c._num])) : null, ok: r === "right" };
    record(c, r === "right", false);
    if (session && session.cur === c) sessionAnswered(c, r);
  }
  function setGuessed(c, on) {
    if (!lastRec || lastRec.n !== c._num || !lastRec.ok) return;
    var lg = todayLog(); lg.a--; lg.r--; if (!lastRec.prev) lg.n--;   // the answer is recorded again below
    if (lastRec.prev) srs[c._num] = JSON.parse(JSON.stringify(lastRec.prev)); else delete srs[c._num];
    record(c, true, on);
  }
  function statsFor(list) {
    var now = Date.now(), r = { total: list.length, mastered: 0, learning: 0, fresh: 0, due: 0, weak: 0 };
    list.forEach(function (c) {
      var s = srs[c._num];
      if (!s) { r.fresh++; return; }
      if (s.b >= 3) r.mastered++; else r.learning++;
      if (s.due <= now) r.due++;
      if (s.b === 0 && s.bad > 0) r.weak++;
    });
    return r;
  }
  /* Exam-date plan: new questions are spread so every one has been seen the day
     before the exam (that day is for review only); mock exams from half-way on,
     every 3 days and on the last day. Without a date the fixed daily cap applies. */
  function planInfo() {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(saved.examDate || ""); if (!m) return null;
    var ex = new Date(+m[1], +m[2] - 1, +m[3]), t0 = new Date(); t0.setHours(0, 0, 0, 0);
    var days = Math.round((ex - t0) / DAY);                         // study days left, today included
    var st = statsFor(learnable), lg = todayLog(), freshStart = st.fresh + lg.n;
    var perDay = days > 0 ? Math.ceil(freshStart / Math.max(1, days - 1)) : 0;
    var exams = saved.exams || [], last = exams[exams.length - 1];
    var seen = (st.total - st.fresh) / Math.max(1, st.total), mockToday = !!(last && last.at >= t0.getTime());
    var mockDue = days >= 1 && !mockToday && seen >= 0.5 && (days === 1 || !last || Date.now() - last.at >= 3 * DAY);
    return { date: ex, days: days, perDay: perDay, st: st, lg: lg, seen: seen, mockDue: mockDue, mockToday: mockToday };
  }
  function newLimit() { var p = planInfo(); return p && p.days > 0 ? p.perDay : (saved.newPerDay || 20); }
  function planHTML() {
    var p = planInfo(), guide = $("a.guide-link"), today = dayKey();
    var input = '<input type="date" id="plan-date" aria-label="Exam date" min="' + today + '" value="' + h(saved.examDate || "") + '">';
    if (!p) return '<div class="plan"><div class="plan-h"><span><b>When is your exam?</b>Set the date and this page plans each day for you.</span>' + input + '</div>' +
      '<p class="plan-note">New questions get spread out so you have seen all of them a day before the exam, reviews come first, and mock exams are suggested at the right time.</p></div>';
    var when = p.date.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    var head = '<div class="plan-h"><span><b>' + (p.days > 1 ? 'Exam in ' + p.days + ' days' : p.days === 1 ? 'Exam tomorrow' : p.days === 0 ? 'Exam today' : 'Exam date passed') +
      '</b>' + h(when) + '</span>' + input + '</div>';
    if (p.days < 0) return '<div class="plan">' + head + '<p class="plan-note">Set the date of your next attempt to get a new plan.</p></div>';
    if (p.days === 0) return '<div class="plan">' + head + '<p class="plan-note">Nothing new today. Skim your mistakes' +
      (guide ? ' and the <a href="' + h(guide.getAttribute("href")) + '">study guide</a>\u2019s traps' : '') + ', then rest. Good luck!</p></div>';
    var st = p.st, left = Math.max(0, p.perDay - p.lg.n), items = [];
    if (guide && p.seen < 0.1) items.push('<li>Read the <a href="' + h(guide.getAttribute("href")) + '">study guide</a> once<small>about 30 minutes, as a map \u2014 don\u2019t memorise it</small></li>');
    items.push('<li class="' + (st.due ? '' : 'done') + '">' + (st.due ? st.due + ' review' + (st.due === 1 ? '' : 's') + ' due' : 'Reviews done') + '</li>');
    if (st.fresh) items.push('<li class="' + (left ? '' : 'done') + '">' + (left ? left + ' new question' + (left === 1 ? '' : 's') + ' left today' : 'New questions done for today') +
      '<small>' + p.perDay + ' a day keeps you on track</small></li>');
    else if (p.days > 1) items.push('<li class="done">All questions seen<small>from now on: reviews, mistakes and mock exams</small></li>');
    if (st.weak) items.push('<li>Fix ' + st.weak + ' mistake' + (st.weak === 1 ? '' : 's') + '<small>\u201cMistakes\u201d below</small></li>');
    if (p.mockDue || p.mockToday) items.push('<li class="' + (p.mockToday ? 'done' : '') + '">' + (p.mockToday ? 'Mock exam done today' : 'Take a 50-question mock exam') +
      '<small>' + (p.days === 1 ? 'last check before the exam' : 'every 3 days from half-way') + '</small></li>');
    var note = p.days === 1 ? 'Last day: reviews, mistakes and one mock exam. Sleep well tonight \u2014 it locks the answers in.' :
      p.perDay > 60 ? 'That is a lot per day. Split it into two or three sessions spread over the day.' :
      'Several short sessions beat one long one. Start with the button below.';
    return '<div class="plan">' + head + '<ol>' + items.join("") + '</ol><p class="plan-note">' + note + '</p></div>';
  }
  function renderLearnBadge() {
    var b = $(".learn-btn .badge"); if (!b) return;
    var d = statsFor(learnable).due; b.textContent = d ? (d > 99 ? "99+" : d) : "";
  }

  function shuffle(a) { for (var i = a.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), x = a[i]; a[i] = a[j]; a[j] = x; } return a; }
  function interleave(list) {          // mix topics so no two in a row share one where possible
    var buckets = {}, order = [];
    shuffle(list.slice()).forEach(function (c) { var k = c._topic || "-"; if (!buckets[k]) { buckets[k] = []; order.push(k); } buckets[k].push(c); });
    var out = [];
    while (out.length < list.length) order.forEach(function (k) { if (buckets[k].length) out.push(buckets[k].shift()); });
    return out;
  }
  function buildQueue(o) {
    var now = Date.now(), size = o.size || 20;
    var pool = learnable.filter(function (c) {
      return (!o.topic || c._topic === o.topic) && (!o.topics || o.topics.indexOf(c._topic) >= 0) &&
        (!o.nums || o.nums.indexOf(+c._num) >= 0);
    });
    if (o.kind === "weak") pool = pool.filter(function (c) { var s = srs[c._num]; return s && s.b === 0 && s.bad > 0; });
    if (o.kind === "marked") pool = pool.filter(function (c) { return !!marked[c._num]; });
    var due = [], fresh = [], later = [];
    pool.forEach(function (c) { var s = srs[c._num]; if (!s) fresh.push(c); else if (s.due <= now) due.push(c); else later.push(c); });
    var byDue = function (a, b) { return srs[a._num].due - srs[b._num].due; };
    due.sort(byDue); later.sort(byDue);
    if (o.kind === "new") return interleave(shuffle(fresh).slice(0, size));            // "extra new questions"
    // new questions per day are capped (too many at once hurts retention); topic practice is not capped
    var capLeft = (!o.kind && !o.topic && !o.topics && !o.nums) ? Math.max(0, newLimit() - todayLog().n) : Infinity;
    var q = due.slice(0, size);                                   // reviews that are due come first
    if (o.kind !== "due") q = q.concat(shuffle(fresh).slice(0, Math.min(size - q.length, capLeft)));  // then new questions
    if (o.kind !== "due" && q.length < size) q = q.concat(later.slice(0, size - q.length)); // then early reviews
    if (o.ordered) return q.sort(function (a, b) { return a._num - b._num; });   // case study: in exam order
    return interleave(q);
  }

  var sTop = $(".s-top"), sFoot = $(".s-foot");
  var sRes = $(".s-res", sFoot), sGuess = $(".s-guess", sFoot), sNext = $(".s-next", sFoot), sSkip = $(".s-skip", sFoot);
  function startSession(o) {
    var q = buildQueue(o);
    if (!q.length) { toast(o.kind === "weak" ? "No mistakes to review right now." : "Nothing to practise here right now."); return; }
    closeSheet();
    session = { q: q, i: 0, seen: 0, right: 0, wrong: 0, start: Date.now(), prevMode: mode,
                retries: {}, wrongTopics: {}, label: o.label || "Practice", opts: o };
    root.classList.add("in-session");
    if (mode !== "quiz") setMode("quiz");
    showCard();
  }
  function showCard() {
    var c = session.q[session.i];
    session.cur = c; session.answered = false;
    delete quiz[c._num]; c._active = 0; persist();
    cards.forEach(function (x) { x.classList.toggle("s-show", x === c); });
    renderCard(c); setCurrent(c);
    $(".s-count", sTop).textContent = (session.i + 1) + " / " + session.q.length;
    $(".s-track i", sTop).style.width = (session.i / session.q.length * 100) + "%";
    $(".s-label", sTop).textContent = session.label;
    sRes.textContent = ""; sRes.className = "s-res";
    sGuess.hidden = true; sGuess.setAttribute("aria-pressed", "false");
    sNext.hidden = true; sSkip.hidden = false;
    c.classList.remove("enter"); void c.offsetWidth; c.classList.add("enter");
    window.scrollTo(0, 0);
  }
  function sessionAnswered(c, r) {
    session.answered = true; session.seen++;
    if (r === "right") session.right++;
    else {
      session.wrong++;
      if (c._topic) session.wrongTopics[c._topic] = (session.wrongTopics[c._topic] || 0) + 1;
      var n = c._num; session.retries[n] = (session.retries[n] || 0) + 1;
      if (session.retries[n] <= 2) session.q.splice(Math.min(session.q.length, session.i + 4), 0, c);
    }
    sRes.textContent = r === "right" ? "Correct" : "Not quite \u2014 it comes back in a few questions";
    sRes.className = "s-res " + (r === "right" ? "ok" : "bad");
    sGuess.hidden = r !== "right"; sNext.hidden = false; sSkip.hidden = true;
    $(".s-count", sTop).textContent = (session.i + 1) + " / " + session.q.length;
    var why = $(".why", c) || $(".card-foot", c);
    if (why) setTimeout(function () {
      var b = why.getBoundingClientRect();
      if (b.bottom > innerHeight - sFoot.offsetHeight - 8) window.scrollBy({ top: b.bottom - innerHeight + sFoot.offsetHeight + 16, behavior: reduced() ? "auto" : "smooth" });
    }, 80);
  }
  function nextCard() {
    if (!session) return;
    session.i++;
    if (session.i >= session.q.length) endSession(false); else showCard();
  }
  function endSession(aborted) {
    var s = session; if (!s) return; session = null;
    root.classList.remove("in-session");
    cards.forEach(function (x) { x.classList.remove("s-show"); });
    if (s.prevMode !== mode) setMode(s.prevMode);
    applyFilter(); renderLearnBadge();
    window.scrollTo(0, 0);
    if (s.seen) openSheet(summaryHTML(s, aborted));
  }
  function fmtDur(ms) { var sec = Math.max(1, Math.round(ms / 1000)), m = Math.floor(sec / 60); return m + ":" + ("0" + (sec % 60)).slice(-2); }
  function stackHTML(st) {
    var t = Math.max(1, st.total);
    return '<div class="stack" aria-hidden="true"><i class="m" style="flex-grow:' + st.mastered / t + '"></i>' +
      '<i class="l" style="flex-grow:' + st.learning / t + '"></i><i class="n" style="flex-grow:' + st.fresh / t + '"></i></div>';
  }
  function summaryHTML(s, aborted) {
    var pct = s.seen ? Math.round(s.right / s.seen * 100) : 0, st = statsFor(learnable);
    var weak = Object.keys(s.wrongTopics).sort(function (a, b) { return s.wrongTopics[b] - s.wrongTopics[a]; }).slice(0, 3);
    var tomorrow = learnable.filter(function (c) { var x = srs[c._num]; return x && x.due <= Date.now() + DAY; }).length;
    return '<div class="sh-head"><h2>' + (aborted ? "Session ended" : "Session complete") + '</h2>' +
      '<button type="button" class="icon-btn" data-act="close" aria-label="Close">\u2715</button></div>' +
      '<div class="sum"><div class="sum-ring" style="--p:' + pct + '"><b>' + pct + '%</b><span>correct</span></div>' +
      '<div class="sum-facts"><div><b>' + s.seen + '</b> answers</div><div><b>' + s.right + '</b> right \u00b7 <b>' + s.wrong + '</b> wrong</div>' +
      '<div><b>' + fmtDur(Date.now() - s.start) + '</b> min</div><div><b>' + tomorrow + '</b> due again within a day</div></div></div>' +
      (weak.length ? '<p class="sh-sub">Needs work</p><div class="weak">' + weak.map(function (k) {
        return '<button type="button" class="btn-sec" data-act="topic" data-topic="' + h(k) + '">' + h(topicName[k] || k) + ' \u2192 practise</button>';
      }).join("") + '</div>' : "") +
      '<p class="sh-sub">Overall</p><div class="mastery"><b>' + Math.round(st.mastered / Math.max(1, st.total) * 100) + '%</b><span>mastered (' + st.mastered + ' of ' + st.total + ')</span></div>' +
      stackHTML(st) +
      '<div class="go"><button type="button" class="btn-primary" data-act="start">Another session</button>' +
      '<button type="button" class="btn-sec" data-act="open">Progress and options</button></div>';
  }
  function chipRow(label, act, values, current, unit) {
    return '<div class="sizes"><span>' + label + '</span>' + values.map(function (n) {
      return '<button type="button" class="chip" data-act="' + act + '" data-v="' + n + '" aria-pressed="' + (n === current) + '">' + n + (unit || '') + '</button>';
    }).join("") + '</div>';
  }
  function readinessHTML() {
    var est = Math.round(readiness(learnable) * 100), exams = saved.exams || [], last = exams[exams.length - 1];
    return '<div class="rd"><div class="rd-top"><span>Estimated exam score</span><b class="' + (est >= 70 ? 'ok' : '') + '">' + est + '%</b></div>' +
      '<div class="rd-bar" aria-hidden="true"><i class="' + (est >= 70 ? 'ok' : '') + '" style="width:' + est + '%"></i><span class="pass" title="Pass mark 70%"></span></div>' +
      '<div class="rd-note">Rough estimate from your answers so far \u00b7 pass mark 70%' +
      (last ? ' \u00b7 last mock exam <b>' + Math.round(last.right / last.n * 100) + '%</b>' : '') + '</div></div>';
  }
  function objWeight(o) {                 // the weight in force on the exam date (or today)
    var d = saved.examDate || dayKey(), w = o.weight || "";
    (o.weight_from || []).forEach(function (x) { if (d >= x.date) w = x.weight; });
    return w;
  }
  function topicsHTML() {
    if (!topicList.length) return "";
    var total = Math.max(1, learnable.length), sort = saved.topicSort === "weak" ? "weak" : "most";
    var score = function (ts) { return (ts.mastered + ts.learning * 0.4) / Math.max(1, ts.total) - ts.weak * 0.05; };
    var rows = topicList.map(function (x) {
      var list = learnable.filter(function (c) { return c._topic === x.id; }), ts = statsFor(list);
      return { x: x, ts: ts, share: list.length / total, score: score(ts) };
    }).filter(function (o) { return o.ts.total; });
    var order = function (list) {
      return list.slice().sort(sort === "weak" ? function (a, b) { return a.score - b.score; } : function (a, b) { return b.ts.total - a.ts.total; });
    };
    var row = function (o) {
      var ts = o.ts;
      return '<div class="topic"><span class="topic-n">' + h(o.x.name) + '<small>' + Math.round(o.share * 100) + '%</small></span>' +
        '<button type="button" data-act="topic" data-topic="' + h(o.x.id) + '">Practise</button>' +
        stackHTML(ts) + '<span class="topic-p">' + ts.total + ' questions \u00b7 ' + ts.mastered + ' mastered' +
        (ts.fresh ? ' \u00b7 ' + ts.fresh + ' new' : '') + (ts.due ? ' \u00b7 ' + ts.due + ' due' : '') +
        (ts.weak ? ' \u00b7 ' + ts.weak + ' mistakes' : '') + '</span></div>';
    };
    var top = rows.slice().sort(function (a, b) { return b.ts.total - a.ts.total; })
      .filter(function (o) { return o.ts.mastered < o.ts.total; }).slice(0, 3);
    var topShare = top.reduce(function (n, o) { return n + o.share; }, 0);
    var html = '<p class="sh-sub">' + (outline.objectives.length ? 'Learn by objective' : 'Learn by topic') + '</p>' +
      (top.length > 1 ? '<button type="button" class="btn-sec top-btn" data-act="toptopics" data-topics="' + h(top.map(function (o) { return o.x.id; }).join(",")) + '">' +
        '<b>Most-asked topics</b><small>' + h(top.map(function (o) { return o.x.name; }).join(", ")) + ' \u00b7 ' + Math.round(topShare * 100) + '% of all questions</small></button>' : '') +
      '<div class="sizes"><span>Order</span>' +
      '<button type="button" class="chip" data-act="tsort" data-v="most" aria-pressed="' + (sort === "most") + '">Most asked</button>' +
      '<button type="button" class="chip" data-act="tsort" data-v="weak" aria-pressed="' + (sort === "weak") + '">Weakest</button></div>';
    if (!outline.objectives.length) return html + '<div class="topics">' + order(rows).map(row).join("") + '</div>';
    var used = {};
    var objs = outline.objectives.map(function (ob) {
      var mine = rows.filter(function (o) { return ob.topics.indexOf(o.x.id) >= 0; });
      mine.forEach(function (o) { used[o.x.id] = 1; });
      var list = learnable.filter(function (c) { return ob.topics.indexOf(c._topic) >= 0; }), ts = statsFor(list);
      var w = objWeight(ob), mid = (parseFloat(w) + parseFloat(w.split(/[\u2013-]/)[1] || w)) / 2 || 0;
      return { ob: ob, rows: mine, ts: ts, w: w, mid: mid, score: score(ts) };
    }).filter(function (o) { return o.ts.total; });
    objs.sort(sort === "weak" ? function (a, b) { return a.score - b.score; } : function (a, b) { return b.mid - a.mid; });
    html += objs.map(function (o) {
      var ts = o.ts;
      return '<div class="obj"><div class="obj-h"><span class="obj-n">' + h(o.ob.name) + '</span>' +
        '<button type="button" data-act="obj" data-id="' + h(o.ob.id) + '">Practise</button>' +
        '<span class="obj-w">' + (o.w ? '<b>' + h(o.w) + '</b> of the exam \u00b7 ' : '') + ts.total + ' questions \u00b7 ' + ts.mastered + ' mastered' +
        (ts.weak ? ' \u00b7 ' + ts.weak + ' mistakes' : '') + '</span>' + stackHTML(ts) + '</div>' +
        order(o.rows).map(row).join("") + '</div>';
    }).join("");
    var rest = rows.filter(function (o) { return !used[o.x.id]; });
    if (rest.length) html += '<div class="obj"><div class="obj-h"><span class="obj-n">Other</span></div>' + order(rest).map(row).join("") + '</div>';
    var ch = outline.change;
    if (ch && ch.date) {
      var after = (saved.examDate || dayKey()) >= ch.date;
      html += after ? '<p class="sh-note">' + h(ch.note) + '</p>'
        : '<p class="sh-help">Weights from Microsoft\u2019s exam outline. It changes on ' + h(ch.date) +
          '. If your exam is on or after that day, set the date above and the weights switch.</p>';
    }
    if (outline.cases.length) {
      html += '<p class="sh-sub">Case studies</p><div class="cases">' + outline.cases.map(function (cs) {
        var n = learnable.filter(function (c) { return cs.questions.indexOf(+c._num) >= 0; }).length;
        return n ? '<button type="button" class="btn-sec" data-act="case" data-id="' + h(cs.id) + '"><b>' + h(cs.name) + '</b><small>' +
          (cs.sub ? h(cs.sub) + ' \u00b7 ' : '') + n + ' questions</small></button>' : '';
      }).join("") + '</div><p class="sh-help">All questions of one scenario in exam order, like the case-study block in the real exam.</p>';
    }
    return html;
  }
  function learnHTML() {
    var st = statsFor(learnable), size = saved.size || 20;
    var pctM = Math.round(st.mastered / Math.max(1, st.total) * 100);
    var marks = learnable.filter(function (c) { return !!marked[c._num]; }).length;
    var lg = todayLog(), goal = saved.goal || 30, sk = streak(), newCap = newLimit(), planned = !!planInfo();
    var capLeft = Math.max(0, newCap - lg.n), examN = Math.min(50, learnable.length), examS = Math.min(25, learnable.length);
    var html = '<div class="sh-head"><h2>Learn</h2><button type="button" class="icon-btn" data-act="close" aria-label="Close">\u2715</button></div>' +
      planHTML() +
      '<div class="today"><div class="today-ring" style="--p:' + Math.min(100, Math.round(lg.a / goal * 100)) + '">' + Math.min(999, lg.a) + '</div>' +
      '<div class="today-t"><b>' + (lg.a >= goal ? 'Daily goal reached' : (goal - lg.a) + ' answers to today\u2019s goal') + '</b>' +
      '<span>' + lg.a + ' / ' + goal + ' today' + (lg.a ? ' \u00b7 ' + Math.round(lg.r / lg.a * 100) + '% right' : '') + ' \u00b7 ' +
      (sk ? sk + '-day streak' : 'start a streak today') + '</span></div></div>' +
      readinessHTML() +
      '<div class="mastery"><b>' + pctM + '%</b><span>mastered \u00b7 ' + st.mastered + ' of ' + st.total + ' questions</span></div>' +
      stackHTML(st) +
      '<div class="legend2"><span><i style="background:var(--ok)"></i>Mastered ' + st.mastered + '</span>' +
      '<span><i style="background:var(--accent)"></i>Learning ' + st.learning + '</span>' +
      '<span><i style="background:var(--border-strong)"></i>New ' + st.fresh + '</span></div>' +
      '<div class="nums"><div><b>' + st.due + '</b><span>due now</span></div><div><b>' + st.fresh + '</b><span>new</span></div>' +
      '<div><b>' + st.weak + '</b><span>mistakes</span></div></div>' +
      '<div class="sizes"><span>Questions per session</span>' + [10, 20, 50].map(function (n) {
        return '<button type="button" class="chip" data-act="size" data-size="' + n + '" aria-pressed="' + (n === size) + '">' + n + '</button>';
      }).join("") + '</div>' +
      '<div class="go"><button type="button" class="btn-primary" data-act="start">Start session' +
      '<small>' + (st.due ? Math.min(st.due, size) + ' due review' + (st.due === 1 ? '' : 's') + (st.fresh && capLeft ? ', then new questions' : '') :
        (st.fresh && capLeft ? 'up to ' + Math.min(capLeft, size) + ' new questions, topics mixed' : (st.fresh ? 'daily new limit reached \u2014 early reviews' : 'early reviews'))) + '</small></button>' +
      '<div class="row2"><button type="button" class="btn-sec" data-act="weak"' + (st.weak ? '' : ' disabled') + '>Mistakes (' + st.weak + ')</button>' +
      '<button type="button" class="btn-sec" data-act="marked"' + (marks ? '' : ' disabled') + '>Marked (' + marks + ')</button></div>' +
      (st.fresh && !capLeft ? '<button type="button" class="btn-sec" data-act="extra">Extra new questions (beyond today\u2019s ' + newCap + ')</button>' : '') + '</div>' +
      topicsHTML() +
      '<p class="sh-sub">Mock exam \u00b7 exam conditions</p>' +
      '<div class="row2"><button type="button" class="btn-sec exam-btn" data-act="exam" data-n="' + examS + '"><b>' + examS + ' questions</b><small>' + examS * 2 + ' min</small></button>' +
      '<button type="button" class="btn-sec exam-btn" data-act="exam" data-n="' + examN + '"><b>' + examN + ' questions</b><small>' + examN * 2 + ' min</small></button></div>' +
      '<p class="sh-help">Timed, no feedback until you finish, questions spread over the topics like the real exam. Every answer also counts for your reviews.</p>';
    var ios = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (ios && !navigator.standalone)
      html += '<p class="sh-note">On iPhone, Safari can delete saved progress after 7 days without a visit. Add this page to the Home Screen (Share \u2192 Add to Home Screen) to keep it, and back it up now and then.</p>';
    html += '<p class="sh-sub">Settings</p>' + chipRow("Daily goal", "goal", [15, 30, 60], goal, "") +
      (planned ? '<div class="sizes"><span>New questions per day: <b>' + newCap + '</b>, set by your exam date</span></div>' :
        chipRow("New questions per day", "newcap", [10, 20, 40], newCap, ""));
    html += '<div class="sh-foot"><button type="button" data-act="backup">Back up progress</button>' +
      '<button type="button" data-act="restore">Restore</button><button type="button" data-act="reset">Reset learning</button></div>' +
      '<p class="sh-help">How it works: questions you get right come back after 1, 3, 7, 16 and 35 days; ' +
      'mistakes come back in the same session and again soon after. Use \u201cI guessed\u201d when you were lucky. ' +
      'Questions from 7-day reviews on count as mastered.</p>';
    return html;
  }

  var wrap = $(".sheet-wrap"), sheetBody = $(".sheet-body"), sheetLast = null;
  function openSheet(html) {
    sheetBody.innerHTML = html;
    if (wrap.hidden) { sheetLast = document.activeElement; wrap.hidden = false; void wrap.offsetWidth; }
    wrap.classList.add("open"); root.classList.add("sheet-open");
    var f = $("[data-act=start], [data-act=close]", sheetBody); if (f) f.focus({ preventScroll: true });
  }
  function closeSheet() {
    if (wrap.hidden) return false;
    wrap.classList.remove("open"); root.classList.remove("sheet-open");
    setTimeout(function () { if (!wrap.classList.contains("open")) wrap.hidden = true; }, 220);
    if (sheetLast && sheetLast.focus) sheetLast.focus({ preventScroll: true });
    return true;
  }
  wrap.addEventListener("click", function (e) {
    if (e.target === wrap) { closeSheet(); return; }
    var b = e.target.closest("[data-act]"); if (!b) return;
    var act = b.getAttribute("data-act"), size = saved.size || 20;
    if (act === "close") closeSheet();
    else if (act === "open") openSheet(learnHTML());
    else if (act === "size") { saved.size = +b.getAttribute("data-size"); persist(); openSheet(learnHTML()); }
    else if (act === "start") startSession({ size: size, label: "Practice" });
    else if (act === "extra") startSession({ kind: "new", size: size, label: "New questions" });
    else if (act === "goal") { saved.goal = +b.getAttribute("data-v"); persist(); openSheet(learnHTML()); }
    else if (act === "newcap") { saved.newPerDay = +b.getAttribute("data-v"); persist(); openSheet(learnHTML()); }
    else if (act === "exam") startExam(+b.getAttribute("data-n"));
    else if (act === "e-jump") { closeSheet(); examGo(+b.getAttribute("data-i") - session.i); }
    else if (act === "e-finish") { closeSheet(); finishExam(false); }
    else if (act === "review") { closeSheet(); setMode("quiz"); setFilter("wrong"); window.scrollTo(0, 0); }
    else if (act === "weak") startSession({ kind: "weak", size: 200, label: "Mistakes" });
    else if (act === "marked") startSession({ kind: "marked", size: 200, label: "Marked questions" });
    else if (act === "tsort") { saved.topicSort = b.getAttribute("data-v"); persist(); openSheet(learnHTML()); }
    else if (act === "obj") {
      var ob = outline.objectives.filter(function (x) { return x.id === b.getAttribute("data-id"); })[0];
      if (ob) startSession({ topics: ob.topics, size: size, label: ob.name });
    }
    else if (act === "case") {
      var cs = outline.cases.filter(function (x) { return x.id === b.getAttribute("data-id"); })[0];
      if (cs) startSession({ nums: cs.questions, size: 200, ordered: true, label: cs.name });
    }
    else if (act === "toptopics") startSession({ topics: b.getAttribute("data-topics").split(","), size: size, label: "Most-asked topics" });
    else if (act === "topic") { var id = b.getAttribute("data-topic"); startSession({ topic: id, size: size, label: topicName[id] || "Topic" }); }
    else if (act === "backup") backup();
    else if (act === "restore") $("#restore-file").click();
    else if (act === "reset") {
      if (!confirm("Delete all learning progress and quiz answers for this exam? Marks stay.")) return;
      delete saved.srs; delete saved.quiz; persist(); location.reload();
    }
  });
  wrap.addEventListener("change", function (e) {
    if (e.target.id !== "plan-date") return;
    var v = e.target.value;
    if (/^\d{4}-\d{2}-\d{2}$/.test(v)) saved.examDate = v; else delete saved.examDate;
    persist(); openSheet(learnHTML());
  });
  $("#learn").addEventListener("click", function () { openSheet(learnHTML()); });
  $(".s-close", sTop).addEventListener("click", function () {
    if (session && session.kind === "exam") abortExam(); else endSession(true);
  });
  sNext.addEventListener("click", nextCard);
  sSkip.addEventListener("click", nextCard);
  sGuess.addEventListener("click", function () {
    var on = sGuess.getAttribute("aria-pressed") !== "true";
    sGuess.setAttribute("aria-pressed", on ? "true" : "false");
    if (session && session.cur) setGuessed(session.cur, on);
  });

  function backup() {
    var data = JSON.stringify({ app: "c2b-progress", key: KEY, at: new Date().toISOString(), saved: saved });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([data], { type: "application/json" }));
    a.download = "progress-" + KEY.replace(/^c2b:/, "").replace(/[^\w.-]+/g, "_") + ".json";
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
    toast("Progress saved as a file");
  }
  $("#restore-file").addEventListener("change", function (e) {
    var f = e.target.files && e.target.files[0]; if (!f) return;
    var rd = new FileReader();
    rd.onload = function () {
      try {
        var d = JSON.parse(rd.result);
        if (!d || d.app !== "c2b-progress" || !d.saved) throw new Error("not a progress file");
        if (d.key !== KEY && !confirm("This backup is from another exam. Restore anyway?")) return;
        localStorage.setItem(KEY, JSON.stringify(d.saved)); location.reload();
      } catch (err) { toast("Could not restore: " + err.message); }
    };
    rd.readAsText(f); e.target.value = "";
  });

  var toastEl = $(".toast"), toastT;
  function toast(msg) {
    toastEl.textContent = msg; toastEl.classList.add("show");
    clearTimeout(toastT); toastT = setTimeout(function () { toastEl.classList.remove("show"); }, 2800);
  }

  /* ── Mock exam: timed, no feedback until the end ─────────────────────── */
  var eTime = $(".e-time", sTop), ePrev = $(".e-prev", sFoot), eNext = $(".e-next", sFoot),
      eFlag = $(".e-flag", sFoot), eOver = $(".e-over", sFoot);
  function answeredOf(c) {
    var st = quiz[c._num] || {};
    return c._dd ? (st.m || []).some(function (v) { return v !== undefined && v !== null; }) : (st.p || []).length > 0;
  }
  function startExam(n) {
    var pool = learnable.slice(); n = Math.min(n, pool.length);
    var byT = {}, pickList = [];
    pool.forEach(function (c) { var k = c._topic || "-"; (byT[k] = byT[k] || []).push(c); });
    Object.keys(byT).forEach(function (k) {               // topics in proportion, like the real exam
      pickList = pickList.concat(shuffle(byT[k].slice()).slice(0, Math.round(n * byT[k].length / pool.length)));
    });
    var rest = shuffle(pool.filter(function (c) { return pickList.indexOf(c) < 0; }));
    while (pickList.length < n && rest.length) pickList.push(rest.pop());
    pickList = shuffle(pickList).slice(0, n);
    pickList.forEach(function (c) { delete quiz[c._num]; c._active = 0; });
    persist(); closeSheet();
    session = { kind: "exam", q: pickList, i: 0, start: Date.now(), end: Date.now() + n * 120000,
                flags: {}, prevMode: mode, label: "Mock exam" };
    root.classList.add("in-session", "exam-mode");
    if (mode !== "quiz") setMode("quiz");
    showExamCard();
    session.timer = setInterval(examTick, 1000); examTick();
  }
  function showExamCard() {
    var c = session.q[session.i]; session.cur = c;
    cards.forEach(function (x) { x.classList.toggle("s-show", x === c); });
    renderCard(c); setCurrent(c); window.scrollTo(0, 0);
    examUpdate();
  }
  function examUpdate() {
    if (!session || session.kind !== "exam") return;
    var done = session.q.filter(answeredOf).length, last = session.i === session.q.length - 1;
    $(".s-count", sTop).textContent = (session.i + 1) + " / " + session.q.length;
    $(".s-track i", sTop).style.width = (done / session.q.length * 100) + "%";
    $(".s-label", sTop).textContent = "Mock exam · " + done + " answered";
    eFlag.setAttribute("aria-pressed", session.flags[session.cur._num] ? "true" : "false");
    ePrev.disabled = session.i === 0;
    eNext.textContent = last ? "Finish…" : "Next";
  }
  function examTick() {
    if (!session || session.kind !== "exam") return;
    var left = Math.max(0, session.end - Date.now()), s = Math.ceil(left / 1000);
    eTime.textContent = Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2);
    eTime.classList.toggle("low", left < 5 * 60000);
    if (left <= 0) finishExam(true);
  }
  function examGo(step) {
    if (!session || session.kind !== "exam") return;
    var i = session.i + step;
    if (i >= session.q.length) { examOverview(); return; }
    session.i = Math.max(0, i); showExamCard();
  }
  function examOverview() {
    var open = session.q.filter(function (c) { return !answeredOf(c); }).length;
    var flagged = Object.keys(session.flags).filter(function (k) { return session.flags[k]; }).length;
    openSheet('<div class="sh-head"><h2>Overview</h2><button type="button" class="icon-btn" data-act="close" aria-label="Back to the question">✕</button></div>' +
      '<p class="sh-help" style="margin-top:0">' + (session.q.length - open) + ' answered · ' + open + ' open · ' + flagged + ' flagged · time left ' + eTime.textContent + '</p>' +
      '<div class="e-grid">' + session.q.map(function (c, i) {
        return '<button type="button" data-act="e-jump" data-i="' + i + '" class="' + (answeredOf(c) ? 'done ' : '') +
          (session.flags[c._num] ? 'flag ' : '') + (i === session.i ? 'cur' : '') + '">' + (i + 1) + '</button>';
      }).join("") + '</div>' +
      '<div class="go"><button type="button" class="btn-primary" data-act="e-finish">Finish exam' +
      (open ? '<small>' + open + ' question' + (open === 1 ? '' : 's') + ' still open</small>' : '') + '</button>' +
      '<button type="button" class="btn-sec" data-act="close">Back to the question</button></div>');
  }
  function finishExam(timeUp) {
    var s = session; if (!s || s.kind !== "exam") return;
    if (!timeUp) {
      var open = s.q.filter(function (c) { return !answeredOf(c); }).length;
      if (open && !confirm(open + " question" + (open === 1 ? " is" : "s are") + " still open. Finish anyway?")) return;
    }
    clearInterval(s.timer);
    var right = 0, byTopic = {};
    s.q.forEach(function (c) {
      var st = quiz[c._num] || (quiz[c._num] = {}), ok;
      if (c._dd) { st.m = st.m || []; ok = c._dd.answer.every(function (v, i) { return st.m[i] === v; }); }
      else { st.p = st.p || []; ok = st.p.slice().sort().join(",") === c._correct.slice().sort().join(","); }
      st.r = ok ? "right" : "wrong"; if (ok) right++;
      var k = c._topic || "-", tt = byTopic[k] || (byTopic[k] = { r: 0, n: 0 }); tt.n++; if (ok) tt.r++;
      record(c, ok, false);
    });
    var res = { at: Date.now(), n: s.q.length, right: right, secs: Math.round((Math.min(Date.now(), s.end) - s.start) / 1000), timeUp: !!timeUp };
    var exams = saved.exams || (saved.exams = []); exams.push(res); if (exams.length > 30) exams.shift();
    persist();
    session = null;
    root.classList.remove("in-session", "exam-mode");
    cards.forEach(function (x) { x.classList.remove("s-show"); });
    if (s.prevMode !== mode) setMode(s.prevMode);
    cards.forEach(function (c) { renderCard(c); });
    updateScore(); updateCounts(); applyFilter(); renderLearnBadge();
    window.scrollTo(0, 0);
    openSheet(examSummaryHTML(res, byTopic));
  }
  function abortExam() {
    var s = session; if (!s) return;
    if (!confirm("Leave the mock exam? Your answers in it are discarded.")) return;
    clearInterval(s.timer);
    s.q.forEach(function (c) { delete quiz[c._num]; });
    persist(); session = null;
    root.classList.remove("in-session", "exam-mode");
    cards.forEach(function (x) { x.classList.remove("s-show"); renderCard(x); });
    if (s.prevMode !== mode) setMode(s.prevMode);
    applyFilter(); window.scrollTo(0, 0);
  }
  function examSummaryHTML(res, byTopic) {
    var pct = Math.round(res.right / res.n * 100), pass = pct >= 70, prev = (saved.exams || []).slice(-6, -1);
    var topics = Object.keys(byTopic).map(function (k) { return { k: k, r: byTopic[k].r, n: byTopic[k].n }; })
      .sort(function (a, b) { return a.r / a.n - b.r / b.n; });
    var weakest = topics.length && topics[0].k !== "-" && topics[0].r < topics[0].n ? topics[0].k : "";
    return '<div class="sh-head"><h2>' + (res.timeUp ? "Time is up" : "Mock exam finished") + '</h2>' +
      '<button type="button" class="icon-btn" data-act="close" aria-label="Close">✕</button></div>' +
      '<div class="sum"><div class="sum-ring ' + (pass ? '' : 'fail') + '" style="--p:' + pct + '"><b>' + pct + '%</b><span>' + (pass ? 'pass' : 'below 70%') + '</span></div>' +
      '<div class="sum-facts"><div><b>' + res.right + '</b> of <b>' + res.n + '</b> right</div>' +
      '<div><b>' + fmtDur(res.secs * 1000) + '</b> min used</div>' +
      (prev.length ? '<div>Earlier: ' + prev.map(function (x) { return Math.round(x.right / x.n * 100) + '%'; }).join(' · ') + '</div>' : '') +
      '<div>' + (pass ? 'Above the pass mark.' : 'Below the 70% pass mark.') + '</div></div></div>' +
      (topics.length > 1 || (topics[0] && topics[0].k !== "-") ? '<p class="sh-sub">By topic · weakest first</p>' + topics.map(function (x) {
        var p = Math.round(x.r / x.n * 100);
        return '<div class="topic"><span class="topic-n">' + h(topicName[x.k] || "Other") + '</span><span class="topic-p" style="grid-row:1;grid-column:2">' + x.r + ' / ' + x.n + '</span>' +
          '<div class="rd-bar small"><i class="' + (p >= 70 ? 'ok' : 'bad') + '" style="width:' + p + '%"></i><span class="pass"></span></div></div>';
      }).join("") : '') +
      '<div class="go" style="margin-top:16px">' + (res.right < res.n ? '<button type="button" class="btn-primary" data-act="review">Review the ' + (res.n - res.right) + ' mistake' + (res.n - res.right === 1 ? '' : 's') + '<small>with the rule for each</small></button>' : '') +
      (weakest ? '<button type="button" class="btn-sec" data-act="topic" data-topic="' + h(weakest) + '">Practise ' + h(topicName[weakest] || weakest) + '</button>' : '') +
      '<button type="button" class="btn-sec" data-act="open">Progress and options</button></div>';
  }
  ePrev.addEventListener("click", function () { examGo(-1); });
  eNext.addEventListener("click", function () { examGo(1); });
  eOver.addEventListener("click", examOverview);
  eFlag.addEventListener("click", function () {
    var n = session.cur._num; session.flags[n] = !session.flags[n]; examUpdate();
  });

  /* keyboard inside a session; Esc closes the sheet */
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && closeSheet()) { e.stopImmediatePropagation(); return; }
    if (!session || e.ctrlKey || e.metaKey || e.altKey) return;
    if (/^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(e.target.tagName) && (e.key === "Enter" || e.key === " ")) return;
    var k = e.key.toLowerCase();
    if (session.kind === "exam") {
      if (e.key === "Escape") { e.stopImmediatePropagation(); examOverview(); }
      else if (k === "arrowright" || k === "enter" || k === "n") { e.preventDefault(); e.stopImmediatePropagation(); examGo(1); }
      else if (k === "arrowleft" || k === "p") { e.stopImmediatePropagation(); examGo(-1); }
      else if (k === "f") { e.stopImmediatePropagation(); eFlag.click(); }
      else if (k === "j" || k === "k") e.stopImmediatePropagation();
      return;
    }
    if (e.key === "Escape") { e.stopImmediatePropagation(); endSession(true); }
    else if (session.answered && (k === "enter" || k === " " || k === "n" || k === "arrowright")) { e.preventDefault(); e.stopImmediatePropagation(); nextCard(); }
    else if (k === "g" && session.answered && !sGuess.hidden) { e.stopImmediatePropagation(); sGuess.click(); }
    else if (k === "j" || k === "k") e.stopImmediatePropagation();
  }, true);

  /* toolbar height for sticky offsets */
  var tb = $(".toolbar");
  function measure() { root.style.setProperty("--tb-h", tb.offsetHeight + "px"); }
  measure(); window.addEventListener("resize", measure);

  cards.forEach(function (c) { renderMark(c); });
  setMode(mode);
  setFilter("all");
  renderLearnBadge();
  requestAnimationFrame(function () { requestAnimationFrame(function () { root.classList.add("ready"); }); });
})();
"""

_ICONS = {
    "search": '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    "star":   '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3.6 2.6 5.3 5.8.8-4.2 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z"/></svg>',
    "check":  '<svg class="icon i-check" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.2 4.2L19 7"/></svg>',
    "x":      '<svg class="icon i-x" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    "theme":  '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v17a8.5 8.5 0 0 0 0-17z" fill="currentColor" stroke="none"/></svg>',
    "grid":   '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="6" height="6" rx="1.5"/><rect x="14" y="4" width="6" height="6" rx="1.5"/><rect x="4" y="14" width="6" height="6" rx="1.5"/><rect x="14" y="14" width="6" height="6" rx="1.5"/></svg>',
    "retry":  '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" style="width:14px;height:14px"><path d="M4 12a8 8 0 1 0 2.6-5.9"/><path d="M4 4v4.5h4.5"/></svg>',
    "learn":  '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 3 8.5l9 4.5 9-4.5z"/><path d="M7 10.6V15c0 1.4 2.2 2.8 5 2.8s5-1.4 5-2.8v-4.4"/></svg>',
    "close":  '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    "image":  '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" style="width:14px;height:14px"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m20.5 16-4.8-4.8L6 20"/></svg>',
}


def _image_mime(data: bytes) -> str:
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.lstrip()[:5] in (b"<?xml", b"<svg ") or b"<svg" in data[:256]:
        return "image/svg+xml"
    return "application/octet-stream"


# ---------------------------------------------------------------------------
# Interactive answer areas (drag and drop)
# ---------------------------------------------------------------------------
# cert2brain shows drag-and-drop questions as an image plus every possible
# combination as answer options. Both kinds are rebuilt as real drag-and-drop
# tasks on the HTML page:
#   matching  "Requirement: Solution" lines; requirements and the solution pool
#             are read from the option texts themselves (no image needed)
#   ordering  "Sequence: 3, 1, 2, 4"; the numbered steps only exist in the
#             image and are read with the Windows built-in OCR engine

_OCR_PS = r"""
param([string]$ListFile)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
    $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op))
    $null = $task.Wait(-1); $task.Result
}
$lang = [Windows.Globalization.Language]::new('en-US')
if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
} else {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
$out = @()
foreach ($path in Get-Content -LiteralPath $ListFile -Encoding UTF8) {
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $words = @()
        foreach ($line in $res.Lines) { foreach ($w in $line.Words) {
            $r = $w.BoundingRect
            $words += [pscustomobject]@{ t = $w.Text; x = [int]$r.X; y = [int]$r.Y; w = [int]$r.Width; h = [int]$r.Height }
        } }
        $out += [pscustomobject]@{ ok = $true; width = $bitmap.PixelWidth; words = $words }
        $stream.Dispose()
    } catch {
        $out += [pscustomobject]@{ ok = $false; width = 0; words = @() }
    }
}
ConvertTo-Json -InputObject @($out) -Depth 5 -Compress
"""


def ocr_images(images: list) -> list:
    """OCR several images in one PowerShell run (Windows 10/11 only).
    Returns one {"ok", "width", "words": [{t,x,y,w,h}]} per image, or [] if
    OCR is not available."""
    import json, subprocess, tempfile
    if sys.platform != "win32" or not images:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for i, data in enumerate(images):
            p = Path(tmp) / f"img{i}.png"
            p.write_bytes(data)
            paths.append(str(p))
        script = Path(tmp) / "ocr.ps1"
        script.write_text(_OCR_PS, encoding="utf-8-sig")
        lst = Path(tmp) / "list.txt"
        lst.write_text("\n".join(paths), encoding="utf-8-sig")
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(script), str(lst)],
                capture_output=True, text=True, encoding="utf-8", timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            res = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else []
        except Exception:
            return []
    if isinstance(res, dict):
        res = [res]
    return res if len(res) == len(images) else []


_OCR_FIXES = [
    (re.compile(r"\bA1\b"), "AI"),                       # "Azure A1 Search"
    (re.compile(r"(?<=[a-z,] )With\b"), "with"),         # capitalised mid-sentence
    (re.compile(r"\s+([.,;:)])"), r"\1"),
    (re.compile(r"\(\s+"), "("),
]


def extract_steps(ocr: dict, needed: int):
    """Numbered action boxes -> (title, [step texts]) in top-to-bottom order,
    or None when the layout doesn't look right. Box numbers are positional
    (the OCR often misses the small digits); a step ends at a full stop, so
    steps that wrap onto two lines stay together."""
    words = [w for w in ocr.get("words") or []
             if not re.search(r"cert2brain|^www\.", w["t"], re.I)]
    width = ocr.get("width") or 1
    # drop the box numbers on the far left
    words = [w for w in words if not (re.fullmatch(r"[0-9Il|]{1,2}", w["t"]) and w["x"] < width * 0.12)]
    if not words:
        return None
    # group words into lines by vertical centre
    words.sort(key=lambda w: (w["y"] + w["h"] / 2, w["x"]))
    lines = []
    for w in words:
        cy = w["y"] + w["h"] / 2
        if lines and abs(lines[-1]["cy"] - cy) < max(w["h"], lines[-1]["h"]) * 0.6:
            lines[-1]["words"].append(w)
        else:
            lines.append({"cy": cy, "h": w["h"], "words": [w]})
    texts = [" ".join(x["t"] for x in sorted(l["words"], key=lambda w: w["x"])) for l in lines]
    title = ""
    if texts and not texts[0].rstrip().endswith("."):
        title = texts.pop(0)
    steps, cur = [], []
    for t in texts:
        cur.append(t)
        if t.rstrip().endswith("."):
            steps.append(" ".join(cur)); cur = []
    if cur:
        steps.append(" ".join(cur))
    cleaned = []
    for s in steps:
        for rx, rep in _OCR_FIXES:
            s = rx.sub(rep, s)
        cleaned.append(" ".join(s.split()))
    if len(cleaned) < needed or any(len(s) < 3 for s in cleaned):
        return None
    return title, cleaned


def _sequence(answer_text: str):
    m = re.fullmatch(r"\s*Sequence:\s*([\d,\s]+)\s*", answer_text or "")
    return [int(x) for x in re.findall(r"\d+", m.group(1))] if m else None


def add_exhibit_steps(questions: list) -> int:
    """Read the steps of ordering questions from their exhibit (OCR) and store
    them as q["steps"] / q["steps_title"]. Returns how many were read."""
    todo = []
    for q in questions:
        seqs = [_sequence(a) for a in q.get("answers") or []]
        if q.get("steps") or not q.get("image_bytes") or not seqs or None in seqs:
            continue
        todo.append((q, max(max(s) for s in seqs if s)))
    if not todo:
        return 0
    results = ocr_images([q["image_bytes"] for q, _ in todo])
    done = 0
    for (q, needed), res in zip(todo, results):
        got = extract_steps(res, needed) if res.get("ok") else None
        if got:
            q["steps_title"], q["steps"] = got
            done += 1
    return done


def parse_matching(q: dict):
    """Options like 'Req A: Sol 1 \\n Req B: Sol 2' -> matching task, or None.
    Requirements are the parts every option shares; the pool is every
    solution that appears in any option (in a fixed shuffled order, so the
    pool never gives away the correct option's order)."""
    import random
    answers = q.get("answers") or []
    correct = q.get("correct_idx") or []
    if len(answers) < 3 or len(correct) != 1:
        return None
    rows = [[l.strip() for l in a.split("\n") if l.strip()] for a in answers]
    n = len(rows[0])
    if n < 2 or any(len(r) != n for r in rows):
        return None
    reqs, sols = [], []          # sols[option][line]
    for i in range(n):
        first = rows[0][i]
        cut = None
        for p in range(len(first) - 1, 0, -1):
            if first[p] == ":" and all(r[i][:p + 1] == first[:p + 1] for r in rows):
                cut = p
                break
        if cut is None:
            return None
        reqs.append(first[:cut].strip())
        for k, r in enumerate(rows):
            if i == 0:
                sols.append([])
            sols[k].append(r[i][cut + 1:].strip())
    # the correct option must be complete; an empty slot in a wrong option
    # (a gap on the site itself, e.g. AB-620 Q103) just adds nothing to the pool
    if any(not s for s in sols[correct[0]]) or any(not r for r in reqs):
        return None
    key = lambda s: s.rstrip(". ").lower()
    pool, index = [], {}
    for opt in sols:
        for s in opt:
            if s and key(s) not in index:
                index[key(s)] = len(pool)
                pool.append(s.rstrip())
    order = list(range(len(pool)))
    random.Random(f"{q.get('num')}|{len(pool)}").shuffle(order)
    pool = [pool[i] for i in order]
    pos = {key(s): i for i, s in enumerate(pool)}
    answer = [pos[key(s)] for s in sols[correct[0]]]
    return {"reqs": reqs, "pool": pool, "answer": answer}


def parse_ordering(q: dict):
    steps = q.get("steps") or []
    correct = q.get("correct_idx") or []
    seq = _sequence(q["answers"][correct[0]]) if len(correct) == 1 else None
    if not steps or not seq or max(seq) > len(steps):
        return None
    return {"title": q.get("steps_title") or "Actions", "steps": steps, "answer": seq}


def _dd_html(q: dict, kind: str, data: dict, esc, img_src: str) -> tuple:
    """Markup for a drag-and-drop task -> (body_html, footer_html).
    Slots are pre-filled with the correct answer, so the page still reads as
    an answer sheet without JavaScript (and when printed)."""
    import json
    n = q["num"]
    if kind == "match":
        tiles = [(i, s) for i, s in enumerate(data["pool"])]
        pool_h, area_h = "Solutions", "Answer area"
        rows = "".join(
            f'<div class="dd-row"><div class="dd-req">{esc(r)}</div>'
            f'<div class="slot filled is-ok" data-i="{i}">'
            f'<span class="slot-v" data-ph="Drop a solution here">{esc(data["pool"][data["answer"][i]])}</span><span class="slot-key"></span></div></div>'
            for i, r in enumerate(data["reqs"]))
        area = f'<div class="dd-rows">{rows}</div>'
        hint = "Drag a solution onto each requirement, or click a slot and then a solution. Solutions can be used more than once."
        key = ""
    else:
        tiles = [(i + 1, s) for i, s in enumerate(data["steps"])]
        pool_h, area_h = data["title"], f"Answer area · {len(data['answer'])} steps in order"
        slots = "".join(
            f'<li class="slot filled is-ok" data-i="{i}">'
            f'<span class="slot-v" data-ph="Drop a step here">{esc(data["steps"][v - 1])}</span><span class="slot-key"></span></li>'
            for i, v in enumerate(data["answer"]))
        area = f'<ol class="dd-slots">{slots}</ol>'
        extra = len(data["steps"]) - len(data["answer"])
        hint = ("Drag the actions into order, or click them in sequence. Drag between slots to swap."
                + (f" {extra} action{'s are' if extra > 1 else ' is'} not needed." if extra > 0 else ""))
        order_txt = " → ".join(map(str, data["answer"]))
        key = f'<span class="key">Order <b>{esc(order_txt)}</b></span>'
    tiles_html = "".join(
        f'<div class="tile" role="button" tabindex="-1" aria-disabled="true" draggable="false" data-v="{v}">'
        f'<span class="tile-k">{k}</span><span class="tile-t">{esc(s)}</span></div>'
        for k, (v, s) in enumerate(tiles, 1))
    body = (
        f'<div class="dd" data-kind="{kind}" data-answer="{esc(json.dumps(data["answer"]))}">'
        f'<div class="dd-pool"><div class="dd-h">{esc(pool_h)}</div>{tiles_html}</div>'
        f'<div class="dd-area"><div class="dd-h">{esc(area_h)}</div>{area}</div></div>'
    )
    orig = ""
    if img_src:
        orig = (f'<button type="button" class="zoom orig" aria-label="Show the original exhibit for question {n}">'
                f'<img src="{img_src}" alt="Original exhibit for question {n}" loading="lazy" decoding="async" hidden>'
                'Original exhibit</button>')
    foot = (f'<footer class="card-foot dd-foot">{key}<span class="hint">{esc(hint)}</span>'
            f'<span class="dd-actions">{orig}'
            f'<button type="button" class="dd-check" disabled>Check</button>'
            f'<button type="button" class="retry">{_ICONS["retry"]}Try again</button></span></footer>')
    return body, foot


def _paragraphs(text) -> str:
    """Blank lines split paragraphs; single line breaks stay inside one."""
    import html as _html
    parts = [p.strip("\n") for p in re.split(r"\n[ \t\u00a0]*\n+", str(text or "").strip())]
    return "".join(f"<p>{_html.escape(p)}</p>" for p in parts if p.strip()) or "<p></p>"


def _md_bold(s, esc) -> str:
    """Escape, then turn **bold** into <strong>."""
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc(s))


def _touch_icon_png(size: int = 180) -> bytes:
    """Home-screen icon: white check mark on the accent blue (no Pillow needed)."""
    import struct, zlib
    bg, fg = (31, 95, 214), (255, 255, 255)
    pts = [(0.27 * size, 0.53 * size), (0.43 * size, 0.69 * size), (0.75 * size, 0.33 * size)]
    half = 0.045 * size

    def seg(px, py, a, b):
        (ax, ay), (bx, by) = a, b
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5

    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            d = min(seg(x + .5, y + .5, pts[0], pts[1]), seg(x + .5, y + .5, pts[1], pts[2]))
            a = max(0.0, min(1.0, half - d + 0.5))
            raw += bytes(int(bg[i] + (fg[i] - bg[i]) * a) for i in range(3))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def build_html(questions: list, exam_name: str, out_path: Path,
               provider: str = "", partial: bool = False, rules: dict | None = None,
               back_link: str = "", icon_href: str = "", guide_link: str = "") -> Path:
    """Write the exam as a single, self-contained HTML study page.
    rules     optional {"topics": [{id, name, questions}], "rules": [{when, answer, questions}]}
              -> "rule to remember" after each answer + progress per topic
    back_link optional link back to a catalogue page (private site)
    icon_href optional home-screen icon URL (default: embedded PNG)
    guide_link optional link to a study guide page for this exam"""
    import base64
    import json
    import html as _html

    def esc(s) -> str:
        return _html.escape(str(s or ""), quote=True)

    topic_of, rules_by_q, topic_list = {}, {}, []
    for tp in (rules or {}).get("topics", []):
        topic_list.append({"id": tp["id"], "name": tp["name"]})
        for qn in tp.get("questions", []):
            topic_of[qn] = tp["id"]
    topic_names = {tp["id"]: tp["name"] for tp in topic_list}
    for rl in (rules or {}).get("rules", []):
        for qn in rl.get("questions", []):
            rules_by_q.setdefault(qn, []).append(rl)
    if not icon_href:
        icon_href = "data:image/png;base64," + base64.b64encode(_touch_icon_png()).decode("ascii")

    add_exhibit_steps(questions)          # OCR ordering exhibits (Windows)
    now        = datetime.datetime.now()
    total      = len(questions)
    with_ans   = sum(1 for q in questions if q.get("correct_idx"))
    with_img   = sum(1 for q in questions if q.get("image_bytes"))
    multi_n    = sum(1 for q in questions if len(q.get("correct_idx") or []) > 1)
    noans_n    = total - with_ans

    cards, nav = [], []
    for q in questions:
        n       = q["num"]
        correct = sorted(set(q.get("correct_idx") or []))
        answers = q.get("answers") or []
        letters = [LETTERS[i] if i < len(LETTERS) else str(i + 1) for i in range(len(answers))]
        img     = q.get("image_bytes")
        src     = f"data:{_image_mime(img)};base64,{base64.b64encode(img).decode('ascii')}" if img else ""

        # drag-and-drop tasks replace the exhibit image and the combined options
        dd_kind, dd = None, None
        if len(correct) == 1:
            dd = parse_matching(q)
            dd_kind = "match" if dd else None
            if not dd:
                dd = parse_ordering(q)
                dd_kind = "order" if dd else None

        tags = []
        if len(correct) > 1:
            tags.append(f'<span class="tag multi">Choose {len(correct)}</span>')
        if dd_kind == "match":
            tags.append('<span class="tag dd-tag">Drag and drop</span>')
        elif dd_kind == "order":
            tags.append('<span class="tag dd-tag">Put in order</span>')
        elif img:
            tags.append(f'<span class="tag">{_ICONS["image"]}&nbsp;Exhibit</span>')

        exhibit = ""
        if img and not dd:
            exhibit = (
                '<figure class="exhibit"><button type="button" class="zoom" '
                f'aria-label="Enlarge exhibit for question {n}">'
                f'<img src="{src}" alt="Exhibit for question {n}" loading="lazy" decoding="async">'
                '</button><figcaption><span>Exhibit</span><span>Click to enlarge</span></figcaption></figure>'
            )

        items = []
        for i, text in enumerate(answers):
            cls = "ans is-correct" if i in correct else "ans"
            items.append(
                f'<li class="{cls}"><span class="letter">{esc(letters[i])}</span>'
                f'<span class="ans-text">{esc(text)}</span>'
                f'<span class="ans-state">{_ICONS["check"]}{_ICONS["x"]}</span></li>'
            )

        extra = ""
        if not correct:
            extra += ('<div class="notice">The correct answer could not be detected '
                      'for this question.</div>')
        if q.get("explanation"):
            extra += ('<div class="feedback"><b>Feedback from cert2brain</b>'
                      f'<p>{esc(q["explanation"])}</p></div>')

        foot = ""
        if correct:
            key = ", ".join(letters[i] for i in correct if i < len(letters))
            hint = (f"Pick {len(correct)} answers" if len(correct) > 1 else "Pick an answer")
            foot = (f'<footer class="card-foot"><span class="key">Answer <b>{esc(key)}</b></span>'
                    f'<span class="hint">{hint}<span class="kh"> · keys 1–{min(len(answers), 8)}</span></span>'
                    f'<button type="button" class="retry">{_ICONS["retry"]}Try again</button></footer>')

        why = ""
        if rules_by_q.get(n):
            tname = topic_names.get(topic_of.get(n), "")
            lis = "".join(f'<li><span class="why-w">{_md_bold(r["when"], esc)}</span>'
                          f'<span class="why-a">{_md_bold(r["answer"], esc)}</span></li>'
                          for r in rules_by_q[n][:3])
            why = (f'<aside class="why" aria-label="Rule to remember"><div class="why-h"><span>Rule to remember</span>'
                   f'<span class="why-t">{esc(tname)}</span></div><ul>{lis}</ul></aside>')

        if dd:
            dd_body, foot = _dd_html(q, dd_kind, dd, esc, src)
            answers_html = dd_body
        else:
            answers_html = f'<ol class="answers" type="A">{"".join(items)}</ol>'

        attrs = (f' data-dd="{dd_kind}"' if dd else (' data-image="1"' if img else ""))
        if topic_of.get(n):
            attrs += f' data-topic="{esc(topic_of[n])}"'
        cards.append(
            f'<article class="card revealed" id="q{n}" data-num="{n}" '
            f'data-correct="{",".join(map(str, correct))}"{attrs} aria-labelledby="h{n}">'
            f'<header class="card-head"><h2 class="q-num" id="h{n}" style="margin:0">Question {n}</h2>{"".join(tags)}'
            f'<span class="result" aria-live="polite"></span>'
            f'<button type="button" class="mark-btn" aria-pressed="false" title="Mark for review (M)" '
            f'aria-label="Mark question {n} for review">{_ICONS["star"]}</button></header>'
            f'<div class="q-text">{_paragraphs(q.get("question"))}</div>{exhibit}'
            f'{answers_html}{extra}{why}{foot}</article>'
        )
        nav_cls = ' class="is-noans"' if not correct else ""
        nav.append(f'<a href="#q{n}" data-num="{n}"{nav_cls}>{n}</a>')

    stats = [
        f'<span class="stat"><b>{total}</b> questions</span>',
        f'<span class="stat"><b>{with_ans}</b> with answer</span>',
        f'<span class="stat"><b>{with_img}</b> exhibits</span>',
        f'<span class="stat"><b>{multi_n}</b> multiple answers</span>',
    ]
    if partial:
        stats.append('<span class="stat is-warn"><b>Partial</b> download stopped early</span>')

    def chip(f, label, cls="", hide_empty=False):
        extra = ' data-hide-empty="1"' if hide_empty else ""
        return (f'<button type="button" class="chip {cls}" data-filter="{f}" aria-pressed="false"{extra}>'
                f'{label}<span class="n"></span></button>')

    generated = now.strftime("%d %b %Y, %H:%M")
    back_html = (f'<a class="back" href="{esc(back_link)}">\u2190 All exams</a><span class="dot"></span>'
                 if back_link else "")
    if guide_link:
        back_html += f'<a class="back guide-link" href="{esc(guide_link)}">Study guide</a><span class="dot"></span>'
    topics_json = json.dumps(topic_list, ensure_ascii=False).replace("</", "<\\/")
    outline_json = json.dumps({"objectives": (rules or {}).get("objectives", []), "cases": (rules or {}).get("cases", []),
                               "change": (rules or {}).get("outline_change")}, ensure_ascii=False).replace("</", "<\\/")
    page = f"""<!doctype html>
<html lang="en" data-mode="study">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="{esc(exam_name.split()[0] if exam_name else "Exam")}">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#f4f5f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0e1014" media="(prefers-color-scheme: dark)">
<link rel="apple-touch-icon" href="{icon_href}">
<link rel="icon" href="{icon_href}">
<meta name="generator" content="cert2brain Exam Downloader">
<title>{esc(exam_name)} · Exam questions</title>
<style>{_HTML_CSS}</style>
</head>
<body data-exam-key="{esc(exam_name)}">
<div class="s-top">
  <button type="button" class="icon-btn s-close" aria-label="End session">{_ICONS["close"]}</button>
  <div class="s-mid"><span class="s-label">Practice</span><div class="s-track"><i></i></div></div>
  <span class="e-time" title="Time left"></span>
  <span class="s-count" aria-live="polite"></span>
</div>
<a class="sr-only" href="#questions">Skip to questions</a>
<header class="wrap hero">
  <div class="eyebrow">{back_html}<span>{esc(provider or "cert2brain")}</span><span class="dot"></span><span>cert2brain.com</span><span class="dot"></span><span>{esc(generated)}</span></div>
  <h1>{esc(exam_name)}</h1>
  <div class="stats">{"".join(stats)}</div>
</header>

<div class="toolbar" role="region" aria-label="Tools">
  <div class="wrap">
    <div class="tb-row">
      <label class="search"><span class="sr-only">Search questions</span>{_ICONS["search"]}
        <input id="search" type="search" placeholder="Search questions and answers" autocomplete="off" spellcheck="false"><kbd>/</kbd></label>
      <div class="seg" role="tablist" aria-label="Mode">
        <span class="seg-thumb" aria-hidden="true"></span>
        <button type="button" role="tab" data-mode="study" aria-selected="true" title="Answers shown (Q)">Study</button>
        <button type="button" role="tab" data-mode="quiz" aria-selected="false" title="Answers hidden until you pick (Q)">Quiz</button>
      </div>
      <div class="spacer"></div>
      <div class="score" aria-live="polite">
        <span class="pill ok"><i></i><b id="s-ok">0</b><span class="lbl">&nbsp;correct</span></span>
        <span class="pill bad"><i></i><b id="s-bad">0</b><span class="lbl">&nbsp;wrong</span></span>
        <span class="pill left"><i></i><b id="s-left">0</b><span class="lbl">&nbsp;left</span></span>
      </div>
      <button type="button" class="learn-btn" id="learn" aria-label="Learn: practice sessions and progress">{_ICONS["learn"]}Learn<span class="badge" aria-hidden="true"></span></button>
      <button type="button" class="icon-btn" id="theme" aria-label="Switch theme">{_ICONS["theme"]}</button>
      <button type="button" class="icon-btn nav-toggle" aria-label="Question overview">{_ICONS["grid"]}</button>
    </div>
    <div class="tb-row">
      <div class="chips" role="group" aria-label="Filter">
        {chip("all", "All")}{chip("marked", "Marked")}{chip("open", "Unanswered", "quiz-only")}{chip("wrong", "Wrong", "quiz-only")}{chip("multi", "Multiple answers", hide_empty=True)}{chip("dd", "Drag and drop", hide_empty=True)}{chip("image", "With exhibit", hide_empty=True)}{chip("noans", "No answer found", hide_empty=True)}
      </div>
      <button type="button" class="btn-ghost reset">Reset quiz</button>
      <span class="showing" aria-live="polite"></span>
    </div>
  </div>
  <div class="progress" aria-hidden="true"><span></span></div>
</div>

<div class="wrap layout">
  <nav class="sidenav" aria-label="Questions">
    <div class="nav-head"><span>Questions</span><span>{total}</span></div>
    <div class="nav-grid">{"".join(nav)}</div>
    <div class="legend">
      <span><i class="l-star"></i>Marked</span>
      <span class="quiz-only"><i class="l-ok"></i>Correct</span>
      <span class="quiz-only"><i class="l-bad"></i>Wrong</span>
      {'<span><i class="l-warn"></i>No answer</span>' if noans_n else ''}
    </div>
  </nav>
  <div class="scrim"></div>
  <main class="questions" id="questions">
    {"".join(cards)}
    <div class="empty"><b>No questions match</b>Try another search term or filter.
      <div style="margin-top:12px"><button type="button" class="chip clear-filters">Clear search and filters</button></div></div>
  </main>
</div>

<footer class="wrap foot">
  <div class="keys">
    <span><kbd>/</kbd> search</span><span><kbd>J</kbd><kbd>K</kbd> next / previous</span>
    <span><kbd>1</kbd>–<kbd>8</kbd> pick answer</span><span><kbd>R</kbd> try again</span>
    <span><kbd>M</kbd> mark</span><span><kbd>Q</kbd> study / quiz</span><span><kbd>T</kbd> theme</span>
  </div>
  <div>{esc(exam_name)} · {total} questions · generated {esc(generated)} by cert2brain Exam Downloader. Print with Ctrl+P for an answer sheet.</div>
</footer>

<div class="s-foot" role="region" aria-label="Session controls">
  <div class="s-res" aria-live="polite"></div>
  <button type="button" class="s-guess" aria-pressed="false" title="Count this as not yet known (G)" hidden>I guessed</button>
  <button type="button" class="s-skip">Skip</button>
  <button type="button" class="s-next" hidden>Next</button>
  <button type="button" class="e-btn e-prev" aria-label="Previous question">\u2039</button>
  <button type="button" class="e-btn e-flag" aria-pressed="false" title="Flag for review (F)">Flag</button>
  <button type="button" class="e-btn e-over" title="All questions (Esc)">Overview</button>
  <button type="button" class="e-btn e-next">Next</button>
</div>
<div class="sheet-wrap" hidden><div class="sheet" role="dialog" aria-modal="true" aria-label="Learn"><div class="sheet-grab"></div><div class="sheet-body"></div></div></div>
<div class="toast" role="status" aria-live="polite"></div>
<input type="file" id="restore-file" accept=".json,application/json" hidden>
<script type="application/json" id="c2b-topics">{topics_json}</script>
<script type="application/json" id="c2b-outline">{outline_json}</script>
<div class="lightbox" aria-hidden="true" role="dialog" aria-label="Exhibit">
  <img alt="">
  <button type="button" class="icon-btn" aria-label="Close">{_ICONS["close"]}</button>
</div>
<script>{_HTML_JS}</script>
</body>
</html>
"""
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(page)
    return out_path


def questions_from_json(doc: dict) -> list:
    """Turn a JSON export (see build_json) back into the internal format."""
    import base64
    out = []
    for q in doc.get("questions", []):
        answers = q.get("answers") or []
        img = q.get("image")
        out.append({
            "num":         q.get("number"),
            "question":    q.get("question", ""),
            "answers":     [a.get("text", "") for a in answers],
            "correct_idx": [i for i, a in enumerate(answers) if a.get("correct")],
            "explanation": q.get("explanation") or "",
            "image_bytes": base64.b64decode(img["base64"]) if img else None,
            "steps":       q.get("steps"),
            "steps_title": q.get("steps_title", ""),
        })
    return out


def convert_json_to_html(json_path: Path, rules: dict | None = None, out: Path | None = None,
                         back_link: str = "", icon_href: str = "", guide_link: str = "") -> Path:
    """`--html <export.json> [--rules <rules.json>]`: rebuild the HTML page
    from a JSON export, without logging in or scraping again."""
    import json
    doc = json.loads(Path(json_path).read_text(encoding="utf-8"))
    questions = questions_from_json(doc)
    drop_repeated_images(questions)
    out = out or Path(json_path).with_suffix(".html")
    return build_html(questions, doc.get("exam", Path(json_path).stem), out,
                      doc.get("provider", ""), bool(doc.get("partial")), rules=rules,
                      back_link=back_link, icon_href=icon_href, guide_link=guide_link)


# ---------------------------------------------------------------------------
# JSON export
# ---------------------------------------------------------------------------
OUTPUT_FORMATS = ["HTML", "JSON", "HTML + JSON"]


def build_json(questions: list, exam_name: str, out_path: Path,
               provider: str = "", partial: bool = False) -> Path:
    """Write the exam as UTF-8 JSON. Images are embedded as base64 so the
    file stands on its own; text is kept exactly as scraped (no Latin-1
    clean-up)."""
    import base64
    import json

    items = []
    for q in questions:
        correct_idx = set(q.get("correct_idx") or [])
        answers = [
            {
                "letter":  LETTERS[i] if i < len(LETTERS) else str(i + 1),
                "text":    text,
                "correct": i in correct_idx,
            }
            for i, text in enumerate(q["answers"])
        ]
        img = q.get("image_bytes")
        items.append({
            "number":      q["num"],
            "question":    q["question"],
            "answers":     answers,
            "correct":     [a["letter"] for a in answers if a["correct"]],
            "explanation": q.get("explanation") or "",
            **({"steps": q["steps"], "steps_title": q.get("steps_title", "")} if q.get("steps") else {}),
            "image": {
                "mime_type": _image_mime(img),
                "base64":    base64.b64encode(img).decode("ascii"),
            } if img else None,
        })

    doc = {
        "exam":                  exam_name,
        "provider":              provider,
        "source":                "cert2brain.com",
        "generated":             datetime.datetime.now().isoformat(timespec="seconds"),
        "partial":               partial,
        "total_questions":       len(items),
        "questions_with_answer": sum(1 for it in items if it["correct"]),
        "questions":             items,
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
    return out_path


def scrape_exam(page, chosen_count: int, site_images: dict, questions: list,
                exam_start: float) -> bool:
    """Answer every question of the running Training Mode exam and append
    them to `questions`. Returns True when stopped with Ctrl+C (the
    questions collected so far stay in the list)."""
    q_num   = 0
    MAX_Q   = chosen_count + 10
    _last_q = False
    interrupted = False
    img_cache: dict = {}        # image URL -> bytes, per exam
    slow_waits = 0

    # Ctrl+C ends the loop but the questions collected so far
    # are still saved below; the run stops after that.
    try:
        while q_num < MAX_Q:
            q_num += 1

            try:
                state = read_question(page, site_images)
                a_texts = state["answers"]
                q_text  = state["question"]

                # Question number as the site shows it ("12 of 141"),
                # so numbers never drift after a timeout
                shown_num = q_num
                prog = parse_progress(state["progress"])
                if prog:
                    current, total_shown = prog
                    shown_num = current
                    if current >= total_shown and q_num > 1:
                        _last_q = True

                if not a_texts:
                    log_ok("No answer elements found. Exam complete.")
                    break

                if not q_text:
                    q_text = f"Question {shown_num} (text not readable)"
                a_texts = [t or f"Answer {i + 1}" for i, t in enumerate(a_texts)]

                # Skip a question that was already saved (e.g. the
                # page did not move on after a timeout)
                if questions and questions[-1]["num"] == shown_num and prog:
                    log_warn(f"Question {shown_num} again — moving on.")
                else:
                    pick = random.randint(0, len(a_texts) - 1)
                    click_answer(page, pick)

                    mark_page(page)
                    check_ok = try_click(page, CHECK_SELECTORS, timeout_each=3000)
                    if not check_ok:
                        log_warn("'Check' button not found")
                    elif not wait_page_changed(page, 10):
                        slow_waits += 1

                    correct, explanation = scrape_correct(page, a_texts)
                    img_bytes = fetch_question_image(
                        page, state["images"], site_images, img_cache)
                    questions.append({
                        "num":         shown_num,
                        "question":    q_text,
                        "answers":     a_texts,
                        "correct_idx": correct,
                        "explanation": explanation,
                        "chosen":      a_texts[pick],
                        "image_bytes": img_bytes,
                    })

                    preview = (a_texts[pick][:48] + "…") if len(a_texts[pick]) > 48 else a_texts[pick]
                    q_label = f"{_WH}Q{shown_num:03d}{_R}"
                    if correct:
                        _log(_GR, "✓", f"{q_label}  {_GR}{preview}{_R}")
                    else:
                        _log(_YE, "?", f"{q_label}  {_YE}{preview}{_R}")
                    hits_so_far = sum(1 for q in questions if q.get("correct_idx"))
                    update_status(hits_so_far, len(questions), chosen_count, exam_start)

                if _last_q:
                    log_ok("Last question reached.")
                    break

                mark_page(page)
                next_ok = try_click(page, NEXT_SELECTORS, timeout_each=3000)
                if not next_ok:
                    log_ok("'Next' button not found — exam complete.")
                    break
                if not wait_page_changed(page, 15):
                    slow_waits += 1

            except PWTimeout:
                log_warn("Timeout. Trying next question...")
                time.sleep(3)
                continue
            except Exception as exc:
                log_err(f"Error on question {q_num}: {exc}")
                break
    except KeyboardInterrupt:
        interrupted = True
        _clear_status()
        log_warn("Cancelled (Ctrl+C) — saving the questions collected so far...")

    if slow_waits:
        log_warn(f"{slow_waits} page change(s) were not detected in time "
                 "and continued after the timeout.")
    return interrupted


# ---------------------------------------------------------------------------
# Library (all exams) and the private study site
# ---------------------------------------------------------------------------
# c2b-library/<Provider>/<Exam>.json      one JSON export per exam
# c2b-library/<Provider>/<Exam>.rules.json optional rules (see make_ab620_study_guide.py)
# c2b-site/index.html                     catalogue: search, providers, progress
# c2b-site/exams/<Provider>/<Exam>.html   study page per exam


def keep_system_awake() -> bool:
    """Multi-exam runs take hours: ask Windows not to idle-sleep while this
    process runs (the display may still turn off). Ends with the process;
    no power settings are changed."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
    except Exception:
        return False


def _arg_value(args: list, flag: str):
    """Value after a command-line flag (None if missing or another flag)."""
    if flag in args:
        i = args.index(flag) + 1
        if i < len(args) and not args[i].startswith("--"):
            return args[i]
    return None


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", name).strip("._") or "exam"


def library_path(library: Path, provider: str, exam: str) -> Path:
    return Path(library) / _safe(provider) / f"{_safe(exam)}.json"


def collect_all_exams(page, providers: list) -> list:
    """[(provider, exam), ...] for every provider on Testchoice.aspx."""
    jobs = []
    for i, prov in enumerate(providers, 1):
        page.goto("https://www.cert2brain.com/Server/Testchoice.aspx", wait_until="domcontentloaded")
        time.sleep(1.5)
        if not rcbo_select(page, PROVIDER_COMBO, prov):
            log_warn(f"Could not open provider {prov} — skipped.")
            continue
        exams = rcbo_read_items(page, EXAM_COMBO)
        if not exams:
            time.sleep(2)
            exams = rcbo_read_items(page, EXAM_COMBO)
        jobs += [(prov, e) for e in exams]
        log_info(f"[{i}/{len(providers)}] {prov}: {len(exams)} exam(s)")
    return jobs


def split_done_jobs(jobs: list, library: Path) -> tuple:
    """Split into (to do, already complete in the library). Partial exports
    (stopped with Ctrl+C) count as not done and are downloaded again."""
    import json
    todo, done = [], []
    for prov, exam in jobs:
        f = library_path(library, prov, exam)
        ok = False
        if f.is_file():
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
                ok = bool(doc.get("questions")) and not doc.get("partial")
            except Exception:
                ok = False
        (done if ok else todo).append((prov, exam))
    return todo, done


def build_site(library: Path, out: Path, force: bool = False) -> Path:
    """Build or update the private study site from a library folder.
    Exam pages are only rebuilt when their JSON/rules or this script changed."""
    import json
    library, out = Path(library), Path(out)
    (out / "exams").mkdir(parents=True, exist_ok=True)
    def write_if_changed(path: Path, data: bytes) -> None:     # unchanged files keep their mtime,
        if not path.is_file() or path.read_bytes() != data:  # so the deploy skips them
            path.write_bytes(data)
    write_if_changed(out / "icon-180.png", _touch_icon_png(180))
    write_if_changed(out / "icon-512.png", _touch_icon_png(512))
    me = Path(__file__).stat().st_mtime
    entries, built = [], 0
    for jp in sorted(library.rglob("*.json")):
        if jp.name.endswith(".rules.json"):
            continue
        try:
            doc = json.loads(jp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(doc, dict) or "questions" not in doc:
            continue
        rel = jp.relative_to(library).with_suffix(".html")
        target = out / "exams" / rel
        up = "../" * len(rel.parts)
        rules_path = jp.with_name(jp.stem + ".rules.json")
        guide_path = jp.with_name(jp.stem + ".guide.html")
        guide_link = ""
        if guide_path.is_file():
            # the guide gets a way back: a home-screen web app has no back button
            g = guide_path.read_text(encoding="utf-8")
            back = (f'<a href="{target.name}" style="position:fixed;top:calc(10px + env(safe-area-inset-top));right:12px;z-index:99;'
                    'padding:8px 14px;border-radius:999px;background:#1f5fd6;color:#fff;font:600 14px/1 system-ui,sans-serif;'
                    'text-decoration:none;box-shadow:0 4px 14px rgba(0,0,0,.25)">\u2190 Questions</a>')
            g = re.sub(r"<body[^>]*>", lambda mm: mm.group(0) + back, g, count=1)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_if_changed(target.with_name(jp.stem + ".guide.html"), g.encode("utf-8"))
            guide_link = jp.stem + ".guide.html"
        newest = max(jp.stat().st_mtime, me, rules_path.stat().st_mtime if rules_path.is_file() else 0,
                     guide_path.stat().st_mtime if guide_path.is_file() else 0)
        if force or not target.is_file() or target.stat().st_mtime < newest:
            rules = json.loads(rules_path.read_text(encoding="utf-8")) if rules_path.is_file() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            convert_json_to_html(jp, rules=rules, out=target, back_link=up + "index.html",
                                 icon_href=up + "icon-180.png", guide_link=guide_link)
            built += 1
        qs = doc.get("questions") or []
        entries.append({
            "exam":     doc.get("exam") or jp.stem,
            "provider": doc.get("provider") or jp.parent.name,
            "href":     "exams/" + rel.as_posix(),
            "total":    len(qs),
            "answered": sum(1 for q in qs if q.get("correct")),
            "dd":       sum(1 for q in qs if q.get("image")),
            "partial":  bool(doc.get("partial")),
            "date":     (doc.get("generated") or "")[:10],
            "rules":    rules_path.is_file(),
            "guide":    guide_path.is_file(),
        })
    manifest = {
        "name": "Exam library", "short_name": "Exams", "start_url": "index.html", "display": "standalone",
        "background_color": "#0e1014", "theme_color": "#1f5fd6",
        "icons": [{"src": "icon-180.png", "sizes": "180x180", "type": "image/png"},
                  {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"}],
    }
    write_if_changed(out / "manifest.webmanifest", json.dumps(manifest, indent=1).encode("utf-8"))
    index = out / "index.html"
    index.write_text(_site_index_html(entries), encoding="utf-8")
    log_info(f"Site: {len(entries)} exam(s), {built} page(s) rebuilt.")
    return index


DEFAULT_DEPLOY_HOST = "root@192.168.2.163"
_DEPLOY_REMOTE = r"""set -e
mkdir -p '{dest}'
tar -xmf - -C '{dest}' --no-same-owner
cd '{dest}'
if [ -f .gz-stamp ]; then find . -name '*.html' -newer .gz-stamp -print0 | xargs -0 -r gzip -9 -k -f
else find . -name '*.html' -print0 | xargs -0 -r gzip -9 -k -f; fi
touch .gz-stamp
chmod -R a+rX .
echo "$(find . -name '*.html' | wc -l) pages, $(du -sh . | cut -f1)"
"""


def deploy_site(site: Path, host: str = DEFAULT_DEPLOY_HOST, dest: str = "/srv/exam-library/site",
                full: bool = False) -> int:
    """Upload files changed since the last deploy (tar over ssh, key login).
    Same result as deploy/deploy-site.sh, without needing Git Bash.
    Returns the number of files sent."""
    import subprocess, tarfile
    site = Path(site)
    marker = site / ".deployed"
    since = 0.0 if full or not marker.is_file() else marker.stat().st_mtime
    files = [f for f in site.rglob("*") if f.is_file() and f.name != ".deployed" and f.stat().st_mtime > since]
    if not files:
        log_info("Server is up to date.")
        return 0
    size = sum(f.stat().st_size for f in files)
    log_info(f"Uploading {len(files)} file(s), {size / 1e6:.1f} MB, to {host} ...")
    stamp = time.time()
    proc = subprocess.Popen(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, _DEPLOY_REMOTE.format(dest=dest)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        with tarfile.open(fileobj=proc.stdin, mode="w|") as tar:
            for f in sorted(files, key=lambda f: f.name == "index.html"):   # catalogue last
                tar.add(str(f), arcname=f.relative_to(site).as_posix())
        proc.stdin.close()
        out, err = proc.communicate(timeout=1800)
    except Exception:
        proc.kill()
        raise
    if proc.returncode != 0:
        raise RuntimeError(f"upload failed: {err.decode(errors='replace').strip()[-300:]}")
    marker.touch()
    import os
    os.utime(marker, (stamp, stamp))
    log_ok(f"Server updated ({out.decode(errors='replace').strip()}).")
    return len(files)


_SITE_CSS = r"""
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;-webkit-tap-highlight-color:transparent}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 var(--font);-webkit-font-smoothing:antialiased;
  padding-left:env(safe-area-inset-left);padding-right:env(safe-area-inset-right)}
a{color:inherit;text-decoration:none}
button,input{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}
.wrap{max-width:1180px;margin:0 auto;padding-inline:var(--s5)}
.hero{padding-block:calc(var(--s6) + env(safe-area-inset-top)) var(--s4)}
.hero-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.eyebrow{font-size:13px;font-weight:600;color:var(--text-2)}
h1{margin:6px 0 12px;font:650 clamp(30px,4.4vw,44px)/1.08 var(--font-display);letter-spacing:-.025em}
.stats{display:flex;flex-wrap:wrap;gap:8px}
.stat{padding:6px 12px;border:1px solid var(--border);border-radius:999px;background:var(--surface);font-size:13px;color:var(--text-2);box-shadow:var(--shadow-1)}
.stat b{color:var(--text);font-variant-numeric:tabular-nums}
.icon-btn{display:inline-grid;place-items:center;width:40px;height:40px;flex:none;border:1px solid var(--border);border-radius:var(--r-sm);
  background:var(--surface);color:var(--text-2);box-shadow:var(--shadow-1);cursor:pointer}
.icon-btn svg{width:18px;height:18px;stroke:currentColor;fill:none;stroke-width:1.8}
.bar{position:sticky;top:0;z-index:10;padding-block:12px;border-bottom:1px solid var(--border);
  background:color-mix(in srgb,var(--bg) 88%,transparent);-webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px)}
.bar .wrap{display:flex;flex-direction:column;gap:10px}
.search{position:relative}
.search svg{position:absolute;left:12px;top:50%;width:18px;height:18px;transform:translateY(-50%);stroke:var(--text-3);fill:none;stroke-width:1.8}
.search input{width:100%;height:44px;padding:0 14px 0 40px;border:1px solid var(--border);border-radius:var(--r);background:var(--surface);
  font-size:16px;box-shadow:var(--shadow-1)}
.search input:focus{outline:none;border-color:var(--accent-line);box-shadow:0 0 0 4px var(--accent-soft)}
.chips{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;padding:2px}
.chips::-webkit-scrollbar{display:none}
.chip{display:inline-flex;align-items:center;gap:6px;height:34px;padding:0 13px;flex:none;border:1px solid var(--border);border-radius:999px;
  background:var(--surface);color:var(--text-2);font-size:13.5px;font-weight:550;cursor:pointer;white-space:nowrap}
.chip[aria-pressed="true"]{background:var(--text);border-color:var(--text);color:var(--bg)}
.chip .n{opacity:.65;font-variant-numeric:tabular-nums}
main{padding-block:var(--s5) calc(var(--s7) + env(safe-area-inset-bottom))}
h2{display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin:var(--s5) 0 var(--s3);font:650 18px/1.2 var(--font-display);letter-spacing:-.01em}
h2:first-child{margin-top:0}
h2 small{font:500 13px var(--font);color:var(--text-3)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
.exam{position:relative;display:flex;flex-direction:column;gap:6px;min-height:118px;padding:14px 16px;border:1px solid var(--border);border-radius:var(--r-lg);
  background:var(--surface);box-shadow:var(--shadow-1);transition:border-color var(--t1),transform var(--t2) var(--ease),box-shadow var(--t2)}
@media (hover:hover){.exam:hover{border-color:var(--accent-line);transform:translateY(-1px);box-shadow:var(--shadow-2)}}
.exam:active{transform:scale(.99)}
.ex-code{font:650 17px/1.2 var(--font-display);letter-spacing:-.01em;overflow-wrap:anywhere}
.ex-name{font-size:13.5px;color:var(--text-2);line-height:1.4;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ex-meta{margin-top:auto;display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;font-size:12.5px;color:var(--text-3);font-variant-numeric:tabular-nums}
.tag{display:inline-flex;align-items:center;height:20px;padding:0 7px;border-radius:999px;background:var(--surface-2);color:var(--text-2);font-size:11.5px;font-weight:600}
.tag.warn{background:var(--warn-soft);color:var(--warn)}
.tag.due{background:var(--accent-soft);color:var(--accent)}
.tag.ok{background:var(--ok-soft);color:var(--ok)}
.todaybox{display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) minmax(0,1.3fr);gap:8px;margin-bottom:var(--s5)}
.todaybox > div{padding:12px 14px;border:1px solid var(--border);border-radius:var(--r);background:var(--surface);box-shadow:var(--shadow-1)}
.todaybox b{display:block;font:650 24px/1.1 var(--font-display);font-variant-numeric:tabular-nums}
.todaybox span{font-size:12.5px;color:var(--text-2)}
.studynow{display:flex;flex-direction:column;justify-content:center;padding:12px 16px;border-radius:var(--r);background:var(--accent);color:var(--accent-ink);
  font-weight:700;font-size:15.5px;box-shadow:var(--shadow-2)}
.studynow small{font-size:12.5px;font-weight:500;opacity:.85}
@media (max-width:640px){.todaybox{grid-template-columns:repeat(3,minmax(0,1fr))} .studynow{grid-column:1/-1;min-height:54px;align-items:center}}
.stack{display:flex;gap:2px;height:6px;border-radius:999px;overflow:hidden;background:var(--surface-3)}
.stack i{display:block;flex-basis:0;min-width:0;height:100%}
.stack .m{background:var(--ok)} .stack .l{background:var(--accent)} .stack .n{background:var(--border-strong)}
.prog{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--text-2);font-variant-numeric:tabular-nums}
.prog .stack{flex:1}
.empty{padding:var(--s7) var(--s5);border:1px dashed var(--border-strong);border-radius:var(--r-lg);text-align:center;color:var(--text-2)}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:var(--s5);font-size:12.5px;color:var(--text-3)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.legend i{width:9px;height:9px;border-radius:3px}
@media (max-width:640px){.wrap{padding-inline:var(--s4)} .grid{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){*{transition-duration:1ms!important}}
"""

_SITE_JS = r"""
(function () {
  var root = document.documentElement, data = JSON.parse(document.getElementById("exams").textContent);
  var KEY = "c2b-site", st = {};
  try { st = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) {}
  function save() { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} }
  function h(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function theme(t) { if (t === "light" || t === "dark") root.setAttribute("data-theme", t); else root.removeAttribute("data-theme"); }
  theme(st.theme);
  document.getElementById("theme").addEventListener("click", function () {
    var o = ["", "light", "dark"]; st.theme = o[(o.indexOf(st.theme || "") + 1) % 3]; theme(st.theme); save();
  });
  /* progress from each exam page's own storage (same site, same origin) */
  var now = Date.now(), allDays = {};
  function dayKey(d) { return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); }
  data.forEach(function (x) {
    var s = null; try { s = JSON.parse(localStorage.getItem("c2b:" + x.exam) || "null"); } catch (e) {}
    var srs = (s && s.srs) || {}, keys = Object.keys(srs), days = (s && s.days) || {};
    Object.keys(days).forEach(function (k) { allDays[k] = (allDays[k] || 0) + (days[k].a || 0); });
    var em = /^(\d{4})-(\d{2})-(\d{2})$/.exec((s && s.examDate) || ""), t0 = new Date(); t0.setHours(0, 0, 0, 0);
    x.examIn = em ? Math.round((new Date(+em[1], +em[2] - 1, +em[3]) - t0) / 864e5) : null;
    var ex = (s && s.exams) || []; x.mock = ex.length ? Math.round(ex[ex.length - 1].right / ex[ex.length - 1].n * 100) : null;
    x.m = 0; x.l = 0; x.due = 0; x.last = 0;
    keys.forEach(function (k) { var r = srs[k]; if (r.b >= 3) x.m++; else x.l++; if (r.due <= now) x.due++; if (r.last > x.last) x.last = r.last; });
    x.n = Math.max(0, x.answered - x.m - x.l);
    var parts = x.exam.split(/\s+/); x.code = parts[0]; x.rest = parts.slice(1).join(" ");
  });
  var providers = {}; data.forEach(function (x) { providers[x.provider] = (providers[x.provider] || 0) + 1; });
  var provNames = Object.keys(providers).sort(function (a, b) { return a.localeCompare(b); });
  var chips = document.getElementById("chips"), list = document.getElementById("list"), q = document.getElementById("q");
  var prov = st.prov && providers[st.prov] ? st.prov : "";
  function chip(name, label, n) {
    return '<button type="button" class="chip" data-p="' + h(name) + '" aria-pressed="' + (name === prov) + '">' + h(label) + '<span class="n">' + n + '</span></button>';
  }
  function renderChips() {
    chips.innerHTML = chip("", "All", data.length) + provNames.map(function (p) { return chip(p, p, providers[p]); }).join("");
  }
  function card(x, showProv) {
    var t = Math.max(1, x.answered), started = x.m + x.l > 0;
    return '<a class="exam" href="' + h(x.href) + '">' +
      '<span class="ex-code">' + h(x.code) + '</span>' + (x.rest ? '<span class="ex-name">' + h(x.rest) + '</span>' : '') +
      (started ? '<span class="prog"><span class="stack"><i class="m" style="flex-grow:' + x.m / t + '"></i><i class="l" style="flex-grow:' + x.l / t +
        '"></i><i class="n" style="flex-grow:' + x.n / t + '"></i></span>' + Math.round(x.m / t * 100) + '% mastered \u00b7 ' + (x.m + x.l) + ' seen</span>' : '') +
      '<span class="ex-meta"><span>' + x.total + ' questions</span>' + (x.dd ? '<span>' + x.dd + ' with image</span>' : '') +
      (x.examIn !== null && x.examIn >= 0 ? '<span class="tag due">' + (x.examIn === 0 ? 'exam today' : x.examIn === 1 ? 'exam tomorrow' : 'exam in ' + x.examIn + ' days') + '</span>' : '') +
      (x.due ? '<span class="tag due">' + x.due + ' due</span>' : '') + (x.partial ? '<span class="tag warn">partial</span>' : '') +
      (x.mock !== null && x.mock !== undefined ? '<span class="tag' + (x.mock >= 70 ? ' ok' : '') + '">mock ' + x.mock + '%</span>' : '') +
      (x.rules ? '<span class="tag">rules</span>' : '') + (x.guide ? '<span class="tag">guide</span>' : '') + (showProv ? '<span>' + h(x.provider) + '</span>' : '') + '</span></a>';
  }
  function todayHTML() {
    var studied = data.filter(function (x) { return x.last; });
    if (!studied.length) return "";
    var d = new Date(), today = allDays[dayKey(d)] || 0, sk = 0;
    if (!today) d.setDate(d.getDate() - 1);
    while (allDays[dayKey(d)]) { sk++; d.setDate(d.getDate() - 1); }
    var due = studied.reduce(function (a, x) { return a + x.due; }, 0);
    var best = studied.slice().sort(function (a, b) { return (b.due - a.due) || (b.last - a.last); })[0];
    return '<div class="todaybox"><div><b>' + today + '</b><span>answers today</span></div><div><b>' + sk + '</b><span>day streak</span></div>' +
      '<div><b>' + due + '</b><span>due now</span></div><a class="studynow" href="' + h(best.href) + '">Study now<small>' + h(best.code) +
      (best.due ? ' \u00b7 ' + best.due + ' due' : '') + '</small></a></div>';
  }
  function render() {
    var terms = (q.value || "").toLowerCase().split(/\s+/).filter(Boolean);
    var shown = data.filter(function (x) {
      if (prov && x.provider !== prov) return false;
      var hay = (x.exam + " " + x.provider).toLowerCase();
      return terms.every(function (w) { return hay.indexOf(w) >= 0; });
    });
    var html = terms.length || prov ? "" : todayHTML();
    var recent = shown.filter(function (x) { return x.last; }).sort(function (a, b) { return b.last - a.last; }).slice(0, 6);
    if (recent.length && !terms.length) html += '<h2>Continue learning <small>' + recent.length + '</small></h2><div class="grid">' +
      recent.map(function (x) { return card(x, true); }).join("") + '</div>';
    if (!shown.length) html += '<div class="empty">No exams match.</div>';
    else if (prov || terms.length) html += '<h2>' + h(prov || "Results") + ' <small>' + shown.length + ' exam' + (shown.length === 1 ? '' : 's') + '</small></h2><div class="grid">' +
      shown.sort(function (a, b) { return a.exam.localeCompare(b.exam); }).map(function (x) { return card(x, !prov); }).join("") + '</div>';
    else provNames.forEach(function (p) {
      var g = shown.filter(function (x) { return x.provider === p; }).sort(function (a, b) { return a.exam.localeCompare(b.exam); });
      if (g.length) html += '<h2>' + h(p) + ' <small>' + g.length + ' exam' + (g.length === 1 ? '' : 's') + '</small></h2><div class="grid">' +
        g.map(function (x) { return card(x, false); }).join("") + '</div>';
    });
    list.innerHTML = html;
  }
  chips.addEventListener("click", function (e) {
    var b = e.target.closest(".chip"); if (!b) return;
    prov = b.getAttribute("data-p"); st.prov = prov; save(); renderChips(); render();
  });
  var timer; q.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(render, 80); });
  document.addEventListener("keydown", function (e) { if (e.key === "/" && document.activeElement !== q) { e.preventDefault(); q.focus(); } });
  window.addEventListener("pageshow", function (e) { if (e.persisted) location.reload(); });   // fresh progress after "back"
  renderChips(); render();
})();
"""


def _site_index_html(entries: list) -> str:
    import json
    import html as _html
    providers = sorted({e["provider"] for e in entries})
    total_q = sum(e["total"] for e in entries)
    data = json.dumps(entries, ensure_ascii=False).replace("</", "<\\/")
    tokens = _HTML_CSS.split("/* ── Base")[0]
    stats = (f'<span class="stat"><b>{len(entries)}</b> exams</span>'
             f'<span class="stat"><b>{len(providers)}</b> providers</span>'
             f'<span class="stat"><b>{total_q:,}</b> questions</span>')
    updated = datetime.datetime.now().strftime("%d %b %Y")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<meta name="robots" content="noindex, nofollow">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Exams">
<meta name="theme-color" content="#f4f5f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0e1014" media="(prefers-color-scheme: dark)">
<link rel="apple-touch-icon" href="icon-180.png">
<link rel="icon" href="icon-180.png">
<link rel="manifest" href="manifest.webmanifest">
<title>Exam library</title>
<style>{tokens}{_SITE_CSS}</style>
</head>
<body>
<header class="wrap hero">
  <div class="hero-top">
    <div><div class="eyebrow">Private study library · updated {_html.escape(updated)}</div><h1>Exam library</h1></div>
    <button type="button" class="icon-btn" id="theme" aria-label="Switch theme"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v17a8.5 8.5 0 0 0 0-17z" fill="currentColor" stroke="none"/></svg></button>
  </div>
  <div class="stats">{stats}</div>
</header>
<div class="bar"><div class="wrap">
  <label class="search"><span style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">Search exams</span>
    <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="Search exams, e.g. AZ-104" autocomplete="off" spellcheck="false"></label>
  <div class="chips" id="chips" role="group" aria-label="Provider"></div>
</div></div>
<main class="wrap">
  <div id="list"></div>
  <div class="legend"><span><i style="background:var(--ok)"></i>Mastered</span><span><i style="background:var(--accent)"></i>Learning</span>
    <span><i style="background:var(--border-strong)"></i>New</span><span>Progress is stored in this browser.</span></div>
</main>
<script type="application/json" id="exams">{data}</script>
<script>{_SITE_JS}</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    banner()

    # --- Offline: rebuild HTML pages from JSON exports ---------------------
    _clear_status()
    args = sys.argv[1:]
    if "--html" in args:
        rules = None
        if "--rules" in args:
            import json
            try:
                rules_path = args[args.index("--rules") + 1]
                rules = json.loads(Path(rules_path).read_text(encoding="utf-8"))
            except Exception as exc:
                log_err(f"--rules: {exc}")
                return
        files = [a for a in args[args.index("--html") + 1:] if not a.startswith("--")]
        if "--rules" in args:
            files = [f for f in files if f != args[args.index("--rules") + 1]]
        if not files:
            log_err("Usage: python cert2brain_downloader.py --html <export.json> [...] [--rules <rules.json>]")
            return
        for name in files:
            try:
                out = convert_json_to_html(Path(name), rules=rules)
                log_ok(f"HTML saved: {_WH}{out.name}{_R}")
            except Exception as exc:
                log_err(f"{name}: {exc}")
        return

    if "--site" in args:
        lib = Path(_arg_value(args, "--site") or _arg_value(args, "--library") or "c2b-library")
        out_dir = Path(_arg_value(args, "--out") or "c2b-site")
        if not lib.is_dir():
            log_err(f"Library folder not found: {lib}")
            return
        index = build_site(lib, out_dir, force="--force" in args)
        log_ok(f"Site built: {_WH}{index.resolve()}{_R}")
        if "--deploy" in args:
            deploy_site(out_dir, _arg_value(args, "--deploy") or DEFAULT_DEPLOY_HOST, full="--full" in args)
        return

    # --- Credentials --------------------------------------------------------
    if "--forget" in args:
        if forget_account():
            log_ok("Saved account removed.")
        else:
            log_info("No saved account found.")
        return
    username, password, from_saved = get_credentials(auto="--all" in args)

    _ALL         = "[ DOWNLOAD ALL EXAMS ]"
    _ALL_PROVIDERS = "[ ALL PROVIDERS \u2014 every exam, into the library ]"
    all_mode     = False
    library      = Path(_arg_value(args, "--library") or "c2b-library")
    site_dir     = Path(_arg_value(args, "--out") or "c2b-site")
    deploy_to    = (_arg_value(args, "--deploy") or DEFAULT_DEPLOY_HOST) if "--deploy" in args else None
    download_all = False   # Sicherheits-Default fuer finally-Block
    saved_files: list = []
    skipped: list    = []   # exams that could not be selected or had no count
    exam_name    = "Exam"

    with sync_playwright() as pw:
        log_info("Starting browser...")
        try:
            browser = pw.chromium.launch(headless=False)
        except Exception as exc:
            if "Executable doesn't exist" not in str(exc):
                raise
            # Playwright was installed or updated without its browser build
            log_err("Playwright's Chromium is not installed for this Playwright version.")
            print(f"     {_GY}Run this once, then start the script again:{_R}")
            print(f"     {_YE}{sys.executable} -m playwright install chromium{_R}")
            return
        ctx = browser.new_context(viewport={"width": 1366, "height": 768})
        block_trackers(ctx)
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
                    if from_saved and forget_account():
                        log_warn("The saved account was removed; enter it again "
                                 "next time.")
                else:
                    log_warn("URL still contains 'login'. Continuing...")
            else:
                log_ok("Logged in successfully!")
                # Only a login that worked is worth remembering
                if not from_saved:
                    _clear_status()
                    if _ask_yes_no("Save this account for next time?"):
                        if save_account(username, password):
                            log_ok("Account saved in Windows Credential Manager."
                                   if sys.platform == "win32" else
                                   "Account saved in the system keyring.")
                        else:
                            log_warn("Could not save the account"
                                     + ("" if sys.platform == "win32"
                                        else " (pip install keyring)") + ".")

            # ================================================================
            # 2. TEST-CHOICE-SEITE
            # ================================================================
            log_info("Loading exam selection...")
            page.goto(
                "https://www.cert2brain.com/Server/Testchoice.aspx",
                wait_until="domcontentloaded",
            )
            time.sleep(2)
            # Logo & co. on this page are never question images
            site_images = collect_site_images(page)

            # ================================================================
            # 3. ANBIETER (Provider) wählen  — Telerik RadComboBox
            # ================================================================
            providers = rcbo_read_items(page, PROVIDER_COMBO)
            if not providers:
                log_err("Provider list is empty.")
                browser.close()
                return

            if "--all" in args:
                chosen_provider = _ALL_PROVIDERS
                log_info("All providers (--all).")
            else:
                _, chosen_provider = prompt_choice("Select provider:", [_ALL_PROVIDERS] + providers)
            all_mode = chosen_provider == _ALL_PROVIDERS

            if all_mode:
                # ── every exam of every provider, into the library ─────────
                download_all = True
                want_html, want_json = False, True
                log_info(f"Library: {_WH}{library.resolve()}{_R}")
                log_info("Fetching question counts from cert2brain.com...")
                fresh_counts = fetch_product_question_counts(page)
                if not fresh_counts:
                    log_err("Without question counts every exam would be skipped. Try again later.")
                    return
                log_ok(f"{len(fresh_counts)} entries loaded.")
                log_info(f"Reading the exam lists of {len(providers)} providers...")
                all_jobs = collect_all_exams(page, providers)
                jobs, done_jobs = split_done_jobs(all_jobs, library)
                if done_jobs:
                    log_ok(f"{len(done_jobs)} exam(s) already in the library \u2014 skipped.")
                planned = sum(lookup_question_count(e, fresh_counts) for _, e in jobs)
                log_info(f"{len(jobs)} exam(s) to download, about {planned:,} questions.")
            else:
                log_info(f"Selecting provider: {_WH}{chosen_provider}{_R}")
                if not rcbo_select(page, PROVIDER_COMBO, chosen_provider):
                    log_err(f"Could not select provider '{chosen_provider}'.")
                    return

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
                jobs = [(chosen_provider, e) for e in (exams if download_all else [chosen])]

                _, out_format = prompt_choice("Output format:", OUTPUT_FORMATS)
                want_html = "HTML" in out_format
                want_json = "JSON" in out_format

                # Fragenanzahlen einmalig von Products.aspx holen
                log_info("Fetching question counts from cert2brain.com...")
                fresh_counts = fetch_product_question_counts(page)
                if fresh_counts:
                    log_ok(f"{len(fresh_counts)} entries loaded.")
                else:
                    log_warn("Products.aspx not reachable.")

                if download_all:
                    if not fresh_counts:
                        log_err("Without question counts every exam would be "
                                "skipped. Try again later or download single exams.")
                        return
                    log_info(f"{len(jobs)} exams will be downloaded.")
                planned = sum(lookup_question_count(e, fresh_counts) for _, e in jobs)

            if download_all and planned:
                _RUN.update(total=planned, done=0, start=time.time())
            if download_all and keep_system_awake():
                log_info("Windows will not go to sleep while this run is going.")

            # ================================================================
            # 5–7. PRO PRÜFUNG: Fragen laden + Dateien speichern
            # ================================================================
            for exam_iter, (chosen_provider, exam_name) in enumerate(jobs):
                questions: list  = []
                _exam_start      = 0.0   # set accurately after exam page loads

                if download_all:
                    title = f"[{exam_iter + 1}/{len(jobs)}]  {exam_name}"
                    section(f"{title}  \u00b7  {chosen_provider}" if all_mode else title)
                    if _RUN.get("total") and _RUN["done"]:
                        left = estimate_remaining(_RUN["done"], _RUN["total"], time.time() - _RUN["start"])
                        if left is not None:
                            log_info(f"Overall: {_RUN['done'] * 100 // _RUN['total']}% done, "
                                     f"about {fmt_duration(left)} left.")
                    page.goto(
                        "https://www.cert2brain.com/Server/Testchoice.aspx",
                        wait_until="domcontentloaded",
                    )
                    time.sleep(2)
                    if not rcbo_select(page, PROVIDER_COMBO, chosen_provider):
                        log_err(f"Could not select provider — skipping {exam_name}.")
                        skipped.append(exam_name)
                        continue
                    time.sleep(1)

                # Never run Training Mode on whatever happens to be selected
                if not rcbo_select(page, EXAM_COMBO, exam_name):
                    log_err(f"Could not select exam '{exam_name}' — skipping.")
                    skipped.append(exam_name)
                    continue

                # ── Fragenanzahl ermitteln ───────────────────────────────────
                total_q = lookup_question_count(exam_name, fresh_counts)

                if not total_q and download_all:
                    log_warn("Question count unknown — skipping.")
                    skipped.append(exam_name)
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
                    "all providers" if all_mode else ("all" if download_all else "single"),
                    exam_name, chosen_provider, total_q
                )

                # ── Training Mode starten ────────────────────────────────────
                log_info(f"Starting Training Mode: questions 1–{chosen_count} ...")
                set_rad_numeric(page, START_Q_INPUT, 1)
                set_rad_numeric(page, STOP_Q_INPUT, chosen_count)
                try:
                    page.locator(f"#{TRAIN_BTN}").click(timeout=5000)
                except Exception:
                    try_click(page, ['input[value="Start exam"]', 'input[type="submit"]'])
                # Wait for the first question instead of a fixed pause
                if not wait_until(page, _JS_QUESTION_READY, 20):
                    log_warn("First question did not show up within 20 s; trying anyway.")
                log_ok("Exam started!")
                _exam_start = time.time()   # Zeitmessung neu starten nach Seitenladung

                # ── Fragen-Schleife ──────────────────────────────────────────────
                log_info("Processing questions automatically...")
                interrupted = scrape_exam(page, chosen_count, site_images,
                                          questions, _exam_start)

                _clear_status()
                log_ok(f"{len(questions)} questions processed.")
                dropped = drop_repeated_images(questions)
                if dropped:
                    log_info(f"Removed a repeated page image (logo) from "
                             f"{dropped} question(s).")

                # ── Ausgabe sofort speichern (HTML und/oder JSON) ─────────────
                if questions:
                    date_str  = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
                    safe_name = re.sub(r"[^\w\-]", "_", exam_name)
                    suffix    = "_partial" if interrupted else ""
                    base_path = Path.cwd() / f"Exam_{safe_name}_{date_str}{suffix}"
                    if all_mode:      # stable name, so a rerun can skip it
                        base_path = library_path(library, chosen_provider, exam_name).with_suffix("")
                    # steps of ordering questions live only in their image (OCR)
                    n_steps = add_exhibit_steps(questions)
                    if n_steps:
                        log_info(f"Read the steps of {n_steps} ordering question(s) from their images.")
                    builders = []
                    if want_html:
                        builders.append(("HTML", build_html, ".html"))
                    if want_json:
                        builders.append(("JSON", build_json, ".json"))
                    for label, builder, ext in builders:
                        try:
                            result = builder(questions, exam_name,
                                             base_path.with_suffix(ext),
                                             chosen_provider,
                                             partial=interrupted)
                            saved_files.append(result)
                            log_ok(f"{label} saved: {_WH}{result.name}{_R}")
                        except Exception as exc:
                            log_err(f"{label} error for {exam_name}: {exc}")
                            import traceback
                            traceback.print_exc()
                else:
                    log_warn(f"No questions for {exam_name} — nothing saved.")

                if all_mode and questions and deploy_to:
                    try:                       # the site fills up while the run goes on
                        _clear_status()
                        build_site(library, site_dir)
                        deploy_site(site_dir, deploy_to)
                    except Exception as exc:
                        log_warn(f"Site update/upload failed (continuing): {exc}")
                if _RUN.get("total"):
                    _RUN["done"] += chosen_count
                if interrupted:
                    raise KeyboardInterrupt   # stop the run (handled below)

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
    if all_mode:
        try:
            index = build_site(library, site_dir)
            log_ok(f"Site updated: {_WH}{index.resolve()}{_R}")
            if deploy_to:
                deploy_site(site_dir, deploy_to)
        except Exception as exc:
            log_err(f"Site build/upload failed: {exc}")
    if saved_files:
        print_summary(saved_files)
    else:
        log_warn("No files were created.")
    if skipped:
        log_warn(f"{len(skipped)} exam(s) skipped:")
        for name in skipped:
            print(f"     {_GY}{name}{_R}")

if __name__ == "__main__":
    main()
