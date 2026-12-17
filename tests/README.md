# Tests

Offline tests; none of them log in or contact cert2brain.com. They run on Python 3.11+. `test_fixes.py` also needs Pillow, and `test_browser.py` needs Playwright with its Chromium.

| Script | What it checks | Run |
|---|---|---|
| `test_fixes.py` | password keys, question-count parsing, answer matching, combo selection, HTML page (escaping, Unicode, exhibits), JSON export | `python test_fixes.py ../cert2brain_downloader.py out` (needs Pillow) |
| `test_images.py` | logo/site-image filtering, image cache, progress parser; writes a cleaned `_fixed.json` | `python test_images.py ../cert2brain_downloader.py <export.json> out` |
| `test_account.py` | saved account in Windows Credential Manager (uses a separate test entry, removed afterwards) | `python test_account.py ../cert2brain_downloader.py` |
| `test_browser.py` | the real `scrape_exam()` loop in Chromium against a local mock of the Training Mode page (postback and AJAX variants), speed per question | `python test_browser.py ../cert2brain_downloader.py fixtures/logo.png out` |
| `test_site.py` | ETA helpers, library resume logic, site build and incremental rebuilds | `python test_site.py ../cert2brain_downloader.py <export.json> <rules.json> fixtures/mock.json out` |

Set `PYTHONIOENCODING=utf-8` on Windows so the console can print the Unicode test names.
