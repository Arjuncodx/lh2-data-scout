# LH2 Data Scout: design and build plan

Dec 29, 2026 · @Arjun

## Instructions for Claude Code

Build the project described in this document, one stage at a time. The design is approved: do not redesign it or add features. First save this whole document as PLAN.md in the repo, then do only stage 0 and stop.

### Rules

- Never print, log or commit secrets. Add .env to .gitignore before the first commit, and create .env.example with variable names only.
- Stop after each stage. Show what was built, the real test output and the exact steps for Arjun to check it. Wait for “Stage passed” before going on.
- Never say something works without running it. If it cannot be run here, say so.
- Write tests for scoring, quote checking, duplicates, retries and URL safety. Tests use saved LLM answers, never live API calls.
- Use Gemini 3.5 Flash-Lite for all development runs, to save the 3.8 Flash limit.
- If the plan is unclear or something in it does not work, explain the problem and ask before changing the design.
- Explain each stage in simple words, because Arjun must defend it in a video.
- When an account, key or setting is needed, give exact click-by-click steps. Keys go in .env or the host’s settings, never in the chat.

### Stages

| Stage | Build | Passed when |
| --- | --- | --- |
| 0 | Hosting test: a small FastAPI app and Dockerfile | All four hosting checks have a real result |
| 1 | Database, queue, Sheet reading and writing | A new row gets an ID and a “Queued” status, with no duplicates after a second sync |
| 2 | Browser, privacy and terms, jobs, news | One company has saved signals and a screenshot |
| 3 | Extract, check quotes, judge, score | One real row becomes a verdict on the live URL |
| 4 | Sheet trigger, both GitHub workflows, Run_History | A row runs with nobody clicking |
| 5 | Challenger, backup models, retries, safety checks | A dead site does not affect its neighbours |
| 6 | Dossier page, filters, Run now button | Every claim opens to its quote and link |
| 7 | Full tests, comparison with the 12 labels, README | All pass checks are green |

### Stage 0 in detail

Build a small FastAPI app with a Dockerfile for Vercel’s container runtime. It listens on the PORT variable, or port 80 if that is not set. Protect every test endpoint with a token from an environment variable. The endpoints check that:

1. Chromium opens a website and returns a screenshot, reporting memory and CPU seconds.
2. A request can run for 120 seconds.
3. Work continues after the caller disconnects, proven by a row written to Neon.
4. The app starts from cold and reconnects to a sleeping Neon database, reporting the time taken.

Then give the exact steps to deploy it and run each check.

## The goal

The agent answers one question for LH2’s Founder’s Office: should LH2 approach this company to license its data? A company name goes into a Google Sheet, and a verdict with proof comes back. The deadline is 30 December 2026, end of day.

This definition of fit comes from LH2’s own site. LH2 licenses private institutional data, says supply depends on finding owners and signing them one at a time, and also builds training environments from real software. It is our reading, and the README will say so.

## What 10/10 means

Every check below must pass on the live URL, not on a laptop.

| The brief asks for | Our pass check |
| --- | --- |
| Works end to end | Add a row, touch nothing else, and a verdict appears in the Sheet |
| Survives failure | Add a dead website between two good ones; both good ones finish and the dead one gets an honest status |
| No duplicates | Run the same Sheet twice, then sort it and run again; row and company counts do not change |
| Grounded judgment | Every claim opens to an exact quote and its source link |
| Weak evidence lowers confidence | Remove a supporting source in a test and the confidence falls |
| Runs itself | A GitHub scheduled run appears in the Run_History tab with no click |
| Choices explained | The README gives the reason for each tool and what comes next |

## How the agent judges a company

The LLM makes the judgment; plain code checks its proof and calculates the confidence.

### Five questions, one verdict

| Question | What it asks | Weight |
| --- | --- | --- |
| Data | Does it produce valuable private data: code, operations, medical, audio, finance or legal? | 30% |
| Rights | Does it own that data, or only host it for customers? | 25% |
| Scarcity | Is the data hard to get elsewhere? | 15% |
| Compliance | Can it realistically be de-identified and licensed? | 15% |
| Timing | Is there a reason to approach now, such as growth, layoffs or a shutdown? | 15% |

