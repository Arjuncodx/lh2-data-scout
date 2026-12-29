# LH2 Data Scout

**Type a company into a Google Sheet. The agent researches it and writes back a first call: should LH2 approach this company to license its data? Every claim links to an exact quote on a public page.**

It usually takes a few minutes. When the free AI limits are used up, the row says so and is finished on a later run. It does not replace a lawyer or a conversation. It tells a founder who is worth an email, whose own contracts already say no, and which one question to ask next.

[Live app](https://lh2-data-scout.vercel.app) · [All results as data](https://lh2-data-scout.vercel.app/api/companies) · [Runs](https://github.com/Arjuncodx/lh2-data-scout/actions/workflows/pipeline.yml)

![The dossier of one company: verdict, three sentences, a question to send, and the proof for five questions](docs/dossier.png)

## What "fit" means here

LH2 licenses private, institutional data from companies to train AI models. So this agent does not score sales leads. It answers one question a founder has every morning: **is this company worth a first conversation about its data?** That is my reading of LH2's business, and everything below follows from it.

| Verdict | Meaning |
| --- | --- |
| PURSUE | Valuable private data, and a verified route to license it. Worth a conversation now, not legally cleared |
| EXPLORE | Valuable data, but the rights or another important question is open |
| PASS | A verified blocker, for example a contract that says the customers own everything |
| INSUFFICIENT EVIDENCE | Public pages do not show enough. The agent says so and does not guess |

The hard part is the second question of the five below. Stripe holds amazing data, and a simple chatbot says "pursue". Its contract says the merchants own that data, so the right answer is PASS.

| Question | Weight |
| --- | --- |
| Is there valuable private data? | 30 |
| May the company license it to others? | 25 |
| Is it hard to get elsewhere? | 15 |
| Can it be shared safely and lawfully? | 15 |
| Is there a reason to call now? | 15 |

## How it works

```mermaid
flowchart LR
    Sheet[(Google Sheet)] -- "a person edits a row" --> Script[Apps Script]
    Script -- signed call --> Sync
    Cron[GitHub Actions, every 30 min] -- short-lived token --> Sync
    subgraph App [One container on Vercel]
        Sync[Sync: IDs, queue] --> Worker
        Worker[Worker: one company at a time] --> Collect
        Collect[Collect: an AI plans what to read] --> Extract
        Extract[Extract: facts with quotes] --> Check
        Check{{Code: is the quote on the page?}} --> Judge
        Judge[Judge: verdict from facts only] --> Challenge
        Challenge[Second AI attacks it] --> Rules
        Rules{{Code: do the facts allow this verdict?}}
    end
    Sync <--> DB[(Neon Postgres: queue, pages, facts, verdicts)]
    Rules --> DB
    DB --> Pages[Dossier pages and API]
    DB -- signed write by row ID --> Sheet
```

1. **Collect.** An AI reads the home page and chooses which pages can answer the five questions, in two rounds. It reads contracts, privacy policies, product pages, job boards, news, and for listed US companies the annual report. There is no list of keywords that decides.
2. **Extract.** Contracts are read first and alone, so a decisive sentence is not lost. Every fact needs a word-for-word quote.
3. **Check.** Code looks for each quote on the saved page. A changed number or a missing "not" is refused.
4. **Judge.** A stronger model sees only checked facts, never the web page, so a page has very little room to give it orders.
5. **Challenge.** A model from another company looks for quotes that do not prove their claim, and for sentences in the answer that no fact proves.
6. **Rules.** Code blocks any verdict that the facts do not allow, and compares every amount in the final text with the quotes. The AI has the opinion, code has the veto.

### Four decisions I would defend

- **Rights are weighed per kind of data.** A company can own its lab data and only store its customers' files. One must never unlock the other. A specific contract also beats a general statement such as "we license data".
- **PURSUE needs more than permission.** Many privacy policies say "we may use de-identified data for any purpose". That is common legal text and not a sign that the company would sell. PURSUE needs a sign that others can really get the data; without one the answer is EXPLORE.
- **The number is proof, not probability.** For PURSUE and EXPLORE it says how much of the five questions public pages answer. For PASS it says how strong the blocker is. The Sheet writes which one it is.
- **Waiting is better than guessing.** If every free AI model is at its limit, the company waits and loses no attempt. An early version fell back to keywords, and reported "no news" about a company that had plenty.

## When things go wrong

| Problem | What happens |
| --- | --- |
| The website is dead or refuses bots | An honest status, other sources are still used, the next company is not affected |
| An AI model is at its limit or down | The next model takes over; the judge never challenges itself; if all are at the limit, the job waits |
| A request stops halfway | The job's lease ends and another run takes it, at most three times |
| The same company twice, a sorted or copied row | One company, one job. Rows are found by a permanent ID, never by position |
| Somebody types over a result | The database holds the real one and the next run restores it |
| Google Sheets does not answer | The verdict is safe in the database and is written later |
| A link leads to an internal address | One gate checks the real IP address of every connection, also inside the browser |
| A page tells the AI what to answer | Hidden text is removed, pages are data, and only checked quotes reach the judge |

## Does it judge well?

I did not want to choose easy companies, so I asked two other AI models for companies that would break this system, with the verdict an expert would give. Their answers were [saved in this repository](evaluation/expected.csv) **before** the first run. `python evaluation/compare.py https://lh2-data-scout.vercel.app` compares them with the live results.

<!-- RESULTS -->

Twelve companies are a sanity check, not a measurement of accuracy. The labels come from AI models and were not made by LH2.

## Tools, and why

| Part | Choice | Reason |
| --- | --- | --- |
| App | Python, FastAPI, Pydantic | One language, and badly formed AI answers are refused |
| Browser | Playwright with Chromium | Many contracts only appear when scripts run |
| Queue and memory | Neon Postgres | `SKIP LOCKED` is a safe queue, so no Redis is needed |
| Hosting | Vercel, one Docker image | Runs a real browser on the free plan |
| AI | Gemini reads and judges, Groq challenges | Two families make different mistakes, and one limit does not stop everything |
| Sheet access | Signed Apps Script | Opens one Sheet only. Nobody who edits the Sheet can see the key |
| Schedule | GitHub Actions with OIDC | GitHub proves who it is, so there is no password to steal |

## Honest limits

- It reads public pages. A private contract can say the opposite, which is why each verdict ends with a question to ask.
- Everything runs on free plans. The best judge allows about 20 answers a day; after that, weaker models judge, and the dossier names the model that did.
- The weights and the 35% threshold are my starting values. They are not learned from real LH2 decisions.
- Some sites refuse bots. The agent respects that and `robots.txt`, and says so.
- The dossiers and the API are public, because this is a demo. A real list of prospects would need a login.

## What if somebody adds 500 companies tomorrow?

The queue takes them, and no result is lost. The AI limits break first: one company needs about 5 to 9 AI answers, so the free plan finishes a few dozen companies a day. A paid key removes that limit. Next is Vercel's free computing time of 4 hours a month, because each company opens a real browser. The same Docker image can run on more machines at once without a code change, because each worker takes its own job from Postgres.

## What I would build next

1. Let LH2's team mark a verdict as right or wrong in the Sheet, and tune the weights on those answers.
2. A paid model limit, so that the best judge handles every company.
3. A weekly message with only the companies whose verdict changed, and why.

## Run it yourself

You need Docker, a Neon database, a Gemini key, a Groq key and a Google Sheet.

```bash
cp .env.example .env              # fill in the values
docker build -t data-scout .
docker run --rm --env-file .env -p 8000:80 data-scout
```

Then open http://localhost:8000.

For the Sheet, create a standalone project on [script.google.com](https://script.google.com), paste [Code.gs](apps_script/Code.gs) and [appsscript.json](apps_script/appsscript.json), set the script properties `SPREADSHEET_ID` and `SHEET_SCRIPT_SECRET`, deploy it as a web app, and run `setup` once.

Tests use saved AI answers, so they cost nothing. They need Python 3.12 and Node:

```bash
pip install -r requirements-dev.txt
playwright install chromium
docker run -d --name test-pg -e POSTGRES_HOST_AUTH_METHOD=trust -p 55432:5432 postgres:17
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55432/postgres pytest
node --test tests/apps_script.test.js
```

| Address | What it gives |
| --- | --- |
| `GET /api/companies?verdict=PURSUE&min_confidence=0.5&q=health` | Filtered results |
| `GET /api/companies/{id}` | One verdict with all facts, quotes and sources |
| `GET /api/runs` | Every run, what started it and how it went |

[PLAN.md](PLAN.md) is the design from before the first line of code, with a list of what changed and why. I built this with Claude Code, and used ChatGPT and Gemini as critical reviewers of the code.
