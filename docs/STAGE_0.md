# Stage 0: hosting test

> This page is the record of a finished test. The test code was removed afterwards; it is in the Git history at commit `fe8357b`.

This small app answers one question before we build anything bigger: can Vercel's free plan run our pipeline?

## Deploy

1. **Neon** (database)
   1. Open https://console.neon.tech and create a project. Choose **AWS US East 1 (N. Virginia)**, which is close to Vercel's default region.
   2. On the project dashboard, click **Connect** and copy the connection string. It starts with `postgresql://`.
2. **GitHub**: from this folder, run `gh repo create lh2-data-scout --public --source . --push`
3. **Vercel** (hosting)
   1. Open https://vercel.com/new and sign in with GitHub.
   2. Click **Import** next to `lh2-data-scout`. If it is missing, allow Vercel to see the repo when it asks.
   3. Check that the framework preset says **Container**. If not, choose it.
   4. Open **Environment Variables** and add two:
      - `HOSTING_TEST_TOKEN`: the value from your local `.env` file
      - `DATABASE_URL`: the Neon connection string
   5. Click **Deploy** and wait for it to finish.
   6. On the project page, copy the address under **Domains**, not the longer address of a single deployment. Vercel can put a login page in front of those.

## Run the checks

Replace the address with yours.

1. Checks 1 to 3, about three minutes: `python scripts/check_hosting.py https://YOUR-APP.vercel.app`
2. Close the Neon tab and every tab showing the app, because either can keep things awake. Wait **8 minutes**.
3. Check 4: `python scripts/check_hosting.py https://YOUR-APP.vercel.app --check 4`

Screenshots are saved in `hosting-test-output/`.

## What each check proves

| Check | Why the pipeline needs it | How it can fail |
| --- | --- | --- |
| 1. Browser | Reading company websites needs a real browser within 2 GB of memory | Chromium crashes or runs out of memory |
| 2. 120 seconds | One company takes minutes to research and judge | Vercel cuts the request off |
| 3. Caller hangs up | Sync starts the worker and does not wait for it | The server is paused and the row is finished late, or never |
| 4. Cold start | Both free services fall asleep after 5 quiet minutes | The app cannot reach the database after waking |

Check 3 uses the database's clock and stays silent while it waits. Asking "are you done?" too early could wake a paused server and hide the problem.

If check 4 says `app_was_cold: False` or `database_was_asleep: False`, something was still awake. Wait 8 minutes and try again; it is not a hosting failure.

## If a check fails

- Check 1 or 2: move to Google Cloud Run (needs a card), or Render with a hosted browser.
- Only check 3: sync starts the GitHub workflow instead, and that keeps the connection open.
