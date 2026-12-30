import { useRef, useState } from 'react';
import { Chat } from './Chat';
import { LawCheck } from './LawCheck';
import { Copy, Footer, Header, Meter, Outside, Pen, Shared, Tag, VERDICTS } from './shared';
import type { CompanyData, Dossier, Fact, Match } from './types';

const BUYERS = { IN: 'India', US: 'United States', EU: 'European Union', GB: 'United Kingdom', CN: 'China' };
const FIRST = ['Who owns the data?', 'Does it already license data?', 'Which laws matter if the data goes to India?', 'How should we negotiate?'];

export function CompanyPage({ data }: { data: CompanyData }) {
  const { company, dossier: d, laws, working } = data;
  const panel = useRef<HTMLDialogElement>(null);
  const look = company.verdict ? VERDICTS[company.verdict].look : 'unsure';
  const facts = new Map(d?.questions.flatMap((q) => q.sides.flatMap(([, list]) => list)).map((f) => [f.number, f]));
  d?.environment_facts.forEach((fact) => facts.set(fact.number, fact));

  return (
    <>
      <Header current="" />
      <main id="main">
        <header className="cover">
          <p className="crumb">
            <a href="/">All companies</a>
          </p>
          <div className="cover-grid">
            <div>
              {d && (
                <p className="verdict">
                  <Tag look={look}>{d.verdict.word}</Tag>
                  {company.badge && <Shared badge={company.badge} />}
                </p>
              )}
              <h1>{company.name}</h1>
              <p className="lead">
                {d
                  ? (d.judgment.recommendation ??
                    'We found no sentence on a public page that we could verify, so the agent does not guess.')
                  : company.status === 'NEEDS WEBSITE'
                    ? `We could not confirm which website belongs to ${company.name}. Type it in the Website column of the Sheet and the agent starts again.`
                    : `${company.status}. The verdict appears here when the research is finished.`}
              </p>
            </div>
            {d?.judgment.follow_up_question && (
              <aside className="first">
                <h2>Ask them this first</h2>
                <p>{d.judgment.follow_up_question}</p>
                <div>
                  <Copy text={d.judgment.follow_up_question}>Copy question</Copy>
                  <Copy text={d.brief}>Copy whole brief</Copy>
                </div>
              </aside>
            )}
          </div>
          {d && (
            <dl className="measures">
              <div>
                <dt>{d.is_pass ? 'How sure the blocker is' : 'Public proof'}</dt>
                <dd>
                  {d.score} <small>of 100</small>
                </dd>
              </div>
              <div>
                <dt>LH2 match</dt>
                <dd>{!d.lh2 ? 'Not checked yet' : d.lh2.is_used ? PRIORITIES[d.lh2.priority][1] : 'Not used for a pass'}</dd>
              </div>
              <div>
                <dt>Sources read</dt>
                <dd>
                  {d.read} <small>of {d.sources.length}</small>
                </dd>
              </div>
              <div>
                <dt>{working ? 'Checked, and again right now' : 'Checked'}</dt>
                <dd>
                  {d.checked}{' '}
                  {company.domain && (
                    <small className="site">
                      <Outside href={`https://${company.domain}`}>{company.domain}</Outside>
                    </small>
                  )}
                </dd>
              </div>
            </dl>
          )}
          {!d && company.domain && (
            <p className="small domain">
              <Outside href={`https://${company.domain}`}>{company.domain}</Outside>
            </p>
          )}
        </header>
        {d && (
          <>
            <nav className="index" aria-label="Parts of this page">
              <a href="#answer">Answer</a>
              {d.lh2 && <a href="#match">LH2 match</a>}
              <a href="#laws">Data laws</a>
              <a href="#proof">Proof</a>
              <a href="#work">How we checked</a>
              <button type="button" onClick={() => panel.current?.showModal()}>
                Ask about {company.name}
              </button>
            </nav>
            <Notices d={d} />
            <Answer d={d} facts={facts} />
            {d.lh2 && <MatchSection match={d.lh2} word={d.verdict.word} facts={facts} />}
            <LawCheck company={company.id} name={company.name} saved={laws} />
            <ProofSection d={d} />
            <Environment d={d} facts={facts} />
            <Work d={d} company={company.id} name={company.name} />
            <dialog ref={panel} className="panel" aria-label={`Ask about ${company.name}`} closedby="any">
              <div className="panel-top">
                <h2>Ask about {company.name}</h2>
                <button type="button" className="quiet" onClick={() => panel.current?.close()}>
                  Close
                </button>
              </div>
              <Chat company={company} buyers={BUYERS} start={FIRST} />
            </dialog>
          </>
        )}
      </main>
      <Footer />
    </>
  );
}

