# The prompt

Paste this into Claude to rebuild the app from zero. To extend this project instead, attach it and use the short prompt at the bottom.

---

Build a complete, runnable Django project called **SomaStreak**: a fun study site that gets university students to read every day and finish their degree. Give me working code, not an outline.

**Stack.** Django 5 with templates, plain CSS and plain JavaScript. No React and no build step. SQLite in development. In production: Railway from a Dockerfile, with Postgres and a private file bucket on Supabase. Mobile first, because most students use phones on slow data. Time zone Africa/Nairobi.

**Getting in.** A student types their name and registration number and is in. First time creates the account; next time both must match. Offer an optional PIN, required before joining a bet. Never show reg numbers to other students. First visit: set a daily goal and pick courses.

**Studying.** Start with three courses: CPE 312 Fluid Mechanics, CPE 315 Particle Technology, CPE 324 Mass Transfer. Each course is a shelf in the library and shows its materials as a winding path of big round buttons. PDFs and photos open inside the site with PDF.js and resume at the last page.

**Posting.** Any student types a course code and course title, then selects many files at once. They go to that course's shelf; a new code opens a new shelf. `cpe324` and `CPE-324` are the same course. PowerPoint and Word files are converted to PDF on the server with LibreOffice. Several photos can form one paper. Send files one by one with progress and retry, shrink photos in the browser, skip files already on the shelf, check real file contents, and hide a material after three reports.

**Reader and order.** Pages stay sharp at any zoom (pinch, double tap) and text can be selected and copied. Notes are put in reading order by AI from what is inside them, not only by file name; past papers go last.

**Go to.** A button in the reader suggests the pages a student likely needs next (the steam table for this problem), here or in another document of the course, with a one-tap way back to the exact spot.

**No repeated questions.** A student never gets the same quiz question twice, not even with only the numbers changed. When they run out, AI writes new ones: backwards problems, what-ifs, spot the mistake, real equipment, limits, combined ideas.

**Admin.** One owner account, the only one with a password, that also studies like everyone else. It alone sees everyone's activity, including who came once and never returned. AI looks inside every new post before classmates see it, and holds anything that isn't study material for the owner to verify or delete. The owner can warn, ban (posting only or fully, for a time or for good), announce, close sign-ups and pause posting.

**Timer.** It runs only while the reading page is visible and in use. It pauses when the student leaves, closes the tab, goes offline or is idle for 5 minutes, and continues later the same day. The server must calculate the time, so changing the clock or opening many tabs earns nothing.

**Streak.** Reaching the daily goal adds one day. Missing it resets the streak. Goal changes start tomorrow. Keep one record per student per day as the source of truth.

**Privacy.** Progress is visible only to people who share a study room. Everyone else is just a name with a lock. Peeking costs 100 coins and lasts until midnight. Knocking on a locked profile gets a teasing remark about the visitor's own progress, never a hint about the other student's.

**Rooms.** Create a room and invite friends by link, code or WhatsApp. Show live progress, the last 7 days, and a monthly report with a day-by-day grid.

**Live.** Use web sockets (Django Channels) so status, progress, nudges, challenges and bets appear at once on every open page. When the app is closed, send a phone notification.

**Bets.** Members opt in before the start date to a stake, a minimum number of minutes a day and a length. Whoever misses a day owes the stake, split among survivors. Today is never judged until it is over. The app only keeps score and never handles money. The person who owes cannot mark it paid.

**More features.** XP with funny level titles, coins, three daily quests, sick notes that save a streak (not in bets), badges, exam countdown, course quizzes written by students, one funny preset nudge per friend per day, a shop for mascot outfits, a study heatmap. Light mode by default for everyone, with a button on every page to switch to dark. On phones the study timer is always visible in the reader.

**Look.** The energy of Duolingo (chunky buttons, confetti, a mascot with opinions) but original: matatu yellow on dark ink, and a judgmental marabou stork called Korongo, drawn in SVG.

**Voice.** Korongo's remarks depend on the time, progress, streak and exams. Teasing, never cruel. Rotate tones (dry, dramatic, hype, soft, auntie, coach) and do not repeat a line the student heard recently. Examples:
- 9pm, nothing studied: "I thought you were going to laze around all day long. Anyway, let's save the semester."
- Morning: "Hello Peter. That degree won't earn itself."
- Came back to the tab: "Was WhatsApp worth it? Continue."

**Finish line.** Include migrations, admin, a deployment guide, automated tests for the timer, streaks, bets, login and uploads, and a README. Run the tests and click through it in a browser before you say it's done.

---

## Short prompt for adding to this project

> This is SomaStreak, a Django 5 project with templates and no React. Read `README.md`, `study/services.py`, `study/game.py` and `rooms/services.py` first. Keep the existing style and Korongo's voice. Add: **[your feature]**. Write tests for it and run the whole test suite.
