import { type FormEvent, useEffect, useRef, useState } from 'react';
import { RuleList } from './LawCheck';
import { Written } from './Written';
import { Outside, Tag, VERDICTS, lookOf, post } from './shared';
import type { Company, Reply } from './types';

interface Turn {
  question: string;
  reply?: Reply;
  failed?: boolean;
}

interface Props {
  company: Company | null;
  buyers: Record<string, string>;
  start: string[];
  first?: string;
  folders?: Company[];
}

export function Chat({ company, buyers, start, first = '', folders = [] }: Props) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [about, setAbout] = useState(company);
  const [buyer, setBuyer] = useState('IN');
  const [text, setText] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const asked = useRef(false);
  const last = turns.at(-1);
  const busy = Boolean(last && !last.reply && !last.failed);

  async function ask(question: string) {
    if (busy || !question.trim()) return;
    const earlier = turns
      .filter((turn) => turn.reply?.kind === 'answer')
      .slice(-4)
      .map(({ question, reply }) => ({ question, answer: [reply?.text, reply?.general].filter(Boolean).join('\n') }));
    setText('');
    setTurns((all) => [...all, { question }]);
    const finish = (part: Partial<Turn>) =>
      setTurns((all) => all.map((turn, number) => (number === all.length - 1 ? { ...turn, ...part } : turn)));
    try {
      const reply = await post<Reply>('/api/ask', { question, company: about?.id ?? null, buyer, earlier });
      if (reply.company) setAbout(reply.company);
      finish({ reply });
    } catch {
      finish({ failed: true });
    }
  }

  useEffect(() => {
    if (first && !asked.current) {
      asked.current = true; // React runs effects twice while developing.
      ask(first);
    }
  });
  useEffect(() => {
    if (turns.length) end.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [turns]);

  const ideas = last?.reply?.next_questions ?? (turns.length ? [] : start);
  return (
    <div className="chat">
      <ol className="turns" aria-live="polite">
        {turns.map((turn, number) => (
          <li key={number}>
            <p className="asked">{turn.question}</p>
            {turn.reply ? (
              <Answer reply={turn.reply} />
            ) : (
              <p className={turn.failed ? '' : 'reading'}>
                {turn.failed
                  ? 'No answer came back. Check your connection and ask again.'
                  : 'Reading the research and writing an answer'}
              </p>
            )}
          </li>
        ))}
      </ol>
      {folders.length > 0 && !turns.length && (
        <div className="shelf">
          {folders.map((folder) => (
            <button type="button" key={folder.id} onClick={() => ask(folder.name)}>
              {folder.name}
              <Tag look={lookOf(folder.verdict)}>{VERDICTS[folder.verdict!].word}</Tag>
            </button>
          ))}
        </div>
      )}
      {ideas.length > 0 && !busy && (
        <div className="ideas">
          {ideas.map((idea) => (
            <button type="button" key={idea} onClick={() => ask(idea)}>
              {idea}
            </button>
          ))}
        </div>
      )}
      <div ref={end} className="newest" />
      <form
        className="composer"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          ask(text);
        }}
      >
        <div className="field">
          <label className="hidden" htmlFor="chat-question">
            Your question
          </label>
          <input
            id="chat-question"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={about ? `Ask about ${about.name}, or anything else` : 'Ask anything'}
            maxLength={1000}
            autoComplete="off"
            required
          />
          <button disabled={busy}>Ask</button>
        </div>
        <p className="settings">
          {about && !company && (
            <span>
              About {about.name}.{' '}
              <button type="button" className="quiet" onClick={() => setAbout(null)}>
                Ask about all companies
              </button>
            </span>
          )}
          <label>
            The data goes to{' '}
            <select value={buyer} onChange={(event) => setBuyer(event.target.value)}>
              {Object.entries(buyers).map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        </p>
      </form>
    </div>
  );
}

function Answer({ reply }: { reply: Reply }) {
  const { company, text, general, proof = [], laws } = reply;
  const link = company ? `/company/${company.id}` : '/';
  if (reply.kind === 'busy')
    return (
      <p>
        The free AI limit is reached at the moment. Try again in a minute. The <a href={link}>finished results</a> are
        always open.
      </p>
    );
  if (reply.kind === 'not ready')
    return (
      <p>
        {company?.name} is in the list, but its research is not finished ({company?.status.toLowerCase()}). Until then,
        nothing about it is proven.
      </p>
    );
  if (reply.kind === 'insights' && company) {
    const verdict = VERDICTS[company.verdict!];
    return (
      <div className="insight">
        <Tag look={verdict.look}>{verdict.word}</Tag>
        {company.what_they_have ? (
          <>
            <p>{company.what_they_have}</p>
            <p>{company.recommendation}</p>
            <p>
              <strong>Ask them:</strong> {company.follow_up_question}
            </p>
          </>
        ) : (
          <p>No sentence on a public page could be verified, so there is no advice.</p>
        )}
        <a href={link}>Open the page of {company.name}</a>
      </div>
    );
  }
  const list = laws && laws.rules.length > 0 && (
    <div className="checklist">
      <h3>If the data goes to {laws.goes_to}</h3>
      <RuleList rules={laws.rules} />
      <p className="small">A list for your lawyer, not legal advice.</p>
    </div>
  );
  return (
    <div className="said">
      {text && <Written text={text} proof={proof} />}
      {general && (
        <section className="general">
          <h3>General knowledge, not from our research</h3>
          <Written text={general} />
        </section>
      )}
      {proof.length > 0 && (
        <details className="sources">
          <summary>
            {proof.length} {proof.length === 1 ? 'source' : 'sources'}
          </summary>
          <ol>
            {proof.map((item, number) => (
              <li key={number}>
                {item.quote && (
                  <blockquote>
                    <mark className="open">{item.quote}</mark>
                  </blockquote>
                )}
                <p className="small">
                  <Outside href={item.link}>{item.place}</Outside>
                  {item.ours && ', written by us'}
                </p>
              </li>
            ))}
          </ol>
        </details>
      )}
      {list}
    </div>
  );
}