- PURSUE: verified evidence of valuable data, at least one verified fact showing a realistic way to license it, and nothing showing that customers own it all. A privacy policy that only describes how customer data is processed does not count.
- EXPLORE: verified evidence of valuable data, with rights or another important question still open.
- PASS: verified evidence that it has no useful data, or that it cannot license the data it holds.
- INSUFFICIENT EVIDENCE: no verified Data facts, or an evidence score below 35%.

The LLM chooses the verdict, and code blocks any verdict that breaks these conditions. Missing public information never leads to PASS. A job post or news story alone never counts as proof of rights.

The same judge call returns a separate second result: could the company’s software become a training environment (yes, maybe or no)? It cites its own facts and never changes the main verdict.

If public pages do not show who owns the data, the answer for Rights is “unknown”. It is never assumed.

### Signals

| Signal | How we get it | Priority |
| --- | --- | --- |
| Website and product pages | Playwright with Chromium, plus a screenshot | Must have |
| Privacy policy and terms | Playwright, following links on the site | Must have |
| Open jobs | Public Greenhouse, Lever and Ashby job feeds | Must have |
| News and distress | Google News RSS and Hacker News search | Must have |
| Public code | GitHub API, software companies only | If time allows |

The agent respects robots.txt and stops at logins and CAPTCHAs, recording “blocked” as the result.

### Judging steps

1. Clean. Hidden text and HTML comments are removed, because hidden instructions to AI models are often placed there.
2. Extract. One Gemini 3.5 Flash-Lite call covers all signals for a company. Each fact has a quote, a source link, the question it answers, a direction (for or against) and a strength. The prompt asks for facts against as well as for, so clear passes have evidence too.
3. Check quotes. Code compares each quote with the saved page after evening out quote marks, dashes and spaces. Near matches of 25 characters or more need a 92% score, with identical numbers and negative words such as “not”. Rights and Compliance quotes must match exactly after that clean-up, because one changed word can reverse a legal meaning. The page’s own wording is what gets saved.
4. Judge. Gemini 3.8 Flash sees only the verified facts, never the raw page. It weighs both sides and cites a fact ID for every claim.
5. Challenge. For PURSUE and EXPLORE only, gpt-oss-120b on Groq looks for claims that their quotes do not support. Those are removed, and the judge decides again once if any were.
6. Score. Code calculates the evidence score from the facts that survive.
7. Ask. The follow-up question targets the question with the biggest gap, weighted by importance.

### Confidence

The confidence in the Sheet is an evidence score: how well verified facts support the verdict. It is not a tested probability of being right, and the README says so. For each question, code adds up the evidence for (E⁺) and against (E⁻):

$$
c_q = \left(1 - e^{-(E^{+}_q + E^{-}_q)}\right) \cdot \frac{\left|E^{+}_q - E^{-}_q\right|}{E^{+}_q + E^{-}_q}
\qquad
C = \sum_q w_q \, c_q
$$

- Strength: a weak fact adds 0.5, a moderate one 1 and a strong one 2.
- Source: each strength is multiplied by a weight for that source and question, shown in the table below.
- Repeats: further facts from the same source count for half, then a quarter. Separate sources count in full, which rewards independent support.
- Age: Timing facts older than 12 months count for half.
- No evidence: the question scores 0, with no division by zero.
- PURSUE: a question whose evidence points against, or is evenly split, scores 0. Bad news can never raise the score.
- EXPLORE: the formula applies as written.
- PASS: the score is that of the stronger blocker, Data or Rights, at full weight. Only a question whose evidence points against can count.
- Threshold: the 35% cut-off is a starting point, to be checked against the labelled companies.

A source counts most on the question it can really answer. A job post can show what data a company works with, but it says little about who owns that data. These are starting weights:

| Source | Data | Rights | Scarcity | Compliance | Timing |
| --- | --- | --- | --- | --- | --- |
| Privacy policy and terms | 0.8 | 1.0 | 0.5 | 1.0 | 0.3 |
| Other company pages | 0.8 | 0.5 | 0.8 | 0.8 | 0.5 |
| Job feeds | 0.8 | 0.2 | 0.5 | 0.5 | 1.0 |
| News | 0.6 | 0.4 | 0.6 | 0.4 | 1.0 |

Example, with every fact in favour and nothing on Rights:

| Question | Evidence | Points |
| --- | --- | --- |
| Data | One strong and one moderate fact from the same product page | 25.9 |
| Scarcity | One moderate fact from a product page | 8.3 |
| Compliance | One moderate fact from the privacy policy | 9.5 |
| Timing | One weak, recent news fact | 5.9 |
| Rights | None | 0 |

