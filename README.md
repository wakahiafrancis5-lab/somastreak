# SomaStreak

Study app for university students: read your notes on the site, hit a daily goal, keep the streak, and bet your friends you won't break it. Django 5.2 with templates and plain JavaScript. No React, no build step.

## Run it

You need Python 3.10 or newer.

**Windows:** double-click `setup.bat` once, then `start.bat` every time you want to open it.

**Many slides with formulas?** Put `convert-slides.bat` in the folder with them and double-click it. PowerPoint turns them all into PDFs, which look exactly right. Post those with "Replace my older posts" ticked.

**Mac, Linux, or by hand:**

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

- Students: http://localhost:8000. Enter a name and reg number.
- Admin: log in on the front page with the owner's reg number (`OWNER_REG` in `config/settings.py`). It asks for a password. Then open **Control room**. The raw database editor is at `/admin/`.
- Run the tests: `python manage.py test`

## Rules of the game

| Thing | How it works |
|---|---|
| Timer | The browser pings every 15 seconds while the page is visible and in use. The server counts the real time between pings, so extra tabs earn nothing. Leaving, closing, 5 idle minutes or no internet pauses it. |
| Streak | Goes up once the daily goal is reached. A day resets at midnight, `TIME_ZONE`. |
| Changing the goal | Takes effect tomorrow, so nobody shrinks today's goal at 11:58pm. |
| Sick note | Covers one missed day automatically. New students get one, then one every 7 streak days (max 3), or buy with coins. Doesn't count in bets. |
| Bets | Everyone joins before the start date. Each day needs your own goal **and** the bet's minimum minutes. Break it and you owe the stake, shared among survivors. The app only keeps score; no money moves through it. Someone else in the bet confirms payment. |
| Posting | Type a course code and title, then pick many files. `cpe324` and `CPE-324` land on the same shelf. A new code opens a new shelf. The first title for a code wins; an admin can edit it. The same file is never stored twice on one shelf. |
| Formulas | Equation Editor and MathType formulas are redrawn as exact shapes before converting (`study/metafile.py`, `study/officefix.py`). Post an old PowerPoint again to refresh its formulas. |
| Reading order | Sorted by name at once, then by AI, which reads how each file starts (`study/arrange.py`). Runs about half a minute after the last upload. Changing "order" on a material in the admin pins that course to your order. |
| PDF reader | Pages are redrawn at every zoom level, with selectable text on top. Scans and photos have no text to select. |
| Go to | Suggests the page a student needs next. Named tables, figures, equations and pages are matched at once (`study/indexer.py`, `study/goto.py`), here or in the course's other documents. Gemini adds the rest, once per page for everyone. 25 new pages a day each (`GOTO_PER_DAY`). |
| Control room | Only for the owner (`accounts/control.py`). Who really uses the app, every student's activity, held and reported posts, warnings, bans, announcements and site switches. The owner still studies like everyone else. |
| Post check | A new post is hidden until Gemini has looked inside (`study/review.py`). Study material appears by itself, anything else waits for the admin. If the AI is out, posts go up and are checked later. |
| Checkpoints | A page counts as read after 10 seconds on screen. After about 5 pages, 3 questions pop up; 2 right passes. Failing or running away gets a remark. Nobody gets the same question twice unless they ask: when a student has used up a set, Gemini writes new ones from other angles, and near copies are thrown away. Questions come from the pages themselves (Gemini) or from students if there is no key. |
| Ask Korongo | Sends the page being read and the question to Gemini. 15 a day each. See DEPLOY.md for the free key. |
| Room challenges | Same questions for the whole room before a deadline. One answer each, faster wins ties, winner gets 20 coins. |
| Live updates | Web sockets (`live/`, Django Channels). Status, progress, nudges, challenges and bets show at once on every open page. |
| Phone notifications | Nudges, challenges and new bets reach phones with the app closed, once a student taps "Turn on" on Today or Me. iPhones need the app added to the Home Screen first. No keys to set up. |
| Online and last seen | Only people who share a study room see it. "Online" means the app is on their screen right now. Closing it or switching away ends it at once. |
| Who sees progress | You, and anyone who shares a study room with you. Everyone else sees only your name, unless they pay 100 coins to peek until midnight (`PEEK_PRICE`). |
| Uploads | PDF, PowerPoint, Word, JPG, PNG, WebP, up to 50 MB each. PowerPoint and Word become PDFs on the server through LibreOffice (`study/convert.py`), one at a time. Photos are shrunk in the browser first. Only logged-in users can open them. Three reports hide a material until the admin clears it in the control room. |

## Where to change things

| Want to change | File |
|---|---|
| AI instructions and models | `study/ai.py`, `GEMINI_MODELS` |
| Korongo's lines and tones | `study/remarks.py` |
| XP, coins, quests, badges, shop, nudges | `study/game.py` |
| Colours and style | top of `static/css/app.css` |
| Timer, streak logic | `study/services.py` |
| Bets and monthly report | `rooms/services.py` |
| Limits (upload size, idle time) | bottom of `config/settings.py` |

## Login and safety

A name and reg number are not secret, so anyone who knows both can log in as that student. Each student can set a PIN under **Me**, and must set one before betting. Admins can reset a forgotten PIN: Users, select, "Reset PIN". Reg numbers are never shown to other students. Admin accounts can't use the quick login.

The timer shows that a page was open and in use. It can't prove someone was reading.

## Go live

See [DEPLOY.md](DEPLOY.md): Railway runs the app, Supabase keeps the database and the files.

The starting courses (CPE 312, CPE 315, CPE 324) are added by `study/migrations/0003_first_courses.py`.

Bundled: PDF.js (Apache 2.0), Fredoka and Figtree fonts (SIL OFL).
