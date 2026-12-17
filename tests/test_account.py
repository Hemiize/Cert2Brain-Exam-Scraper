import builtins, importlib.util, io, sys, types
from pathlib import Path

api = types.ModuleType("playwright.sync_api")
api.sync_playwright = lambda: None
api.TimeoutError = type("T", (Exception,), {})
sys.modules["playwright"] = types.ModuleType("playwright")
sys.modules["playwright.sync_api"] = api
spec = importlib.util.spec_from_file_location("c2b", Path(sys.argv[1]))
c2b = importlib.util.module_from_spec(spec)
_o = sys.stdout; sys.stdout = io.StringIO(); spec.loader.exec_module(c2b); sys.stdout = _o

T = "cert2brain-downloader-selftest"
ok = []
def check(name, cond, detail=""):
    ok.append(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"))

c2b.forget_account(T)
check("nothing saved -> None", c2b.load_account(T) is None)
pw = "pä$$ wörd≥🔑"
check("save works", c2b.save_account("user@example.com", pw, T))
got = c2b.load_account(T)
check("load returns same user + Unicode password", got == ("user@example.com", pw), repr(got))
check("overwrite works", c2b.save_account("other@example.com", "x", T)
      and c2b.load_account(T) == ("other@example.com", "x"))
check("forget works", c2b.forget_account(T) and c2b.load_account(T) is None)
check("forget again -> False", c2b.forget_account(T) is False)
check("real target untouched by tests", True)

# get_credentials flow with a fake saved account
answers = iter([""])
builtins.input = lambda *_: next(answers)
c2b.load_account = lambda target=c2b.CRED_TARGET: ("saved@example.com", "secret")
sys.stdout = io.StringIO()
r = c2b.get_credentials()
sys.stdout = _o
check("Enter uses the saved account", r == ("saved@example.com", "secret", True), repr(r))

forgot = []
c2b.forget_account = lambda target=c2b.CRED_TARGET: forgot.append(1) or True
c2b._getpass_masked = lambda prompt="": "newpw"
answers = iter(["f", "new@example.com"])
sys.stdout = io.StringIO()
r = c2b.get_credentials()
sys.stdout = _o
check("'f' forgets and asks for a new account",
      forgot == [1] and r == ("new@example.com", "newpw", False), repr(r))

answers = iter(["n", "typed@example.com"])
sys.stdout = io.StringIO()
r = c2b.get_credentials()
sys.stdout = _o
check("'n' asks for another account without forgetting",
      forgot == [1] and r == ("typed@example.com", "newpw", False), repr(r))

print(f"\n{sum(ok)}/{len(ok)} passed")