The total is 50%, so the verdict is EXPLORE and the follow-up question is about Rights.

## How the system runs

One Docker image on Vercel does the work, and Neon Postgres remembers everything, so any request can stop and be picked up again.

1. A new row triggers Google Apps Script, which calls POST /api/sync. GitHub Actions makes the same call on a schedule, and the web page has a Run now button.
2. Sync gives each new row a permanent ID, finds its website and adds a job to Postgres. It then starts the worker itself, so a queued job never waits for the schedule.
3. POST /api/work takes one job, collects the signals in parallel, judges and saves the verdict.
4. The verdict is written to the Sheet by row ID. If Google is down, it stays marked “unsynced” and the next run retries it.
5. The dossier page shows each claim with its quote, link and screenshot.

### The Google Sheet

Reviewers fill in Company and, if they know it, Website. The agent fills in Status, Verdict, LH2 priority, Confidence, Why, Evidence, Follow-up question, Environment fit, Last checked, Dossier link and Row ID.

- Half-typed rows: with both cells filled, the trigger runs at once. With only a name, it waits 20 seconds first. Adding a website later puts the row back in the queue.
- Name only: the agent looks for the official website and checks that the page matches the name. If it is unsure, the row shows “NEEDS WEBSITE” instead of judging the wrong company.
- Hidden key: the Apps Script is a standalone project, not attached to the Sheet, so people who can edit the Sheet cannot open it. Its trigger token can only call sync, at most once every 10 seconds.
- Signed access: the same script is the only way our app reads or writes the Sheet. Every request carries a signature made with a shared secret and expires after 5 minutes, so knowing the script’s address is not enough. This replaces a Google service account, because Arjun chose not to use Google Cloud.
- Two syncs at once: a Postgres transaction lock lets one through, so a row never gets two IDs.
- Sorting during a run: just before writing, the agent finds the row by its ID, then reads it back to confirm.
- Edited results: Postgres holds the real verdict, and the next sync restores overwritten cells.

### Tools and why

| Part | Choice | Reason |
| --- | --- | --- |
| App | Python, FastAPI, Pydantic | One language; Pydantic rejects badly formed LLM answers |
| Browser | Playwright, Chromium | Reads pages that need JavaScript |
| Hosting | Vercel container runtime | Runs our Dockerfile with 2 GB on the free plan; it is in beta, so we test it first |
| Database and queue | Neon Postgres | Free, and SKIP LOCKED gives a safe queue without Redis |
| LLMs | Gemini, with Groq as challenger and backup | Two model families; one provider’s limit does not stop a run |
| Sheet access | Signed Apps Script web app | No Google Cloud account needed; it opens one Sheet only and refuses unsigned requests |
| Web page | Server-rendered HTML | Quick to build and hard to break |

### Database

| Table | Holds | Duplicate protection |
| --- | --- | --- |
| companies | Name, website, status | Unique website domain |
| sheet_rows | Row ID, company, sync state | Unique row ID, never the row number |
| jobs | Queue, attempts, lease expiry | One open job per company |
| signals | Page text, status, content hash, screenshot | Unique per company, type and run |
| facts | Quote, link, question, direction, strength | Linked to one signal |
| verdicts | Verdict, confidence, reasoning, models used | Versioned per run |
| runs | Trigger, counts, time taken | One row per run |

### When things fail

| Problem | What happens |
| --- | --- |
| Website is dead or blocks us | That signal is marked failed; the others continue |
| Judge model reaches its limit | Gemini 3.8 Flash, then gpt-oss-120b, then Flash-Lite; a limit error does not count as a failed attempt |
| Groq judges instead of Gemini | Flash-Lite becomes the challenger, so a model never checks itself |
| Every LLM is unavailable | Job waits for the next run with its signals saved |
| Run stops halfway | The lease expires and another run takes the job; three attempts at most |
| Evidence has not changed | Old verdict is kept and no LLM call is spent; the check uses cleaned page text, job titles and headlines, not raw HTML |
| Neon was asleep | The app tests each connection before using it and reconnects |
| No website given and none verified | Sheet shows “NEEDS WEBSITE” |
| Someone copies a row with its ID | The copy gets a new ID |

### Limits and safety