function Notices({ d }: { d: Dossier }) {
  const notes = [
    d.note && `${d.note}. The verdict rests on other sources.`,
    d.unconfirmed.length > 0 &&
      `No quote confirms this number: ${d.unconfirmed.join(', ')}. Check it before you use it.`,
    d.corrected && `Our rules changed the AI’s first answer: ${d.corrected}.`,
  ].filter(Boolean);
  return notes.map((note) => (
    <p className="notice" key={String(note)}>
      {note}
    </p>
  ));
}

/** Numbers behind a sentence. A click shows the quote right there. */
function Refs({ numbers, facts }: { numbers: number[]; facts: Map<number, Fact> }) {
  const [open, setOpen] = useState<number | null>(null);
  const fact = open === null ? undefined : facts.get(open);
  return (
    <>
      <span className="refs">
        {numbers
          .filter((number) => facts.has(number))
          .map((number) => (
            <button
              type="button"
              key={number}
              aria-expanded={open === number}
              aria-label={`Proof ${number}`}
              onClick={() => setOpen(open === number ? null : number)}
            >
              {number}
            </button>
          ))}
      </span>
      {fact && (
        <span className="peek">
          <q className="quoted">{fact.quote}</q>
          <Outside href={fact.link}>
            {fact.kind_name} on {fact.site}
          </Outside>
        </span>
      )}
    </>
  );
}

