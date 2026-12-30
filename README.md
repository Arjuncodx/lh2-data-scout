# LH2 Data Scout

**Type a company into a Google Sheet. The agent researches it and writes back a first call: should LH2 approach this company to license its data? Every piece of evidence links to an exact quote on a public page.**

It usually takes a few minutes. When the free AI limits are used up, the row says so and is finished on a later run.

[Live app](https://lh2-data-scout.vercel.app) · [Chat](https://lh2-data-scout.vercel.app/ask) · [Scorecard](https://lh2-data-scout.vercel.app/scores) · [Find companies](https://lh2-data-scout.vercel.app/find) · [All results as data](https://lh2-data-scout.vercel.app/api/companies) · [Runs](https://github.com/Arjuncodx/lh2-data-scout/actions/workflows/pipeline.yml)

![The dossier of one company: verdict, three sentences, a question to send, and the proof for five questions](docs/dossier.png)

## What "fit" means here

The brief left "fit" open. I read LH2's site and chose this: LH2 needs companies that hold valuable private data and are able to license it for AI training. So the agent does not score sales leads. It asks whether a company is **worth a first conversation about its data**.

| Verdict | Meaning |
| --- | --- |
| PURSUE | Valuable private data, and public evidence of a route to license it |
| EXPLORE | Valuable data, but the rights or another important question is open |
| PASS | Evidence of a blocker, for example a contract that says the customers own the data in question |
| INSUFFICIENT EVIDENCE | Public pages do not show enough. The agent says so and does not guess |

The hard question is not who *has* valuable data. It is who may *license* it. Stripe handles a huge number of payments, which looks like a perfect supplier. Its contracts keep that data for the merchants, so the agent answers PASS.

| Question | Weight |
| --- | --- |
| Is there valuable private data? | 30 |
| May the company license it to others? | 25 |
| Is it hard to get elsewhere? | 15 |
| Is there a lawful way to share it? | 15 |
| Is there a reason to call now? | 15 |

This is a tool for choosing whom to talk to. It is not legal advice: before LH2 uses any data, the rights must be confirmed with the company itself.

## Does it judge well?

Easy companies prove little, so I asked two other AI models for companies that could break this system, each with an expected verdict. Those answers were [saved in this repository](evaluation/expected.csv) **before** the agent saw any of the companies, together with the doubts about them. `python evaluation/compare.py https://lh2-data-scout.vercel.app` compares them with the live results.

<!-- RESULTS -->
**Result on 30 December 2026: 7 of the 12 companies have the expected verdict.**

| Company | Expected | Agent | |
| --- | --- | --- | --- |
| Komodo Health | PURSUE | PURSUE | same |
| Spire Global | PURSUE | PURSUE | same |
| Shutterstock | PURSUE | EXPLORE | different |
| Similarweb | PURSUE | PURSUE | same |
| SimonMed Imaging | EXPLORE | PASS | different |
| Motive | EXPLORE | PURSUE | different |
| Figma | PASS | PASS | same |
| Benchling | PASS | EXPLORE | different |
| Proton | PASS | EXPLORE | different |
| Mozilla Common Voice | PASS | PASS | same |
| Snowflake | PASS | PASS | same |
| Baker McKenzie | INSUFFICIENT EVIDENCE | INSUFFICIENT EVIDENCE | same |

**The five differences:**

- **Proton: the agent is wrong.** It found the blocker, encryption that keeps Proton itself out of its customers' data. Then it built a weak case on Proton's own spam filters and its open source code, and only 33% of the questions are answered. The rule against a PASS was too careful here.
- **SimonMed Imaging: the agent is too strict.** Its proof says that SimonMed does not sell data that identifies a person. That does not close the door for anonymous images, so EXPLORE is the better answer.
- **Motive: too early for PURSUE.** The contract lets Motive distribute its own data "for any other lawful purpose", but it also promises not to sell customer data. Which of the two covers the driving data is the question to ask first.
- **Shutterstock: too careful, for lack of pages.** Its website refuses bots, so the agent read only the annual report. The report shows data deals, but not who owns the pictures.
- **Benchling: here I believe the agent.** Its terms allow it to license datasets that users made public, also for AI training, and it is hiring a lead for data partnerships. All other records belong to the customers. The doubt was already in the file before the run.

**Baker McKenzie is a weak match.** Its website refused the agent, so the agent saw nothing at all.

**The first run was worse.** A fault in the reader saved the home page alone when the free AI was busy, and seven companies were judged from that one page. At that time 4 of 10 finished companies had the expected verdict. I repaired the fault and read all seven again, also the two that already had the expected verdict. One of those two, Proton, became wrong. No prompt, weight, rule or expected verdict was changed. [The first results are saved here](evaluation/first_run.md).

This is agreement with a small set of difficult companies. It is not an accuracy, and the expected verdicts come from AI models, not from LH2.

## How it works

```mermaid
flowchart TB
    Person([A person edits a row]) --> Sheet[(Google Sheet)]
    Clock([GitHub Actions and a timer in the Sheet's script]) --> Queue
    Sheet -- signed call --> Queue[Queue in Postgres]
    Queue --> Collect[1. Collect: an AI plans what to read]
    Collect --> Extract[2. Extract: facts with quotes]
    Extract --> Check{{3. Code: is the quote on the page?}}
    Check --> Judge[4. Judge: a verdict from checked facts only]
    Judge <--> Challenge[5. A second AI attacks it]
    Judge --> Rules{{6. Code: do the facts allow this verdict?}}
    Rules --> Page[Dossier page and API]
    Rules -- written by row ID --> Sheet
```

1. **Collect.** An AI reads the home page and chooses which pages can answer the five questions, in two rounds. It reads contracts, privacy policies, product pages, job boards, news, and the company's own news feed if it announces one. For listed US companies it also reads the annual report and the event reports (8-K) of the last year, which often name the data, the price and the limits of a deal. Other listed companies, for example in India, must publish their annual report on their own website, so the agent looks for it there. It does not collect from the NSE or BSE websites, because the NSE forbids that and the BSE refuses bots.
2. **Extract.** Contracts are read first, in their own step, so that long product pages do not push them aside. Every fact needs a word-for-word quote. For a contract sentence, the AI only names the kind of rule, for example "only for its own service". Code decides what each kind is worth, so the same rule always counts the same.
3. **Check.** Code looks for each quote on the saved page. If a number or a "not" is different, the fact is refused.
4. **Judge.** The judge sees the checked facts, not the web pages. This lowers the risk that a page gives it orders.
5. **Challenge.** A different model looks for quotes that do not support their claim, and for sentences in the answer that no fact supports.
6. **Rules.** Code blocks a verdict that the facts do not allow, and compares every amount in the final text with the quotes. The AI has the opinion, code has the veto.

### LH2 match: who to contact first

A verdict says whether a company is worth a conversation. The LH2 match says which of those companies to contact **first**. It never changes a verdict or a score: a company that looks like a perfect LH2 supplier but may not license its data is still PASS.

- **Where the criteria come from.** I read LH2's own pages and job posts. [app/lh2.py](app/lh2.py) holds five criteria, each with a quote and a link: a field that LH2 covers, data from real daily work, a kind of company that LH2 looks for, data that was not sold before, and a large amount of data. The last one is my assumption, because LH2 names no minimum.
- **How it works.** The judge answers yes, no or unknown for each one in the same answer as the verdict, so it costs no extra AI call. An answer without a checked quote becomes unknown.
- **The priority is set by code.** A no to one of the first two criteria means LOW. If one of them is unknown, the priority is UNKNOWN. Otherwise a yes adds one point, a no takes one away, and three points mean HIGH, fewer MEDIUM.
- **The similar LH2 example.** The AI can only pick a number from a fixed list of nine datasets in LH2's public catalog. LH2 names no partner, client or deal in public, so the agent does not name one either.

### Proof that a company shared data before

The agent also looks for public traces of an earlier data deal. They cost no extra AI answer, because they are read together with the other pages.

- **The company's own pages.** Code opens its data processing agreement, its page about data licensing and its prices, even if the AI passes over them. A paid API counts only if a quote says that customers get the data. A company that resells data of others proves no right of its own.
- **Research papers**, through the free interface of Europe PMC. A paper that used "data from" the company is a weak hint and no licence. The paper must name exactly this company: "Proton data" is physics.
- **Open datasets**, through the free interface of Hugging Face, and only from an account that the company's own website links to. Data that everybody can download counts against Scarcity.
- **Two badges, set by code.** "Already licenses data" needs a checked quote from a contract, a filing or the company's website, about the same data as the verdict. "Shared data before" means research or partners. A click shows the quote. A badge never changes a verdict, and there is none for "found nothing".
- **The other side of a badge.** LH2 looks for data that was never sold before. A company that already licenses its data fails that criterion, and the page says so.

| Left out | Why |
| --- | --- |
| Datarade | It refuses bots, also for its `robots.txt` |
| AWS Data Exchange | The site terms of AWS forbid robots and data mining, and `robots.txt` closes the search |
| Snowflake Marketplace | `robots.txt` allows it, but the site terms forbid robots and scrapers |
| Kaggle | Its terms forbid automated reading |
| OpenAlex | Allowed, but without a key it gives only a small daily budget that is shared by address |

### Four decisions I would defend

- **Rights are weighed per kind of data.** A company can own its lab data and only store its customers' files. Owning the first says nothing about the second. A contract about specific data also beats a general statement such as "we license data".
- **PURSUE needs more than permission.** Privacy policies often say "we may use de-identified data for any purpose". That alone does not show that anybody else can get the data, so the answer stays EXPLORE.
- **The number measures evidence, not probability.** For PURSUE and EXPLORE it says how much of the five questions public pages answer. For PASS it says how strong the blocker is. The two cannot be compared, so the Sheet writes which one it is.
- **Waiting is better than guessing.** If every AI model is at its limit, the company waits for a later run. If a source did not answer, the dossier says so, because "no news" and "nobody could look" are different things.

## The website

- **Companies.** One page per company, with the verdict, what to ask first, the data laws and every quote, marked on the saved page.
- **Chat.** Type a company name to see what was found, then ask on. It uses the same guard as the research: one AI writes, code looks for each quote on the saved pages, and a second AI removes sentences that say more than their quote. If the pages do not answer, the chat says so. A name alone costs no AI call.
- **Data laws.** The rules depend on where the company is, where the people in its data live, and where the data goes. An AI only finds those places and the kinds of data, each with a quote. [Code](app/rules.py) then picks from a list of laws written by hand from the official texts: the American rule on bulk sensitive data, HIPAA, California's rule on de-identified patient data, COPPA, the GDPR of the EU and of the UK, and India's DPDP Act. Each one says what to put in the contract. This list is for a lawyer, it is not legal advice, and it never changes a verdict.
- **Scorecard.** One row per company, with five scores out of 10: Data, Rights, Scarcity, Compliance and Timing. Companies stand in groups by verdict. Pass comes last and apart, because its percentage says how sure the blocker is. A click opens each score with its reason, the exact quote and the link, and you can compare up to three companies. The abstract pictures on this page were made with Gemini. You can add a metric of your own, such as "data partnership available". The AI finds proof and code gives the points: direct proof 10, supporting proof 6, a hint 3, proof against it 0. No proof gives no number, which is not the same as 0, and neither do pages that disagree. Your metrics stay in your browser.
- **Find companies.** Describe the data you need, for example "radiology scans with reports, from clinics in India". An AI suggests companies, code opens each website and drops those that do not open or do not name the company, and a second AI must find a sentence on the page that shows the right kind of work. You pick some and paste them into the Sheet, and the agent researches them.

The pages are React components in TypeScript (folder `web`). Python only hands them the data. A marked sentence was found, word for word, on a saved page: amber speaks for a deal, rose against it.

## When things go wrong

| Problem | What happens |
| --- | --- |
| The website is dead or refuses bots | The row says so, other sources are still used, and the queue goes on with the next company |
| A news search or the SEC does not answer | The dossier lists who did not answer. If the news or a company filing could not be checked, a PASS carries a warning, because a data deal could have been missed |
| An AI model is at its limit or down | The next model in the list takes over. The challenger is never the model that judged. If all are at the limit, the job waits |
| A request stops halfway | Its claim on the job ends and a later run takes over, three attempts in total |
| The same company twice, a sorted or copied row | One company, one job. Rows are found by a permanent ID, not by position |
| Somebody types over a result | The database holds the real one and the next run restores it |
| Google Sheets does not answer | The verdict is already in the database and is written later |
| A link leads to an internal address | The app checks the real IP address of every connection, also inside the browser, and refuses private ones |
| A page tells the AI what to answer | Hidden text is removed, and only checked quotes reach the judge. This lowers the risk but cannot remove it |

## Honest limits

- It reads public pages. A private contract can say the opposite, which is why each verdict ends with a question to ask.
- It favours companies that publish a lot. A regional laboratory or a call center can be a better supplier, but with a tiny website it often ends as INSUFFICIENT EVIDENCE. For such companies a call is better than a crawler.
- The weights, and the rule that a verdict needs at least 35% evidence, are my starting values. Timing is left out for the 35%, so a quiet company with good data can show a slightly lower number. They are not learned from real LH2 decisions.
- The LH2 match knows only what LH2 shows in public. The rule for the priority is my own, and was not tested against companies that LH2 really signed.
- Several rules came from mistakes I saw on Stripe, Linear, Tempus and Duolingo, so those four look better than an unknown company would.
- The preferred judge allows about 20 answers a day for free. After that another model judges, and the dossier names it.
- It does not read scanned PDFs, frames or document viewers. A contract that exists only there is missed.
- Some sites refuse bots. The agent respects that and `robots.txt`, and says so. Three well-known Indian companies in the Sheet show what that costs, and they are not part of the test: Tata Consultancy Services refused every visit, so there is no verdict. Infosys refused too, so its PASS rests on the annual report at the SEC.
- It can be too strict with health companies. SimonMed and Apollo Hospitals are both PASS because of sentences that protect patients. Such sentences often say nothing about anonymous data, so a person should read these two before crossing them off.
- The list of laws covers the United States, the EU, the United Kingdom and India. For any other country it says that it does not know.
- The chat and the scorecard use the free AI limits too, so they allow 20 questions a minute and 400 a day for all visitors together.
- The dossiers and the API are public, because this is a demo. A real list of prospects would need a login.

**What if somebody adds 500 companies tomorrow?** The queue takes them, and the AI limits break first. One company needs about 5 to 9 AI answers, so the free plan finishes a few dozen companies a day. With a paid key, the next limit is Vercel's free computing time of 4 hours a month, because each company opens a real browser. The queue already allows several workers at once.

## Tools, and why

| Part | Choice | Reason |
| --- | --- | --- |
| App | Python, FastAPI, Pydantic | Pydantic refuses AI answers in the wrong form |
| Website | React, TypeScript, Vite | The chat and the scorecard change without a new page. The finished files are served by the same app, so there is one address and one deployment |
| Browser | Playwright with Chromium | Some contracts only appear when scripts run |
| Queue and results | Neon Postgres | `SKIP LOCKED` lets workers take different jobs, so no Redis is needed |
| Hosting | Vercel, one Docker image | Runs the app and a real browser on the free plan |
| AI | Gemini reads and judges, Groq challenges | One provider's limit does not stop everything, and a model does not check its own work |
| Sheet access | Signed Apps Script | It can open this one Sheet only. The key is not in the Sheet or its script |
| Schedule | GitHub Actions with OIDC, and a timer in the Apps Script | GitHub gives a short-lived identity, so no password is stored there. Its schedule can be late or skip a run, so a second clock asks every 30 minutes too. `Run_History` names which one started a run |

## What I would build next

1. Let LH2's team mark verdicts as right or wrong in the Sheet, and test every change of the rules on companies that were not used to make them.
2. The size and owner of a company, because a licence that matters to a firm of 40 people means nothing to a giant.
3. Paid AI limits, so that the best judge handles every company.
4. A weekly message with only the companies whose verdict changed, and why.

## Run it yourself

You need Docker, a Neon database, a Gemini key, a Groq key and a Google Sheet.

```bash
cp .env.example .env              # fill in the values
docker build -t data-scout .
docker run --rm --env-file .env -p 8000:80 data-scout
```

Then open http://localhost:8000.

For the Sheet, create a standalone project on [script.google.com](https://script.google.com), paste [Code.gs](apps_script/Code.gs) and [appsscript.json](apps_script/appsscript.json), set the script properties `SPREADSHEET_ID` and `SHEET_SCRIPT_SECRET`, deploy it as a web app, and run `setup` once.

To change the website, run `npm install` and `npm run build` in `web`.

The tests use saved AI answers and make no live AI calls. They need Python 3.12 and Node:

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

[PLAN.md](PLAN.md) is the design from before the first line of code, with a list of what changed and why. I built this with Claude Code, and used ChatGPT and Gemini to review the design and the code.