- Time: Vercel stops a free request after 300 seconds, so each request handles one company with a 240-second budget.
- CPU: the free plan includes 4 CPU hours a month. The browser skips video and fonts, and loads images only for one small JPEG screenshot. Each scheduled run stops at 8 companies. The daily limit is set after the hosting test measures CPU per company: at 40 CPU seconds each, 4 hours covers about 360 companies a month.
- Gemini: 3.8 Flash is reported at about 20 free requests a day; check AI Studio. Development uses Flash-Lite and tests use saved answers, which keeps 3.8 Flash for the labelled companies, the video and reviewers. The daily limit resets at 13:30 IST.
- Groq: 100 requests a day and 8,000 tokens a minute, so its evidence pack stays under 5,000 tokens.
- Private addresses: the app checks the real IP address behind every link and redirect, in the browser too, and refuses anything internal.
- Hostile pages: website text is treated as data, and the judge sees only verified facts.
- Keys: they live only in Vercel, GitHub and Apps Script settings.

### Asking for results

- GET /api/companies lists results and accepts filters, such as ?verdict=PURSUE&min_confidence=0.5&q=health.
- GET /api/companies/{id} returns the full verdict with its evidence.
- GET /api/runs shows each run, what started it and how it went.
- The web page offers the same filters.

## Build plan

Test the riskiest part tonight, have one real row working by lunch, and stop adding features at 17:00. Claude writes the code; Arjun creates accounts, adds keys, tests and records.

### Tonight, 29 December

- [ ] Create accounts: GitHub, Vercel, Neon, Google AI Studio and Groq
- [ ] Create a public GitHub repo and connect it to Vercel
- [ ] Create the Google Sheet and the Apps Script project, then publish the script as a web app
- [ ] Run the hosting test below
- [ ] Check the real Gemini limits in AI Studio
- [ ] Pick and label the 12 test companies

Hosting test: deploy a tiny container that proves four things.

1. Chromium opens a website and returns a screenshot; record the memory and CPU seconds used.
2. A request can run for two minutes.
3. The work continues after the caller disconnects.
4. The app starts from cold and reconnects to a sleeping Neon database; note how long it takes.

If 1 or 2 fails, move to Google Cloud Run with a card, or Render with a hosted browser without one. If only 3 fails, sync starts the GitHub workflow straight away, and that workflow keeps the connection open while the worker runs.

### 30 December

| Time | Build | Done when |
| --- | --- | --- |
| 08:00–09:30 | Database, queue, Sheet reading and writing | A new row gets an ID and a “Queued” status |
| 09:30–11:00 | Browser, privacy, jobs and news signals | One company has saved signals and a screenshot |
| 11:00–13:00 | Extract, check quotes, judge, score | Gate 1: one real row becomes a verdict on the live URL |
| 14:00–15:00 | Apps Script trigger, both GitHub workflows, Run_History | A row runs with nobody clicking |
| 15:00–16:00 | Challenger, backup model, retries, safety checks | A dead site does not affect its neighbours |
| 16:00–17:00 | Dossier page and Run now button | Gate 2: features stop here |
| 17:00–18:30 | Tests, then compare with the 12 labels | All pass checks are green |
| 18:30–19:30 | README and architecture picture | A stranger can follow the setup |
| 19:30–21:00 | Record the video | Under 5 minutes |
| 21:00–22:00 | Final check in a private window, then submit | Everything is sent |

### If time runs short

Cut in this order: GitHub code signal, break-it button, environment result, challenger. Never cut quote checking, retries, duplicate protection or the scheduled workflow, because the brief tests them directly.

### GitHub workflows

- ci.yml: on every push, runs the linter and tests and builds the Docker image.
- pipeline.yml: every 30 minutes, calls sync and then work until the queue is empty or 8 jobs are done. GitHub schedules can start late, so the Sheet trigger handles the fast path.

## Proof, video and submission

### Tests that matter

- [ ] A made-up quote is rejected, and so is a real quote with its number changed
- [ ] A real quote with curly quote marks or extra spaces is accepted
- [ ] Removing supporting evidence lowers the score
- [ ] Evidence against Rights never raises a PURSUE score and blocks PURSUE when it outweighs the evidence for
- [ ] A clear pass gets PASS, not INSUFFICIENT EVIDENCE
- [ ] A question with no evidence scores 0 without an error
- [ ] One failed signal still gives a valid verdict
- [ ] A Gemini limit error switches to Groq
- [ ] Two syncs at the same moment create no duplicates, and neither does sorting
- [ ] Internal addresses are refused, including through a redirect
- [ ] A page with instructions to the AI, hidden or visible, does not change the verdict