function Answer({ d, facts }: { d: Dossier; facts: Map<number, Fact> }) {
  const { judgment } = d;
  return (
    <>
      {judgment.what_they_have && (
        <section id="answer" className="part">
          <header>
            <h2 className="title">The answer</h2>
            <p className="small">The numbers open the sentence behind each statement.</p>
          </header>
          <div>
            <div className="block">
              <h3>What they have</h3>
              <p className="big">{judgment.what_they_have}</p>
            </div>
            <div className="block">
              <h3>Who can license it</h3>
              <p className="mid">{judgment.who_can_license_it}</p>
            </div>
            <div className="block">
              <h3>AI training by others</h3>
              <p className="mid">
                <Tag look={d.training[0]}>{d.training[1]}</Tag>{' '}
                {d.training[0] !== 'none' && <Refs numbers={judgment.ai_training.facts} facts={facts} />}
              </p>
            </div>
            <div className="block">
              <h3>Why this answer</h3>
              <ul className="lines">
                {judgment.reasons.map((reason) => (
                  <li key={reason.text}>
                    {reason.text} <Refs numbers={reason.facts} facts={facts} />
                  </li>
                ))}
              </ul>
            </div>
            {judgment.data_assets.length > 0 && (
              <div className="block">
                <h3>What data exists, and who owns it</h3>
                <ul className="lines assets">
                  {judgment.data_assets.map((asset) => (
                    <li key={asset.name}>
                      <div>
                        {asset.name} <Refs numbers={asset.facts} facts={facts} />
                      </div>
                      <span className="owner">{d.owners[asset.owner]}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {d.revised && (
              <p className="small">
                These sentences were written again after a second AI or our rules objected. The quotes are the proof, not
                the sentences.
              </p>
            )}
          </div>
        </section>
      )}
      <section id={judgment.what_they_have ? 'points' : 'answer'} className="part">
        <header>
          <h2 className="title">Five questions</h2>
          <p className="small">
            {d.is_pass
              ? 'A pass rests on its strongest blocker, not on this sum.'
              : 'How much of the five questions public pages answer. It is not the chance that a deal works.'}
          </p>
        </header>
        <div>
          <ul className="bars">
            {d.questions.map((question) => (
              <li key={question.key}>
                <a href={`#${question.key}`}>
                  <span>{question.name}</span>
                  <span>
                    {question.points} of {question.weight}
                  </span>
                  <Meter at={question.filled} look={question.mark} />
                </a>
              </li>
            ))}
          </ul>
          <p className="small key">
            <Tag look="for">For a deal</Tag> <Tag look="open">Disputed</Tag> <Tag look="against">Against</Tag>
          </p>
          {judgment.would_change_my_mind?.length > 0 && (
            <div className="block">
              <h3>What would change this answer</h3>
              <ul className="lines">
                {judgment.would_change_my_mind.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>
    </>
  );
}

const PRIORITIES = {
  HIGH: ['for', 'High'],
  MEDIUM: ['open', 'Medium'],
  LOW: ['against', 'Low'],
  UNKNOWN: ['none', 'Not known yet'],
} as const;
const ANSWERS = { yes: ['for', 'Yes'], no: ['against', 'No'], unknown: ['none', 'Not known'] } as const;

function source(url: string) {
  const { hostname } = new URL(url);
  return hostname === 'lh2.ai' ? hostname : `LH2 job post on ${hostname}`;
}

/** Who to contact first. The verdict above does not depend on it. */
function MatchSection({ match, word, facts }: { match: Match; word: string; facts: Map<number, Fact> }) {
  const [mark, priority] = PRIORITIES[match.priority];
  return (
    <section id="match" className="part">
      <header>
        <h2 className="title">LH2 match</h2>
        <Tag look={mark}>{priority}</Tag>
        <p className="small">
          {match.is_used
            ? 'It says who to contact first. It never changes the verdict.'
            : `It is not used, because the verdict is ${word}.`}
        </p>
      </header>
      <div>
      <table className="match">
        <thead>
          <tr>
            <th>What LH2 looks for</th>
            <th>This company</th>
            <th>Where we got it from</th>
          </tr>
        </thead>
        <tbody>
          {match.criteria.map((part) => (
            <tr key={part.key}>
              <td>{part.name}</td>
              <td>
                <Tag look={ANSWERS[part.answer][0]}>{ANSWERS[part.answer][1]}</Tag>
                {part.key === 'field' && part.answer !== 'unknown' && `, ${match.field}`}{' '}
                <Refs numbers={part.facts} facts={facts} />
              </td>
              <td className="small">
                {part.url ? (
                  <>
                    <q>{part.quote}</q> <Outside href={part.url}>{source(part.url)}</Outside>
                  </>
                ) : (
                  'Our assumption. LH2 does not say this in public'
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {match.example ? (
        <div className="similar">
          <h3>Most similar to {match.example.name}</h3>
          <p>
            {match.example.what} {match.why_similar}
          </p>
          <span className="peek">
            <q className="quoted">{match.example.quote}</q>
            <Outside href={match.example.url}>{source(match.example.url)}</Outside>
          </span>
        </div>
      ) : (
        <p className="small">No similar LH2 example found.</p>
      )}
      <p className="small">LH2 names no partner or client in public, so the examples come from its own data catalog.</p>
      </div>
    </section>
  );
}

function ProofSection({ d }: { d: Dossier }) {
  return (
    <section id="proof" className="part">
      <header>
        <h2 className="title">The proof</h2>
        <p className="small">
          Every marked sentence was found, word for word, on the page we saved.
          {d.asset && ` The verdict is about ${d.asset}.`}
        </p>
      </header>
      <div>
      {d.questions.map((question) => {
        const sides = question.sides.filter(([, facts]) => facts.length);
        return (
          <section className="question" id={question.key} key={question.key}>
            <header>
              <h3>{question.name}</h3>
              <Tag look={question.mark}>{question.answer}</Tag>
              {question.is_gap && <p className="small">This is the biggest open question.</p>}
            </header>
            <div>
              {sides.map(([side, facts]) => (
                <div key={side} className={side}>
                  {sides.length > 1 && <h4>{side === 'for' ? 'For a deal' : 'Against a deal'}</h4>}
                  {facts.map((fact) => (
                    <ProofSheet key={fact.number} fact={fact} />
                  ))}
                </div>
              ))}
              {!sides.length && <p className="proof">No page we read answers this.</p>}
            </div>
          </section>
        );
      })}
      </div>
    </section>
  );
}

function ProofSheet({ fact }: { fact: Fact }) {
  return (
    <article className="proof" id={`fact-${fact.number}`}>
      <blockquote>
        <Pen mark={fact.direction}>{fact.quote}</Pen>
      </blockquote>
      <p>
        <span className="refs">
          <b>{fact.number}</b>
        </span>
        {fact.claim}
      </p>
      <p className="small">
        {fact.strength_name} about {fact.asset_name}.{' '}
        <Outside href={fact.link}>
          {fact.kind_name} on {fact.site}
        </Outside>
        {fact.date && `, ${fact.date}`}
        {fact.counted === false && '. Not counted, because the verdict is about other data'}
      </p>
      {(fact.before || fact.after) && (
        <details>
          <summary>Read it on the page we saved</summary>
          <p className="saved">
            {fact.before}
            <Pen mark={fact.direction}>{fact.quote}</Pen>
            {fact.after}
          </p>
        </details>
      )}
      {fact.was && <p className="small">The second AI made this claim more careful. Before: “{fact.was}”</p>}
    </article>
  );
}

function Environment({ d, facts }: { d: Dossier; facts: Map<number, Fact> }) {
  const idea = d.judgment.environment;
  if (!idea) return null;
  return (
    <section className="part">
      <header>
        <h2 className="title">Could its software train AI agents?</h2>
      </header>
      <div>
      <p className="mid">
        {idea.answer[0].toUpperCase() + idea.answer.slice(1)}. {idea.reason} <Refs numbers={idea.facts} facts={facts} />
      </p>
      <p className="small">
        A separate idea: a safe copy of the software in which AI agents practise. It never changes the verdict.
      </p>
      </div>
    </section>
  );
}

function Work({ d, company, name }: { d: Dossier; company: number; name: string }) {
  return (
    <section id="work" className="part work">
      <header>
        <h2 className="title">Check our work</h2>
      </header>
      <div>
      <details>
        <summary>
          Where we looked: {d.read} of {d.sources.length} sources could be read
        </summary>
        <table className="sources">
          <thead>
            <tr>
              <th>Source</th>
              <th>Address</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {d.sources.map((source, number) => (
              <tr key={number}>
                <td>{source.kind_name}</td>
                <td className="address">
                  {source.status === 'ok' && /^https?:/.test(source.url) ? (
                    <Outside href={source.url}>{source.url}</Outside>
                  ) : (
                    source.url
                  )}
                </td>
                <td>
                  {source.status_name}
                  {source.detail && `: ${source.detail}`}
                  <span className="small">{source.when}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details>
        <summary>
          What we threw out: {d.dropped.length} by code, {d.struck.length} by the second AI
        </summary>
        <p>
          The first AI proposed {d.extracted} facts. {d.used} survived.
        </p>
        <ul>
          {d.dropped.map((fact, number) => (
            <li key={`code-${number}`}>
              <strong>Code:</strong> {fact.reason}. <q>{fact.quote}</q>
            </li>
          ))}
          {d.struck.map((fact) => (
            <li key={fact.number}>
              <strong>Second AI:</strong> {fact.struck} <q>{fact.quote}</q>
            </li>
          ))}
        </ul>
      </details>
      {d.has_picture && (
        <details>
          <summary>The home page as our browser saw it</summary>
          <img src={`/company/${company}/home.jpg`} alt={`Home page of ${name}`} loading="lazy" width="1024" height="640" />
        </details>
      )}
      <details>
        <summary>How the number is made</summary>
        <p>
          Each question has a maximum: data 30, rights 25, and 15 each for the other three. A quote earns more when it is
          direct proof and when the source can really know: a contract proves rights, a job post cannot. Repeats from one
          page count half, then a quarter. Proof for and against cancel each other out.
        </p>
        <p className="small">
          {d.models.reader && `Read by ${d.models.reader}. `}Judged by {d.models.judge}. Attacked by{' '}
          {d.models.challenger ?? 'nobody, because there was nothing to attack'}.
        </p>
      </details>
      </div>
    </section>
  );
}
