# 💻 cert2brain Exam Scraper — C2B DL

<img width="637" height="247" alt="grafik" src="https://github.com/user-attachments/assets/950dd66f-7e17-42b3-b774-3100fd86e5af" />

---

## Disclaimer

> **This tool is intended for personal study purposes only.**  
> It automates interaction with cert2brain.com using your own valid credentials.  
> You are solely responsible for ensuring your use complies with cert2brain's Terms of Service.  
> The author provides no warranty and accepts no liability for any consequences arising from the use of this software.  
> **A valid, active cert2brain Premium account is required.**

> **Platform:** Tested on **Windows 10 / 11** only. macOS and Linux are not officially supported.

---

## Summary

Automates downloading exam questions from **cert2brain.com** and turns them into a self-contained **HTML study page** with a quiz mode.

**What the tool does:**

1. Opens a Chromium browser and logs in with your credentials.
2. Automatically fetches the question count per exam from the product page.
3. Starts Training Mode and steps through all questions automatically.
4. Randomly selects an answer, clicks *Check*, and reads the correct answer from the page.
5. Generates an **HTML** page (`Exam_<ExamName>_<Date>.html`) — see [HTML study page](#html-study-page).
6. Optionally (or instead) writes a **JSON** file (`Exam_<ExamName>_<Date>.json`) for use in other tools.

**Modes:**
- Download a single exam
- **Download all exams** of a selected provider in one unattended run
- **All providers:** every exam on cert2brain into a resumable library, plus a private study website with all exams (see [Every exam and the study site](#every-exam-and-the-study-site))

---

## Requirements

| Requirement | Details |
|---|---|
| **cert2brain Premium Account** | ⚠️ **Mandatory.** Free accounts only get the first 10 questions. |
| Windows 10 / 11 | Only tested platform |
| Python 3.10+ | [python.org](https://www.python.org/downloads/) |
| playwright >= 1.61.0 | `pip install playwright` |

---

## Setup

```bat
python -m pip install -r requirements.txt
python -m playwright install chromium
python cert2brain_downloader.py
```

---

## Usage

```
python cert2brain_downloader.py
```

### Step by step

1. Enter your **username / e-mail** (cert2brain.com account — Premium required).
2. Enter your **password** — input is masked (shows `*` per keystroke, Backspace supported).
   After a successful login the tool offers to **save the account**; next time, press Enter to use it.
3. Select a **provider** from the numbered list (e.g. Microsoft, CompTIA ...), or `[ ALL PROVIDERS ]` for every exam.
4. Select an **exam** — or choose `[ DOWNLOAD ALL EXAMS ]` for a full provider download.
5. Select the **output format**: `HTML`, `JSON` or `HTML + JSON`.
6. The tool runs fully automatically through **all** questions of the selected exam.
7. The files are saved in the current working directory: `Exam_<Name>_<YYYY-MM-DD_HH-MM>.html` / `.json`

### Saved account

- On Windows the account is stored in **Windows Credential Manager** (entry `cert2brain-downloader` under *Windows Credentials*), encrypted for your Windows user. The password is never written to a file.
- On other systems it is stored in the system keyring if the optional `keyring` package is installed (`pip install keyring`).
- At the prompt `Use saved account ...? [Y/n, f = forget]`: **Enter** uses it, **n** logs in with another account, **f** deletes the saved one.
- If cert2brain rejects the saved login, it is removed automatically.
- To delete it without logging in: `python cert2brain_downloader.py --forget`

### HTML from an existing JSON export

Rebuild the HTML page from a JSON export without logging in or scraping again:

```
python cert2brain_downloader.py --html Exam_AZ-104_2026-12-01_14-30.json
```

The page is written next to the JSON file with the `.html` extension. Several files can be given at once.
Add `--rules <rules.json>` to show a "rule to remember" after each answer and progress per topic (format: `{"topics": [{"id", "name", "questions": [numbers]}], "rules": [{"when", "answer", "questions": [numbers]}]}`). Optional keys: `"objectives"` (`[{"id", "name", "weight": "30–35%", "weight_from": [{"date", "weight"}], "topics": [ids]}]`, the official exam objectives; `weight_from` switches the weight when the learner's exam date is on or after `date`), `"outline_change"` (`{"date", "note"}`) and `"cases"` (`[{"id", "name", "sub", "questions": [numbers]}]`, case studies practised in exam order).

### Every exam and the study site

Choose `[ ALL PROVIDERS ]` as the provider. The tool then:

1. reads the exam list of every provider and the question counts from cert2brain's product page,
2. skips exams that are already complete in the library (a rerun continues where the last one stopped; partial exams are downloaded again),
3. downloads the rest one by one into `c2b-library/<Provider>/<Exam>.json`,
4. builds the study site in `c2b-site/` at the end, also after Ctrl+C.

The status line shows the estimated time left for the current exam (`ETA`) and, in multi-exam runs, the overall progress and time left (`ALL 21% ETA 3:12:40`), based on the planned question counts and the pace so far, page loads included. A full run over all providers can take many hours; it is safe to stop and restart.

Options: `--library <dir>` (default `c2b-library`), `--out <dir>` (default `c2b-site`).

Unattended run: `python cert2brain_downloader.py --all --deploy`

- `--all` selects all providers without the menu and uses the saved account without asking (it asks for username and password only if none is saved).
- `--deploy [user@host]` updates the site after every finished exam and uploads the changes to the server (default `root@192.168.2.163`, SSH key login), so new exams appear while the run goes on.
- During multi-exam runs Windows is kept from idle-sleeping (only while the tool runs; no settings are changed).

Build or update the site from an existing library without logging in:

```
python cert2brain_downloader.py --site c2b-library --out c2b-site
python cert2brain_downloader.py --site c2b-library --out c2b-site --deploy   # and upload
```

Only exams whose JSON (or rules, or this script) changed are rebuilt; `--force` rebuilds all. Put a rules file next to an exam as `<Exam>.rules.json` to enable rule feedback for it. A study guide saved as `<Exam>.guide.html` is published next to the exam page and linked from its header.

The site is a folder of static files: `index.html` (catalogue with a Today panel — answers today, streak, reviews due across all exams, "Study now" — plus search, provider filter, "continue learning", progress and last mock score per exam) and one study page per exam with a link back. Serve it with any web server, for example on a home server in your own network, so you can open it on the iPhone in Safari and add it to the Home Screen. Learning progress is stored per browser; the catalogue reads it from the exam pages because they share the same origin.

#### Publishing on a home server (home network only)

`deploy/` holds a ready setup for a Debian server with nginx:

```bash
# once: nginx site on port 8090, allowed only from 192.168.2.0/24, IPv4 only, no sign-in
ssh root@192.168.2.163 'bash -s' < deploy/install-server.sh

# after each download / site build (Git Bash): uploads only changed files
bash deploy/deploy-site.sh c2b-site          # --full re-sends everything
```

The deploy script compresses the pages on the server once (nginx `gzip_static`), so a 7.6 MB exam page goes over the network as about 5 MB. Set `C2B_HOST=user@host` for another server, `PORT=...` for another port in `install-server.sh`, and adjust the `allow` line to your network.

On the iPhone (same Wi-Fi): open `http://<server-ip>:8090/` in Safari → Share → **Add to Home Screen**. The Home Screen app keeps its progress; in a normal Safari tab, website data can be cleared after 7 days without a visit.

#### Serving it from a Windows PC instead

`serve-site.ps1` serves `c2b-site/` on the PC's home-network address, port 8090 (`Ctrl+C` stops it). It stops a leftover copy first, because two Python servers can share the port on Windows. If Windows Firewall blocks the Python it uses, allow it for private networks or point the script at an allowed interpreter. Progress is stored per address, so moving the site to another address starts with empty progress unless you restore a backup.

### Stopping

Press **Ctrl+C** to stop. The questions collected so far for the running exam are still saved, with `_partial` added to the file name.

---

## HTML study page

One file per exam with everything inside it (styles, script and images), so it opens offline in any browser and can be shared as is.

- **Learn** opens practice sessions built on spaced repetition:
  - one question at a time, with a big **Next** button at the bottom (made for the phone),
  - questions that are due come first, then new ones, topics mixed,
  - a wrong answer comes back a few questions later and again soon after; right answers come back after 1, 3, 7, 16 and 35 days; **I guessed** keeps a lucky answer from counting as known,
  - a summary after each session, "Learn by objective" right under Start session (the official exam objectives with their weights, each with its topics; ordered by how often they are asked or weakest first; one button practises the three most-asked topics that are not mastered yet; case studies in exam order), mistakes-only and marked-only sessions,
  - progress per topic and overall (mastered = answered right at the 7-day stage or later),
  - an **exam-date plan**: set your exam date and the new questions are spread so you have seen all of them the day before; a checklist shows today's reviews, new questions, mistakes and when to take a mock exam,
  - a **daily goal** with streak, and a cap on new questions per day (20 by default; too many new questions at once hurts retention — "Extra new questions" lifts it),
  - an **estimated exam score** from your answers so far, shown against the 70% pass mark,
  - **Mock exam** (25 or 50 questions, 2 minutes each): spread over the topics like the real exam, no feedback until the end, free navigation, flags and an overview; then score, pass/fail, results per topic and "Review mistakes" with the rule for each. The answers also count for your reviews.
  - **Back up / Restore** progress as a file (Safari on iPhone may clear website data after 7 days without a visit; the Home Screen app is exempt).
- **Rule to remember:** with a rules file, the matching decision rule appears after every answer.
- **iPhone:** touch drag and drop (hold a tile briefly, then drag; tapping also works), safe areas for the notch and home bar, no zoom on the search field, larger tap targets, Home Screen icon.
- **Study mode** shows every question with the correct answers marked.
- **Quiz mode** hides the answers. Click an answer (or press `1`–`8`); single-answer questions are checked at once, multi-answer questions once you have picked as many answers as the question needs. Right and wrong picks are shown, the score and a progress bar run along the top, and **Try again** resets one question.
- **Question grid** on the left (a drawer on small screens) shows marked, right and wrong questions and jumps to any of them.
- **Search** across question and answer text, plus filters: Marked, Unanswered, Wrong, Multiple answers, With exhibit, No answer found.
- **Drag-and-drop questions are rebuilt as real tasks.** cert2brain shows them as an image plus every possible combination as options; the page turns them back into the actual exercise:
  - *Matching* ("move the appropriate solutions to the correct requirements"): requirements and solution tiles are read from the option texts. Drag a solution onto a requirement, or click a slot and then a solution. Solutions can be used more than once.
  - *Ordering* ("arrange them in the correct order"): the steps only exist in the image, so they are read with the **Windows built-in OCR** (no extra software). Drag steps into the numbered slots or click them in sequence; drag between slots to swap.
  - **Check** marks every slot right or wrong and shows the correct answer for wrong ones. Keys `1`–`9` place a tile, `Enter` checks. The original image stays available under *Original exhibit*.
  - On other systems than Windows, ordering questions keep their image and options.
- **Exhibits** open enlarged on click.
- **Marks** (star or `M`), quiz answers, mode and theme are remembered in the browser for that exam.
- **Light and dark theme**, following the system setting by default (`T` switches).
- **Keyboard:** `/` search, `J`/`K` next/previous, `1`–`8` pick, `R` try again, `M` mark, `Q` study/quiz, `T` theme.
- **Print** (Ctrl+P) gives a clean answer sheet with the correct answers marked, which can also be saved as PDF.

If no correct answer could be detected, the question shows a note and cert2brain's feedback text instead of a guessed answer.

---

## JSON structure

UTF-8, one file per exam. Images are embedded as base64.

```json
{
  "exam": "AZ-104 Microsoft Azure Administrator",
  "provider": "Microsoft",
  "source": "cert2brain.com",
  "generated": "2026-12-01T14:30:00",
  "partial": false,
  "total_questions": 508,
  "questions_with_answer": 506,
  "questions": [
    {
      "number": 1,
      "question": "Question text ...",
      "answers": [
        { "letter": "A", "text": "First option", "correct": false },
        { "letter": "B", "text": "Second option", "correct": true }
      ],
      "correct": ["B"],
      "explanation": "Feedback text shown by cert2brain after Check",
      "image": { "mime_type": "image/png", "base64": "iVBORw0KGgo..." }
    }
  ]
}
```

`image` is `null` for questions without an image. `partial` is `true` when the run was stopped with Ctrl+C.

---

## File structure

```
release/
├── cert2brain_downloader.py   # Main script
├── requirements.txt           # Python dependencies
└── README.md                  # This file
```

HTML and JSON files are saved **in the directory from which the script is launched**.

---

## Notes

- The browser opens **visibly** (not headless) to avoid bot detection by cert2brain.
- The status line shows how long the current exam (and, in multi-exam runs, the whole run) will still take.
- The tool waits for each page change itself (Check, Next) instead of fixed pauses, reads each question in one browser call and downloads a shared exhibit only once; tracking scripts are blocked. If a page change is not seen within 10–15 s, it continues anyway and reports how often that happened.
- On timeout, the current question is skipped and the tool continues automatically.
- In "Download all exams" mode the run can take several hours depending on provider size. Exams that can't be selected or have no known question count are skipped and listed at the end.
- Correct answers are detected by reading the color styling of answer labels after *Check*.
- Question images (diagrams, screenshots) are embedded directly below the question text. Site images such as the cert2brain logo are recognised (they already appear on the exam selection page, or repeat across many questions) and are not attached to questions.
