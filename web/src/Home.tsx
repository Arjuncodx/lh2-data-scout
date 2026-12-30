import { type CSSProperties, type FormEvent, type ReactNode, useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import photo from './paper.jpg';
import { Footer, Header, Meter, ORDER, Outside, Tag, VERDICTS } from './shared';
import type { Company, Example, HomeData } from './types';

const isWorking = (company: Company) => ['Queued', 'Researching'].includes(company.status);

export function Home({ data }: { data: HomeData }) {
  const companies = useFreshList(data.companies);
  return (
    <>
      <Header current="/" over />
      <main id="main">
        <section className="hero">
          <img src={photo} alt="" />
          <h1>Whose data can you license?</h1>
          <div className="hero-row">
            <div>
              <p className="lead">
                The agent reads a company’s contracts, privacy notices, filings and news. Then it says pursue, explore or
                pass, and shows the sentence that proves it.
              </p>
              <Question label="Ask about a company" hint="Ask about a company" keep="question" next="/ask">
                Ask
              </Question>
            </div>
            {data.example && (
              <a className="lit" href={`/company/${data.example.company.id}`}>
                <q>{data.example.fact.quote}</q>
                <span>The sentence behind {data.example.company.name}</span>
              </a>
            )}
          </div>
        </section>

        {data.message && (
          <p className="notice" role="status">
            {data.message}
          </p>
        )}
        <List companies={companies} lastRun={data.last_run} />
        <How example={data.example} />
        <section className="invite">
          <div>
            <h2 className="title">Know the data, but not the company?</h2>
            <p className="lead">Describe it. The agent names companies that may own it and checks their websites.</p>
          </div>
          <Question label="The data you need" hint="Recorded customer calls in Spanish" keep="need" next="/find">
            Find
          </Question>
        </section>
      </main>
      <Footer />
    </>
  );
}

/** A field that carries its text to the page that answers it. */
function Question(props: { label: string; hint: string; keep: string; next: string; children: string }) {
  function go(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    sessionStorage.setItem(props.keep, String(new FormData(event.currentTarget).get('text')));
    location.href = props.next;
  }
  return (
    <form className="field" onSubmit={go}>
      <input
        name="text"
        aria-label={props.label}
        placeholder={props.hint}
        minLength={3}
        maxLength={300}
        autoComplete="off"
        required
      />
      <button>{props.children}</button>
    </form>
  );
}

function List({ companies, lastRun }: { companies: Company[]; lastRun: string }) {
  const [verdict, setVerdict] = useState('');
  const [search, setSearch] = useState('');
  const finished = useMemo(
    () =>
      companies
        .filter((company) => company.verdict)
        .sort(
          (a, b) =>
            ORDER.indexOf(a.verdict!) - ORDER.indexOf(b.verdict!) || (b.evidence_score ?? 0) - (a.evidence_score ?? 0),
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

  /** The rows that stay move to their new place, so it is clear what the filter took away. */
  function pick(next: string) {
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (calm || !document.startViewTransition) return setVerdict(next);
    const page = document.documentElement;
    page.classList.add('swapping');
    document
      .startViewTransition(() => flushSync(() => setVerdict(next)))
      .finished.finally(() => page.classList.remove('swapping'));
  }

  return (
    <section className="band" aria-labelledby="companies">
      <div className="list-top">
        <h2 className="title" id="companies">
          {finished.length} {finished.length === 1 ? 'company' : 'companies'} with a verdict
        </h2>
        <div className="filters" role="group" aria-label="Show only one verdict">
          <button type="button" aria-pressed={!verdict} onClick={() => pick('')}>
            All
          </button>
          {ORDER.map((key) => (
            <button type="button" key={key} aria-pressed={verdict === key} onClick={() => pick(verdict === key ? '' : key)}>
              {VERDICTS[key].word}
              <sup>{finished.filter((company) => company.verdict === key).length}</sup>
            </button>
          ))}
        </div>
        <label className="search">
          <span className="hidden">Search the companies</span>
          <input type="search" placeholder="Search" value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
      </div>
      <ul className="rows">
        {shown.map((company) => (
          <Row key={company.id} company={company} />
        ))}
      </ul>
      {!shown.length && (
        <p className="empty">
          {finished.length
            ? 'No finished company matches. Clear the search or pick another verdict.'
            : 'No company is finished yet. Type a name in the Google Sheet and it appears here.'}
        </p>
      )}
      <div className="after-list">
        {waiting.length > 0 && (
          <div>
            <h3>
              {waiting.length} {waiting.length === 1 ? 'company waits' : 'companies wait'} for a verdict
            </h3>
            <p className="small">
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
        <form method="post" action="/run">
          <h3>Add a company</h3>
          <p className="small">
            Type its name in the Google Sheet and it appears here by itself.
            {lastRun && ` Last run: ${lastRun}.`}
          </p>
          <button className="quiet">Check the Google Sheet now</button>
        </form>
      </div>
    </section>
  );
}

const PRIORITY: Record<string, string> = { HIGH: 'High LH2 match', MEDIUM: 'Medium LH2 match', LOW: 'Low LH2 match' };

function Row({ company }: { company: Company }) {
  const verdict = VERDICTS[company.verdict!];
  const score = Math.round((company.evidence_score ?? 0) * 100);
  const match = company.verdict !== 'PASS' && PRIORITY[company.lh2_priority ?? ''];
  return (
    <li>
      <a
        className="row"
        style={{ '--name': `row-${company.id}` } as CSSProperties}
        href={`/company/${company.id}`}
        // The browser lets this name grow into the title of the next page.
        onClick={(event) =>
          event.currentTarget.querySelector<HTMLElement>('.company b')!.style.setProperty('view-transition-name', 'company')
        }
      >
        <span className="company">
          <b>{company.name}</b>
          <small>{company.domain}</small>
        </span>
        <span className="says">
          <Tag look={verdict.look}>{verdict.word}</Tag>
          {match && <small>{match}</small>}
        </span>
        <span className="what">
          {company.what_they_have || 'No sentence on a public page could be verified.'}
          {isWorking(company) && ' It is being checked again now.'}
        </span>
        <span className="number">
          <strong>{score}</strong>
          {company.verdict === 'PASS' ? 'blocker proof' : 'public proof'}
          <Meter at={score} look={verdict.look} />
        </span>
      </a>
    </li>
  );
}

/** One real case, four steps. Each click shows what that step does to the same saved page. */
function How({ example }: { example: Example | null }) {
  const [stage, setStage] = useState(0);
  const stages = [
    ['Read', 'An AI picks the pages worth reading: contracts, privacy notices, SEC filings, annual reports, jobs and news.'],
    ['Quote', 'It copies exact sentences. Code searches the saved page for each one and throws away what is not there.'],
    ['Argue', 'One model judges. A second model from another company attacks the answer.'],
    ['Rule', 'Fixed rules have the last word: no Pursue without a proven route to a licence, and no Pass only because something is missing.'],
  ];
  return (
    <section className="band how" aria-labelledby="how">
      <header>
        <h2 className="title" id="how">
          How it decides
        </h2>
        {example && <p className="lead">Follow one page about {example.company.name} through the four steps.</p>}
      </header>
      <ol className="stages">
        {stages.map(([name, text], number) => (
          <li key={name}>
            <button type="button" aria-pressed={stage === number} onClick={() => setStage(number)}>
              <strong>{name}</strong>
              <span>
                <i>{text}</i>
              </span>
            </button>
          </li>
        ))}
      </ol>
      {example && (
        <div className="desk" data-stage={stage}>
          <div className="sheet">
            <p>
              {example.fact.before}
              <mark>{example.fact.quote}</mark>
              {example.fact.after}
            </p>
          </div>
          <p className="note" aria-live="polite">
            {noteFor(stage, example)}
          </p>
        </div>
      )}
    </section>
  );
}

function noteFor(stage: number, example: Example): ReactNode {
  const { company, fact, models } = example;
  switch (stage) {
    case 0:
      return (
        <>
          <strong>
            {example.read} {example.read === 1 ? 'source' : 'sources'} read.
          </strong> This part comes from a {fact.kind_name.toLowerCase()} on{' '}
          <Outside href={fact.link}>{fact.site}</Outside>.
        </>
      );
    case 1:
      return (
        <>
          <strong>{example.extracted} sentences copied.</strong>{' '}
          {example.dropped
            ? `Code could not find ${example.dropped} of them on the saved pages and threw them out.`
            : 'Code found all of them on the saved pages.'}{' '}
          This one is marked above, word for word.
        </>
      );
    case 2:
      return (
        <>
          <strong>
            {models.judge} judged{models.challenger && `, ${models.challenger} attacked`}.
          </strong>{' '}
          {example.struck
            ? `The attack removed ${example.struck} ${example.struck === 1 ? 'fact' : 'facts'}. This one stayed`
            : 'The attack removed nothing. It read this one as'}
          : {fact.claim}
        </>
      );
    default:
      return (
        <>
          <strong>
            {VERDICTS[company.verdict!].word}, with {example.score} of 100 for public proof.
          </strong>{' '}
          {VERDICTS[company.verdict!].means}. <a href={`/company/${company.id}`}>See all proof for {company.name}</a>
        </>
      );
  }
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
