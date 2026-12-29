# Put it online: Railway + Supabase

Railway runs the app. Supabase keeps the database and the uploaded files, so nothing is lost when you redeploy.

## 1. Supabase

1. Create a project at supabase.com. Pick a region in Europe, the closest to Kenya that Railway also has. Choose a database password with **letters and numbers only**, because symbols break the connection link.
2. **Storage > New bucket**. Name it `materials`. Leave **Public** switched **off**.
3. **Storage settings > S3**: copy the **endpoint** and **region**, then create an **access key**. The secret is shown once, so copy it now.
4. Click **Connect** at the top and copy the **Session pooler** link (port `5432`). Put your password in it. Don't use "Direct connection": on the free plan it needs IPv6.

## 2. GitHub

```bash
git init
git add .
git commit -m "SomaStreak"
git branch -M main
git remote add origin https://github.com/YOU/YOUR-REPO.git
git push -u origin main
```

`.gitignore` already keeps your `.env`, database and uploads out. Never put real keys in `.env.example`.

## 3. Railway

1. **New Project > Deploy from GitHub repo**, and pick the repo. It finds the `Dockerfile` by itself. Builds take a few minutes, because the PowerPoint converter is large. The first deploy fails until the variables exist. That's expected.
2. Open the service, **Variables > Raw Editor**, and paste this with your own values:

```
SECRET_KEY=
DATABASE_URL=
SUPABASE_S3_ENDPOINT=
SUPABASE_S3_REGION=
SUPABASE_S3_ACCESS_KEY=
SUPABASE_S3_SECRET_KEY=
SUPABASE_BUCKET=materials
```

   Make a `SECRET_KEY` with: `python -c "import secrets; print(secrets.token_urlsafe(50))"`

3. **Settings > Networking > Generate Domain**. That's the link you share.
4. **Settings > Deploy > Healthcheck Path**: `/healthz`. Keep replicas at 1: live updates travel inside one server. If you ever need more, add a Redis service in Railway and set `REDIS_URL`.
5. Deploy. The log should say `File storage works`, `PowerPoint and Word converter: ready`, `Formula drawing: ready` and `Admin account: ready`.
6. Log in on the front page with the owner's reg number and password, then change the password under **Control room > Settings**. Forgot it later? Add a variable `RESET_ADMIN_PASSWORD` with a new one, let it redeploy, log in, then delete the variable.

Every later `git push` redeploys and updates the database by itself.

## Turn on the AI helper (optional, free)

1. Go to https://aistudio.google.com/apikey, sign in with Google and create an API key. Don't add a card, and it stays on the free tier.
2. In Railway, open **Variables** and add `GEMINI_API_KEY` with that key. Never put it in GitHub or in a chat.
3. After the redeploy, the log should say `AI helper: ready`.

Without the key everything else works. The Ask button hides, and checkpoints and challenges use questions students wrote (at least 3 per course).

- Each student gets 15 questions a day. Change it with `ASK_PER_DAY`.
- "Go to" suggestions are made once per page and shared. Each student can trigger 25 new ones a day (`GOTO_PER_DAY`).
- New posts are checked in batches of up to 8, one request each.
- Quiz questions are made per 5 pages and shared by everyone, which saves quota. A student who has done them all gets a new set, at most 10 sets a day each (`QUIZ_SETS_PER_DAY`).
- The free limit is shared by the whole class and resets at midnight Pacific time (10 or 11am in Kenya). See yours at https://aistudio.google.com/rate-limit.
- If Google retires a model, set `GEMINI_MODELS=new-model-name`. No code change needed.
- On the free tier, Google may use what is sent (the page and the question) to improve its products, and people may review it. The app sends no names or reg numbers. Google's terms also require users to be 18 or older.

## Live updates and app sleeping

Web sockets need no setup on Railway. Open pages keep a connection, so on Railway Free the app sleeps less often and uses more of the monthly credit.

## If it fails, read the deploy log

| Log says | Fix |
|---|---|
| `Set DATABASE_URL and the SUPABASE_* variables` | A variable is missing. |
| `Can't write to the Supabase bucket` | Wrong bucket name, endpoint, region or key. |
| `password authentication failed` | Wrong password in `DATABASE_URL`. |
| `Network is unreachable` | You used the direct link. Use the Session pooler. |
| Page says `Bad Request (400)` | Using your own domain? Set `ALLOWED_HOSTS=yourdomain.com`. |

## Watch the free limits (checked December 2026)

- Supabase Free holds 1 GB of files, 50 MB per file, and 5 GB of downloads a month. At about 5 MB a PDF, that's roughly 200 PDFs.
- Supabase Free pauses a project after a week with no activity. Restore it from the dashboard.
- Converting a 40-slide PowerPoint used about 400 MB of memory in testing, on top of the app itself. Railway Free gives 0.5 GB, so it can crash there. Plan on Hobby, or ask people to post PDFs until you upgrade.
- Railway Free sleeps when idle, so the first visit is slow. Hobby stays on.
- Check supabase.com/pricing and railway.com/pricing before you pay for anything.

Download a copy of the files and database now and then, since the free plan has no backups.