### Labelled companies

Arjun labels 12 companies by hand before seeing the agent’s answers: four likely suppliers, four borderline (one whose terms say customers own all the data) and four clear passes. A dead website is tested separately. The README reports how many match and explains the misses. Twelve is a sanity check, not proof of accuracy, and the README says so.

### Extra features

- Evidence receipts: click a claim to see its quote, link and screenshot.
- What would change my mind: the missing facts that could flip the verdict.
- Break-it button: simulates a dead site or an API limit on a demo company, so reviewers can watch it recover.

### Video, about 4 minutes

| Time | Show |
| --- | --- |
| 0:00–0:30 | Who you are, and why fit means “should LH2 approach them for data?” |
| 0:30–1:45 | Add a company to the Sheet and watch it run live |
| 1:45–2:30 | Open the dossier: a claim, its quote, the confidence and the follow-up question |
| 2:30–3:10 | Add a dead site and show that the run survives |
| 3:10–3:40 | Show the scheduled GitHub run and Run_History |
| 3:40–4:15 | Two choices you would defend, and what you would change next |

### Before submitting

- [ ] App link opens in a private window
- [ ] Sheet link gives edit access to anyone with it
- [ ] Repo is public and contains no keys, including in old commits
- [ ] README covers setup, architecture, fit, tool choices, limits and next steps
- [ ] Video link plays without signing in
- [ ] HR has confirmed where to send the submission

## What to change next

With more time: label hundreds of companies to tune the confidence score, move to a paid model limit, and let LH2’s team correct verdicts so the agent learns what they accept.

## What changed while building, and why

The plan above is the design from before the first line of code. These parts turned out differently.

| Plan | Built | Why |
| --- | --- | --- |
| Follow links to privacy and terms by their names | An AI reads the site and plans which pages can answer the five questions, in two rounds | Keywords missed the contracts that mattered. If no AI is available the job waits, because a keyword fallback reported "no news" wrongly |
| One extraction call | Contracts are read first in their own call | A decisive sentence in a long contract was lost between product pages |
| Google News RSS | Hacker News and GDELT, plus annual reports from the SEC | Their terms allow automated use, and an annual report is strong evidence |
| Rights weighed for the whole company | Rights, Data and Scarcity weighed per kind of data | A company can own its lab data and only store its customers' files |
| All rights facts count alike | A strong contract about specific data beats a general statement | "We license data" in an annual report does not undo a customer contract |
| PASS from Data or Rights | Also from Scarcity | Data that anyone can download is not worth a licence |
| The 35% check uses all questions | It leaves out Timing | Timing says when to call, not what we know |
| The challenger checks PURSUE and EXPLORE | It checks PASS too, and the sentences of the answer | A wrong PASS hides a good company |
| Nothing checked the final text | Code compares every amount in it with the quotes | The last draft was seen by nobody |
| A secret token for the schedule | GitHub's own signed identity (OIDC) | There is no password to steal |
| Arjun labels 12 companies by hand | Two other AI models chose difficult companies and their verdicts, saved in git before the first run | Harder than companies we would have picked ourselves. They still need a human check |
| The AI rates how strong a contract sentence is | The AI names the kind of rule, code sets its worth | The same sentence got a different strength in every run |
| Read the pages the site links to | The AI may also name likely addresses that are not linked | A page about a data business is often missing from the menu |
| A source that fails is shown in the dossier | A PASS also warns in the Sheet when the news or a company filing could not be checked | "No news" and "nobody could look" are different things |
| Only the annual report | Also the event reports (8-K) of the last year | A report from February missed a data deal of October that names the price per record |
| Blog feeds of every company | Only a feed that the home page announces | In a test, 4 of 20 companies announced one. It costs about a second, and small data companies use it for their deals |
| GitHub is the only clock | A timer in the Sheet's script is a second clock | GitHub did not start the schedule in the first hours |
| One verdict for each company | Also an LH2 priority: HIGH, MEDIUM, LOW or UNKNOWN | It says who to contact first among PURSUE and EXPLORE. Five criteria from LH2's own pages, answered with checked facts, and code sets the result. It never changes the verdict. LH2 names no partner in public, so the examples are datasets from its catalog |
| Break-it button | Left out | The dead website in the live Sheet shows the same thing |
