import { type CSSProperties, type FormEvent, useEffect, useMemo, useState } from 'react';
import { Footer, Header, ORDER, VERDICTS, lookOf } from './shared';
import photo from './table.jpg';
import type { Company, HomeData } from './types';

const isWorking = (company: Company) => ['Queued', 'Researching'].includes(company.status);

export function Home({ data }: { data: HomeData }) {
  const companies = useFreshList(data.companies);
  const [verdict, setVerdict] = useState('');
  const [search, setSearch] = useState('');
  const [question, setQuestion] = useState('');

  const finished = useMemo(
    () =>
      companies
        .filter((company) => company.verdict)
        .sort(
          (a, b) =>
            ORDER.indexOf(a.verdict!) - ORDER.indexOf(b.verdict!) ||
            (b.evidence_score ?? 0) - (a.evidence_score ?? 0),
        ),
    [companies],
  );
  const waiting = companies.filter((company) => !company.verdict);
  const words = search.trim().toLowerCase();
  const shown = finished.filter(
    (company) =>
      (!verdict || company.verdict === verdict) &&
      `${company.name} ${company.domain} ${company.what_they_have}`.toLowerCase().includes(words),
  );

  function ask(event: FormEvent) {
    event.preventDefault();
    sessionStorage.setItem('question', question);
    location.href = '/ask';
  }

  return (
    <>
      <Header current="/" />
      <main id="main">
        <section className="hero">
          <div>
            <h1>Whose data can you license?</h1>
            <p>
              The agent reads a company’s contracts, privacy notices, filings and news. Then it says pursue, explore
              or pass, and shows the sentence that proves it.
            </p>
            <form className="field" onSubmit={ask}>
              <label className="hidden" htmlFor="question">
                Ask about a company
              </label>
              <input
                id="question"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="Ask about a company"
                maxLength={300}
                autoComplete="off"
                required
              />
              <button>Ask</button>
            </form>
          </div>
          <img src={photo} alt="Coloured folders beside a contract page with one sentence highlighted" />
        </section>

        {data.message && (
          <p className="notice" role="status">
            {data.message}
          </p>
        )}

        <section className="cabinet" aria-labelledby="files">
          <div className="cabinet-top">
            <h2 id="files">{finished.length} companies on file</h2>
            <div className="filters" role="group" aria-label="Show only one verdict">
              <button type="button" aria-pressed={!verdict} onClick={() => setVerdict('')}>
                All
              </button>
              {ORDER.map((key) => (
                <button
                  type="button"
                  key={key}
                  className={VERDICTS[key].look}
                  aria-pressed={verdict === key}
                  onClick={() => setVerdict(verdict === key ? '' : key)}
                >
                  {VERDICTS[key].word} {finished.filter((company) => company.verdict === key).length}
                </button>
              ))}
            </div>
            <label className="search">
              Search
              <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
            </label>
          </div>
          <ul className="drawer">
            {shown.map((company) => (
              <Folder key={company.id} company={company} />
            ))}
          </ul>
          {!shown.length && <p className="empty">No finished company matches. Clear the search or pick another verdict.</p>}
          {waiting.length > 0 && (
            <div className="waiting">
              <h3>
                {waiting.length} {waiting.length === 1 ? 'company waits' : 'companies wait'} for their verdict
              </h3>
              <p>
                {waiting.map((company, number) => (
                  <span key={company.id}>
                    {number > 0 && ', '}
                    <a href={`/company/${company.id}`}>{company.name}</a>
                  </span>
                ))}
                . The free AI limits decide how fast this goes.
              </p>
            </div>
          )}
          <form method="post" action="/run" className="run">
            <button>Check the Google Sheet now</button>
            <p>
              Type a company name in the Sheet and it appears here by itself.
              {data.last_run && ` Last run: ${data.last_run}.`}
            </p>
          </form>
        </section>

        <section className="how">
          <h2>How it decides</h2>
          <ol>
            <li>
              <strong>Read.</strong> An AI picks the pages worth reading: contracts, privacy notices, SEC filings, annual
              reports, jobs and news.
            </li>
            <li>
              <strong>Quote.</strong> It copies exact sentences. Code searches the saved page for each one and throws away
              what is not there.
            </li>
            <li>
              <strong>Argue.</strong> One model judges. A second model from another company attacks the answer.
            </li>
            <li>
              <strong>Rule.</strong> Fixed rules have the last word: no Pursue without a proven route to a licence, and no
              Pass only because something is missing.
            </li>
          </ol>
        </section>
      </main>
      <Footer />
    </>
  );
}

function Folder({ company }: { company: Company }) {
  const verdict = VERDICTS[company.verdict!];
  const place = { '--at': ORDER.indexOf(company.verdict!) } as CSSProperties;
  return (
    <li>
      <a
        className={`folder ${verdict.look}`}
        style={place}
        href={`/company/${company.id}`}
        // The browser lets this folder grow into the header of the next page.
        onClick={(event) => event.currentTarget.style.setProperty('view-transition-name', 'opened')}
      >
        <span className="tab">{company.name}</span>
        <span className="body">
          <span className="word">{verdict.word}</span>
          <span className="what">
            {company.what_they_have || 'No sentence on a public page could be verified.'}
            {isWorking(company) && ' It is being checked again now.'}
          </span>
          <span className="number">
            <strong>{Math.round((company.evidence_score ?? 0) * 100)}</strong>
            {lookOf(company.verdict) === 'pass' ? 'blocker proof' : 'public proof'}
          </span>
        </span>
      </a>
    </li>
  );
}

/** Asks for the list again while the agent works, so nobody has to reload the page. */
function useFreshList(start: Company[]) {
  const [companies, setCompanies] = useState(start);
  const working = companies.some(isWorking);
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const response = await fetch('/api/companies');
        if (response.ok) setCompanies(await response.json());
      } catch {
        // No connection at the moment. The next round tries again.
      }
    }, 25_000);
    return () => clearInterval(timer);
  }, [working]);
  return companies;
}
