import { type CSSProperties, type FormEvent, type KeyboardEvent, useEffect, useMemo, useState } from 'react';
import { Footer, Header, ORDER, Outside, Pen, Tag, Meter, VERDICTS, post } from './shared';
import type { Metric, Proof, Score, ScoresData } from './types';

type Row = ScoresData['companies'][number];
/** A visitor's metric. It stays in this browser, with the scores that were already found. */
interface Own extends Metric {
  scores: Record<number, Score>;
}

const SAVED = 'own-metrics';
const shown = (score?: Score) => (score ? String(score.score ?? (score.mark === 'open' ? '?' : '–')) : '');

const shade = (score?: Score) => ({ '--at': score?.score ?? 0 }) as CSSProperties;

export function Scores({ data }: { data: ScoresData }) {
  const rows = useMemo(
    () =>
      data.companies.toSorted(
        (a, b) =>
          ORDER.indexOf(a.verdict!) - ORDER.indexOf(b.verdict!) || (b.evidence_score ?? 0) - (a.evidence_score ?? 0),
      ),
    [data.companies],
  );
  const [chosen, setChosen] = useState(rows[0]?.id);
  const [own, setOwn] = useState<Own[]>(readSaved);
  const company = rows.find((row) => row.id === chosen);

  useEffect(() => {
    try {
      localStorage.setItem(SAVED, JSON.stringify(own));
    } catch {
      // A private window can refuse this. The metrics then live until the page is closed.
    }
  }, [own]);

  async function measure(metric: Metric, row: Row) {
    const score = await post<Score>('/api/metric', { company: row.id, name: metric.name, means: metric.means });
    setOwn((all) =>
      all.map((item) => (item.name === metric.name ? { ...item, scores: { ...item.scores, [row.id]: score } } : item)),
    );
  }

  function move(event: KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = rows[rows.findIndex((row) => row.id === chosen) + step];
    if (next) {
      setChosen(next.id);
      document.getElementById(`row-${next.id}`)?.focus();
    }
  }

  return (
    <>
      <Header current="/scores" />
      <main id="main">
        <div className="head">
          <div>
            <h1>Scorecard</h1>
            <p className="lead">
              Every finished company against the same questions, each out of 10. Pick a company to see the sentences behind
              its numbers. A dash means that no public page answers, which is not the same as zero.
            </p>
          </div>
          <button type="button" className="quiet" onClick={() => saveFile(rows, data.metrics, own)}>
            Download for Excel
          </button>
        </div>
        {company ? (
          <div className="scorecard">
            <div className="grid" role="region" aria-label="Scores of all companies" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th>Company</th>
                    {Object.entries(data.metrics).map(([key, metric]) => (
                      <th key={key}>{metric.name}</th>
                    ))}
                    {own.map((metric) => (
                      <th key={metric.name} className="own">
                        {metric.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody onKeyDown={move}>
                  {rows.map((row) => (
                    <tr key={row.id} aria-selected={row.id === chosen} onClick={() => setChosen(row.id)}>
                      <th scope="row">
                        <button type="button" id={`row-${row.id}`} aria-pressed={row.id === chosen}>
                          {row.name}
                          <Tag look={VERDICTS[row.verdict!].look}>{VERDICTS[row.verdict!].word}</Tag>
                        </button>
                      </th>
                      {Object.keys(data.metrics).map((key) => (
                        <td key={key} className={row.scores[key]?.mark} style={shade(row.scores[key])}>
                          {shown(row.scores[key]) || '–'}
                        </td>
                      ))}
                      {own.map((metric) => (
                        <td
                          key={metric.name}
                          className={metric.scores[row.id]?.mark ?? 'none'}
                          style={shade(metric.scores[row.id])}
                        >
                          {shown(metric.scores[row.id])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Board
              key={company.id}
              company={company}
              metrics={data.metrics}
              own={own}
              measure={measure}
              remove={(name) => setOwn((all) => all.filter((metric) => metric.name !== name))}
            />
          </div>
        ) : (
          <p className="notice">No company is finished yet. Type a name in the Google Sheet and it appears here.</p>
        )}
        <AddMetric
          ready={data.ready.filter((metric) => !own.some((item) => item.name === metric.name))}
          taken={own.map((metric) => metric.name.toLowerCase())}
          add={(metric) => setOwn((all) => [...all, { ...metric, scores: {} }])}
        />
      </main>
      <Footer />
    </>
  );
}

interface BoardProps {
  company: Row;
  metrics: Record<string, Metric>;
  own: Own[];
  measure: (metric: Metric, row: Row) => Promise<void>;
  remove: (name: string) => void;
}

function Board({ company, metrics, own, measure, remove }: BoardProps) {
  const verdict = VERDICTS[company.verdict!];
  const all = [
    ...Object.entries(metrics).map(([key, metric]) => ({ ...metric, score: company.scores[key] })),
    ...own.map((metric) => ({ ...metric, score: metric.scores[company.id] })),
  ];
  const met = all.filter(({ score }) => score?.mark === 'for');
  const open = all.filter(({ score }) => score && score.mark !== 'for');
  return (
    <section className="board" aria-live="polite" aria-label={`Scores of ${company.name}`}>
      <header>
        <h2>{company.name}</h2>
        <Tag look={verdict.look}>{verdict.word}</Tag>
        <p>
          <strong>{met.length} met</strong>
          {met.length > 0 && `: ${met.map(({ name }) => name.toLowerCase()).join(', ')}`}. <strong>{open.length} not met</strong>
          {open.length > 0 && `: ${open.map(({ name }) => name.toLowerCase()).join(', ')}`}.
        </p>
        <a href={`/company/${company.id}`}>Open the full page</a>
      </header>
      <ul>
        {Object.entries(metrics).map(([key, metric]) => (
          <Line key={key} metric={metric} score={company.scores[key]} />
        ))}
        {own.map((metric) => (
          <Line key={metric.name} metric={metric} score={metric.scores[company.id]}>
            <Measure run={() => measure(metric, company)} done={Boolean(metric.scores[company.id])} />
            <button type="button" className="quiet" onClick={() => remove(metric.name)}>
              Remove metric
            </button>
          </Line>
        ))}
      </ul>
    </section>
  );
}

function Line({ metric, score, children }: { metric: Metric; score?: Score; children?: React.ReactNode }) {
  const best = score?.proof[0];
  // A dispute shows its strongest sentence from each side.
  const other = score?.mark === 'open' ? score.proof.find((proof) => proof.direction !== best?.direction) : undefined;
  const rest = score?.proof.filter((proof) => proof !== best && proof !== other) ?? [];
  return (
    <li>
      <div className="line-top">
        <h3>{metric.name}</h3>
        <p className="points">
          {score ? (
            <>
              <strong>{shown(score)}</strong>
              {score.score !== null && ' of 10'}
            </>
          ) : (
            'Not checked'
          )}
        </p>
      </div>
      <Meter at={(score?.score ?? 0) * 10} look={score?.mark ?? 'none'} />
      <p className="why">
        {score ? `${score.answer}. ` : ''}
        <span className="small">Full points: {metric.means || metric.name}</span>
      </p>
      {best && <Quote proof={best} />}
      {other && <Quote proof={other} />}
      {rest.length > 0 && (
        <details>
          <summary>{rest.length} more</summary>
          {rest.map((proof) => (
            <Quote key={proof.quote} proof={proof} />
          ))}
        </details>
      )}
      {children && <div className="line-actions">{children}</div>}
    </li>
  );
}

function Quote({ proof }: { proof: Proof }) {
  return (
    <div className="proof">
      <blockquote>
        <Pen mark={proof.direction}>{proof.quote}</Pen>
      </blockquote>
      <p className="small">
        {proof.strength}: {proof.says} <Outside href={proof.link}>{proof.place}</Outside>
      </p>
    </div>
  );
}

function Measure({ run, done }: { run: () => Promise<void>; done: boolean }) {
  const [state, setState] = useState<'' | 'reading' | 'failed'>('');
  async function start() {
    setState('reading');
    try {
      await run();
      setState('');
    } catch {
      setState('failed');
    }
  }
  return (
    <>
      <button type="button" className={done ? 'quiet' : ''} onClick={start} disabled={state === 'reading'}>
        {state === 'reading' ? 'Reading the saved pages' : done ? 'Check again' : 'Check this company'}
      </button>
      {state === 'failed' && <span>The free AI limit is reached. Try again in a minute.</span>}
    </>
  );
}

function AddMetric({ ready, taken, add }: { ready: Metric[]; taken: string[]; add: (metric: Metric) => void }) {
  const [name, setName] = useState('');
  const [means, setMeans] = useState('');
  function submit(event: FormEvent) {
    event.preventDefault();
    if (taken.includes(name.trim().toLowerCase())) return;
    add({ name: name.trim(), means: means.trim() });
    setName('');
    setMeans('');
  }
  return (
    <section className="part add">
      <header>
        <h2 className="title">Add your own metric</h2>
        <p className="small">
          An AI searches the saved pages of a company for proof. It must copy exact sentences, and code checks each one.
          Then fixed rules give the points: direct proof 10, supporting proof 6, only a hint 3, proof against it 0. If
          pages disagree, there is no number.
        </p>
        <p className="small">Your metrics stay in this browser. They never change a verdict.</p>
      </header>
      <form onSubmit={submit}>
        <label>
          Name
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            minLength={3}
            maxLength={60}
            placeholder="Data partnership available"
            required
          />
        </label>
        <label>
          What must a page say for 10 points?
          <textarea
            value={means}
            onChange={(event) => setMeans(event.target.value)}
            maxLength={300}
            rows={2}
            placeholder="The company says that it offers its data to partners."
            required
          />
        </label>
        <button>Add metric</button>
        {ready.length > 0 && (
          <div className="ideas">
            {ready.map((metric) => (
              <button type="button" key={metric.name} title={metric.means} onClick={() => add(metric)}>
                {metric.name}
              </button>
            ))}
          </div>
        )}
      </form>
    </section>
  );
}

function readSaved(): Own[] {
  try {
    return JSON.parse(localStorage.getItem(SAVED) ?? '[]');
  } catch {
    return [];
  }
}

function saveFile(rows: Row[], metrics: Record<string, Metric>, own: Own[]) {
  // A cell that starts with one of these signs would run as a formula in Excel.
  const cell = (value: string | number) => `"${String(value).replace(/^([=+\-@\t])/, "'$1").replaceAll('"', '""')}"`;
  const lines = [
    ['Company', 'Website', 'Verdict', ...Object.values(metrics).map((m) => m.name), ...own.map((m) => m.name)],
    ...rows.map((row) => [
      row.name,
      row.domain ?? '',
      VERDICTS[row.verdict!].word,
      ...[...Object.keys(metrics).map((key) => row.scores[key]), ...own.map((m) => m.scores[row.id])].map((score) =>
        !score ? 'not checked' : (score.score ?? (score.mark === 'open' ? 'disputed' : 'no public proof')),
      ),
    ]),
  ];
  const file = new Blob([`\ufeff${lines.map((line) => line.map(cell).join(',')).join('\r\n')}`], { type: 'text/csv' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = 'lh2-data-scout-scorecard.csv';
  link.click();
  URL.revokeObjectURL(link.href);
}
