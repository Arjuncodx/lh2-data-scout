import { type CSSProperties, type FormEvent, type KeyboardEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import empty from './empty.webp';
import layers from './layers.webp';
import { Footer, Header, ORDER, Outside, Pen, Tag, VERDICTS, post, withMotion } from './shared';
import type { Metric, Proof, Score, ScoresData } from './types';
import waitingPicture from './waiting.webp';

type Row = ScoresData['companies'][number];
/** A visitor's metric. It stays in this browser, with the scores that were already found. */
interface Own extends Metric {
  scores: Record<number, Score>;
}

const SAVED = 'own-metrics';
const MOST = 3;
const SHORT: Record<string, string> = {
  data: 'Data',
  rights: 'Rights',
  scarcity: 'Scarcity',
  compliance: 'Compliance',
  timing: 'Timing',
};
const KEYS = Object.keys(SHORT);
/** Pass stands last and apart, because its number answers another question. */
const GROUPS = [...ORDER.filter((key) => key !== 'PASS'), 'PASS'];
const sureness = (row: Row) => Math.round((row.evidence_score ?? 0) * 100);
/** For a Pass the same number means something else: how sure the fact is that blocks a deal. */
const total = (row: Row) => (row.verdict === 'PASS' ? `Blocker ${sureness(row)}% sure` : `${sureness(row)} of 100 points`);
const asText = (score?: Score) => (score ? String(score.score ?? (score.mark === 'open' ? '?' : '–')) : '');
const inWords = (score?: Score) => {
  if (!score) return 'not checked';
  if (score.score !== null) return `${score.score} of 10`;
  return score.mark === 'open' ? 'the sources disagree' : 'no public answer';
};

export function Scores({ data }: { data: ScoresData }) {
  const [verdict, setVerdict] = useState('');
  const [sort, setSort] = useState('total');
  const [picked, setPicked] = useState<number[]>([]);
  const [comparing, setComparing] = useState(false);
  const [opened, setOpened] = useState(() => idIn(location.hash));
  const [own, setOwn] = useState<Own[]>(readSaved);
  const { companies, waiting } = data;
  const company = companies.find((row) => row.id === opened);

  const groups = useMemo(() => {
    const worth = (row: Row) => (sort === 'total' ? sureness(row) : (row.scores[sort]?.score ?? -1));
    const sorted = companies.toSorted((a, b) =>
      sort === 'name' ? a.name.localeCompare(b.name) : worth(b) - worth(a) || a.name.localeCompare(b.name),
    );
    return GROUPS.map((key) => ({ key, rows: sorted.filter((row) => row.verdict === key) })).filter(
      ({ key, rows }) => rows.length && (!verdict || key === verdict),
    );
  }, [companies, sort, verdict]);

  useEffect(() => {
    try {
      localStorage.setItem(SAVED, JSON.stringify(own));
    } catch {
      // A private window can refuse this. The metrics then live until the page is closed.
    }
  }, [own]);

  // The open company stands in the address, so "back" on a phone closes it and a link can show it.
  useEffect(() => {
    const read = () => setOpened(idIn(location.hash));
    addEventListener('popstate', read);
    return () => removeEventListener('popstate', read);
  }, []);
  function open(id: number) {
    history.pushState({ ours: true }, '', `#company-${id}`);
    setOpened(id);
  }
  function close() {
    if (history.state?.ours) history.back();
    else history.replaceState(null, '', location.pathname);
    setOpened(undefined);
  }

  async function measure(metric: Metric, row: Row) {
    const score = await post<Score>('/api/metric', { company: row.id, name: metric.name, means: metric.means });
    setOwn((all) =>
      all.map((item) => (item.name === metric.name ? { ...item, scores: { ...item.scores, [row.id]: score } } : item)),
    );
  }

  function move(event: KeyboardEvent<HTMLElement>) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('.who button')];
    const at = buttons.indexOf(event.target as HTMLButtonElement);
    if (!step || at < 0) return;
    event.preventDefault();
    buttons[at + step]?.focus();
  }

  const pick = (id: number) =>
    setPicked((all) => (all.includes(id) ? all.filter((item) => item !== id) : [...all, id]));

  return (
    <>
      <div className="banner">
        <Header current="/scores" over />
        <img src={layers} alt="" />
        <h1>Scorecard</h1>
        <p className="lead">10 is good for a data deal. 0 means that a public page speaks against it.</p>
      </div>
      <main id="main">
        {companies.length > 0 ? (
          <section className="band scores" aria-label="Scores of all companies">
            <div className="tools">
              <div className="filters" role="group" aria-label="Show only one verdict">
                <button type="button" aria-pressed={!verdict} onClick={() => withMotion(() => setVerdict(''))}>
                  All<sup>{companies.length}</sup>
                </button>
                {GROUPS.map((key) => {
                  const count = companies.filter((row) => row.verdict === key).length;
                  return (
                    count > 0 && (
                      <button
                        type="button"
                        key={key}
                        aria-pressed={verdict === key}
                        onClick={() => withMotion(() => setVerdict(verdict === key ? '' : key))}
                      >
                        {VERDICTS[key].word}
                        <sup>{count}</sup>
                      </button>
                    )
                  );
                })}
              </div>
              <label className="sort">
                Sort by
                <select value={sort} onChange={(event) => withMotion(() => setSort(event.target.value))}>
                  <option value="total">Total</option>
                  {KEYS.map((key) => (
                    <option key={key} value={key}>
                      {SHORT[key]}
                    </option>
                  ))}
                  <option value="name">Name</option>
                </select>
              </label>
            </div>
            <Legend />
            <div className="score-head" aria-hidden="true">
              <span />
              {KEYS.map((key) => (
                <span key={key} title={data.metrics[key].name}>
                  {SHORT[key]}
                </span>
              ))}
            </div>
            <div onKeyDown={move}>
              {groups.map(({ key, rows }) => (
                <section key={key} className={`group ${VERDICTS[key].look}`} aria-labelledby={`group-${VERDICTS[key].look}`}>
                  <header>
                    <h2 id={`group-${VERDICTS[key].look}`}>{VERDICTS[key].word}</h2>
                    <p>
                      {VERDICTS[key].means}.
                      {key === 'PASS' && ' The percentage says how sure that fact is, so do not compare it with the points above.'}
                    </p>
                  </header>
                  <ul>
                    {rows.map((row) => (
                      <li key={row.id} style={{ '--name': `row-${row.id}` } as CSSProperties}>
                        <input
                          type="checkbox"
                          aria-label={`Compare ${row.name}`}
                          checked={picked.includes(row.id)}
                          disabled={picked.length === MOST && !picked.includes(row.id)}
                          onChange={() => pick(row.id)}
                        />
                        <div className="who">
                          <button type="button" aria-haspopup="dialog" onClick={() => open(row.id)}>
                            {row.name}
                          </button>
                          <p>
                            <Tag look={VERDICTS[key].look}>{VERDICTS[key].word}</Tag>
                            <span>{total(row)}</span>
                          </p>
                        </div>
                        <dl>
                          {KEYS.map((name) => (
                            <div key={name}>
                              <dt>{SHORT[name]}</dt>
                              <dd>
                                <Points score={row.scores[name]} />
                              </dd>
                            </div>
                          ))}
                        </dl>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          </section>
        ) : (
          <section className="band still">
            <img src={empty} alt="" width="480" height="495" />
            <div>
              <h2 className="title">No company is finished yet</h2>
              <p className="lead">Type a name in the Google Sheet. Its scores appear here by themselves.</p>
            </div>
          </section>
        )}
        {waiting.length > 0 && !verdict && (
          <section className="band still" aria-labelledby="waiting">
            <img src={waitingPicture} alt="" width="640" height="457" loading="lazy" />
            <div>
              <h2 className="title" id="waiting">
                {waiting.length} {waiting.length === 1 ? 'company waits' : 'companies wait'} for a verdict
              </h2>
              <p className="small">The agent works through them by itself, as fast as the free AI limits allow.</p>
              <ul>
                {waiting.map((row) => (
                  <li key={row.id}>
                    <a href={`/company/${row.id}`}>{row.name}</a>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        )}
        <OwnMetrics
          rows={GROUPS.flatMap((key) => companies.filter((row) => row.verdict === key))}
          own={own}
          ready={data.ready.filter((metric) => !own.some((item) => item.name === metric.name))}
          add={(metric) => setOwn((all) => [...all, { ...metric, scores: {} }])}
          remove={(name) => setOwn((all) => all.filter((metric) => metric.name !== name))}
          measure={measure}
        />
        {companies.length > 0 && (
          <section className="part take-away">
            <h2 className="title">Take it with you</h2>
            <div>
              <p className="lead">Every score, with your own metrics, in a file that Excel opens.</p>
              <button type="button" onClick={() => saveFile(companies, data.metrics, own)}>
                Download for Excel
              </button>
            </div>
          </section>
        )}
      </main>
      {picked.length > 0 && (
        <div className="tray" role="region" aria-label="Companies to compare">
          <p>
            {picked.map((id) => companies.find((row) => row.id === id)?.name).join(', ')}
            {picked.length === 1 && <span>. Tick one or two more to compare.</span>}
          </p>
          <button type="button" className="quiet" onClick={() => setPicked([])}>
            Clear
          </button>
          <button type="button" disabled={picked.length < 2} onClick={() => setComparing(true)}>
            Compare
          </button>
        </div>
      )}
      <Footer />
      {company && (
        <Panel title={company.name} close={close}>
          <Details company={company} metrics={data.metrics} own={own} measure={measure} />
        </Panel>
      )}
      {comparing && (
        <Panel title="Side by side" className="wide" close={() => setComparing(false)}>
          <Compare
            rows={picked.map((id) => companies.find((row) => row.id === id)!)}
            metrics={[
              ...KEYS.map((key) => ({ name: SHORT[key], of: (row: Row) => row.scores[key] })),
              ...own.map((metric) => ({ name: metric.name, of: (row: Row) => metric.scores[row.id] })),
            ]}
          />
        </Panel>
      )}
    </>
  );
}

const idIn = (hash: string) => Number(/^#company-(\d+)$/.exec(hash)?.[1]) || undefined;

/** A number with its bar. "?" and "–" get a track of their own, so nobody reads them as zero. */
function Points({ score }: { score?: Score }) {
  const kind = !score ? 'unasked' : score.score === null ? (score.mark === 'open' ? 'split' : 'blank') : score.score ? 'some' : 'zero';
  return (
    <span className={`points ${kind}`} style={{ '--at': score?.score ?? 0 } as CSSProperties}>
      <b aria-hidden="true">{asText(score)}</b>
      <span className="hidden">{inWords(score)}</span>
      <i />
    </span>
  );
}

function Legend() {
  const examples: [Score, string][] = [
    [{ score: 7, mark: 'for', answer: '', proof: [] }, 'Points out of 10'],
    [{ score: 0, mark: 'against', answer: '', proof: [] }, 'Proof against it'],
    [{ score: null, mark: 'open', answer: '', proof: [] }, 'Sources disagree'],
    [{ score: null, mark: 'none', answer: '', proof: [] }, 'No public answer'],
  ];
  return (
    <ul className="legend" aria-label="What the signs mean">
      {examples.map(([score, words]) => (
        <li key={words}>
          <Points score={score} />
          {words}
        </li>
      ))}
    </ul>
  );
}

/** Opens at the side, and as a full page on a phone. Escape, a click outside and "Close" shut it. */
function Panel({ title, className = '', close, children }: { title: string; className?: string; close: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  return (
    <dialog ref={dialog} className={`panel ${className}`} aria-label={title} closedby="any" onClose={close}>
      <div className="panel-top">
        <h2>{title}</h2>
        <button type="button" className="quiet" onClick={() => dialog.current?.close()}>
          Close
        </button>
      </div>
      {children}
    </dialog>
  );
}

interface DetailsProps {
  company: Row;
  metrics: Record<string, Metric>;
  own: Own[];
  measure: (metric: Metric, row: Row) => Promise<void>;
}

function Details({ company, metrics, own, measure }: DetailsProps) {
  const verdict = VERDICTS[company.verdict!];
  return (
    <div className="details">
      <p className="sum">
        <Tag look={verdict.look}>{verdict.word}</Tag>
        <span>{total(company)}</span>
      </p>
      {company.recommendation && <p className="lead">{company.recommendation}</p>}
      <p className="ways">
        <a href={`/company/${company.id}`}>Open the full page</a>
        <a href={`/ask?company=${company.id}`}>Ask about it</a>
      </p>
      <ul>
        {KEYS.map((key) => (
          <Line key={key} name={SHORT[key]} means={metrics[key].means} score={company.scores[key]} />
        ))}
        {own.map((metric) => (
          <Line key={metric.name} name={metric.name} means={metric.means} score={metric.scores[company.id]}>
            <Measure run={() => measure(metric, company)} done={Boolean(metric.scores[company.id])} />
          </Line>
        ))}
      </ul>
    </div>
  );
}

/** The best sentence. A dispute has two: the strongest from each side. */
function strongest(score?: Score): Proof[] {
  const [best] = score?.proof ?? [];
  const other = score?.mark === 'open' && score.proof.find((proof) => proof.direction !== best.direction);
  return [best, other].filter((proof) => !!proof);
}

function Line({ name, means, score, children }: { name: string; means: string; score?: Score; children?: ReactNode }) {
  const best = strongest(score);
  const rest = score?.proof.filter((proof) => !best.includes(proof)) ?? [];
  return (
    <li>
      <div className="line-top">
        <h3>{name}</h3>
        <Points score={score} />
      </div>
      <p>
        {score ? `${score.answer}. ` : 'Not checked yet. '}
        <span className="small">10 points if: {means || name}</span>
      </p>
      {best.map((proof) => (
        <Quote key={proof.quote} proof={proof} />
      ))}
      {rest.length > 0 && (
        <details>
          <summary>
            {rest.length} more {rest.length === 1 ? 'sentence' : 'sentences'}
          </summary>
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
      <p>{proof.says}</p>
      <blockquote>
        <Pen mark={proof.direction}>{proof.quote}</Pen>
      </blockquote>
      <p className="small">
        {proof.strength} from <Outside href={proof.link}>{proof.place.toLowerCase()}</Outside>
      </p>
    </div>
  );
}

function Compare({ rows, metrics }: { rows: Row[]; metrics: { name: string; of: (row: Row) => Score | undefined }[] }) {
  return (
    <table className="compare" style={{ '--count': rows.length } as CSSProperties}>
      <thead>
        <tr>
          <td />
          {rows.map((row) => (
            <th key={row.id} scope="col">
              <a href={`/company/${row.id}`}>{row.name}</a>
              <Tag look={VERDICTS[row.verdict!].look}>{VERDICTS[row.verdict!].word}</Tag>
              <span>{total(row)}</span>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {metrics.map(({ name, of }) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            {rows.map((row) => {
              const score = of(row);
              return (
                <td key={row.id}>
                  <Points score={score} />
                  {strongest(score).map((proof) => (
                    <p key={proof.quote} title={proof.says}>
                      {score!.mark === 'open' && <strong>{proof.direction === 'for' ? 'For: ' : 'Against: '}</strong>}
                      {proof.says}
                    </p>
                  ))}
                  {!score?.proof.length && <p>{score ? 'No public page answers this.' : 'Not checked yet.'}</p>}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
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
      <button type="button" className="quiet" onClick={start} disabled={state === 'reading'}>
        {state === 'reading' ? 'Reading the saved pages' : done ? 'Check again' : 'Check'}
      </button>
      {state === 'failed' && <span>The free AI limit is reached. Try again in a minute.</span>}
    </>
  );
}

interface OwnProps {
  rows: Row[];
  own: Own[];
  ready: Metric[];
  add: (metric: Metric) => void;
  remove: (name: string) => void;
  measure: (metric: Metric, row: Row) => Promise<void>;
}

function OwnMetrics({ rows, own, ready, add, remove, measure }: OwnProps) {
  const [name, setName] = useState('');
  const [means, setMeans] = useState('');
  function submit(event: FormEvent) {
    event.preventDefault();
    if (own.some((metric) => metric.name.toLowerCase() === name.trim().toLowerCase())) return;
    add({ name: name.trim(), means: means.trim() });
    setName('');
    setMeans('');
  }
  return (
    <section className="part add">
      <header>
        <h2 className="title">Add your own metric</h2>
        <p className="small">
          An AI searches the saved pages for exact sentences, and code checks each one. Fixed rules give the points: direct
          proof 10, supporting proof 6, a hint 3, proof against it 0.
        </p>
        <p className="small">Your metrics stay in this browser. They never change a verdict.</p>
      </header>
      <div>
        {own.map((metric) => (
          <section key={metric.name} className="own" aria-label={metric.name}>
            <header>
              <h3>{metric.name}</h3>
              <button type="button" className="quiet" onClick={() => remove(metric.name)}>
                Remove
              </button>
            </header>
            <ul>
              {rows.map((row) => (
                <li key={row.id}>
                  <button type="button" className="plain" onClick={() => { location.hash = `company-${row.id}`; }}>
                    {row.name}
                  </button>
                  {metric.scores[row.id] ? (
                    <Points score={metric.scores[row.id]} />
                  ) : (
                    <Measure run={() => measure(metric, row)} done={false} />
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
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
            <div className="ideas" role="group" aria-label="Ready-made metrics">
              {ready.map((metric) => (
                <button type="button" key={metric.name} title={metric.means} onClick={() => add(metric)}>
                  {metric.name}
                </button>
              ))}
            </div>
          )}
        </form>
      </div>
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
