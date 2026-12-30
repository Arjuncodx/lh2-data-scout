import { type FormEvent, useEffect, useRef, useState } from 'react';
import { Copy, Footer, Header, Outside, Pen, post } from './shared';
import type { Suggestion } from './types';

const EXAMPLES = [
  'Radiology scans with written reports, from clinics in India',
  'Recorded customer calls in Spanish',
  'Videos of robots or machines at work in a factory',
];

export function Find({ longest }: { longest: number }) {
  const [need, setNeed] = useState('');
  const [state, setState] = useState<'' | 'looking' | 'failed'>('');
  const [found, setFound] = useState<{ companies: Suggestion[]; left_out: number }>();
  const [picked, setPicked] = useState<string[]>([]);

  async function find(wanted: string) {
    setNeed(wanted);
    setState('looking');
    setFound(undefined);
    try {
      const answer = await post<{ companies: Suggestion[]; left_out: number }>('/api/find', { need: wanted });
      setFound(answer);
      setPicked(answer.companies.filter((company) => company.sentence && !company.known).map(({ domain }) => domain));
      setState('');
    } catch {
      setState('failed');
    }
  }

  // The first page can send its text here.
  const asked = useRef(false);
  useEffect(() => {
    const wanted = sessionStorage.getItem('need');
    if (!wanted || asked.current) return;
    asked.current = true;
    sessionStorage.removeItem('need');
    find(wanted.slice(0, longest));
  });

  const rows = found?.companies.filter(({ domain }) => picked.includes(domain)) ?? [];
  return (
    <>
      <Header current="/find" />
      <main id="main" className="talk">
        <h1>What data do you need?</h1>
        <p className="lead">
          Describe it, with a country or a language if that matters. You get companies that may own it, and the agent then
          researches the ones you pick.
        </p>
        <form
          className="field"
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            find(need);
          }}
        >
          <label className="hidden" htmlFor="need">
            The data you need
          </label>
          <input
            id="need"
            value={need}
            onChange={(event) => setNeed(event.target.value)}
            minLength={3}
            maxLength={longest}
            placeholder={EXAMPLES[0]}
            autoComplete="off"
            required
          />
          <button disabled={state === 'looking'}>Find</button>
        </form>
        {!found && !state && (
          <div className="ideas examples">
            {EXAMPLES.map((example) => (
              <button type="button" key={example} onClick={() => find(example)}>
                {example}
              </button>
            ))}
          </div>
        )}
        <div aria-live="polite">
          {state === 'looking' && <p className="reading wait">Choosing companies and opening each website</p>}
          {state === 'failed' && <p className="wait">The free AI limit is reached. Try again in a minute.</p>}
          {found && (
            <>
              <ul className="found">
                {found.companies.map((company) => (
                  <li key={company.domain}>
                    <label>
                      <input
                        type="checkbox"
                        checked={picked.includes(company.domain)}
                        disabled={Boolean(company.known)}
                        onChange={() =>
                          setPicked((all) =>
                            all.includes(company.domain)
                              ? all.filter((domain) => domain !== company.domain)
                              : [...all, company.domain],
                          )
                        }
                      />
                      <span>{company.name}</span>
                    </label>
                    <div>
                      <p>{company.why}</p>
                      {company.sentence ? (
                        <blockquote>
                          <Pen mark="for">{company.sentence}</Pen>
                        </blockquote>
                      ) : (
                        company.checked && <p>Its home page does not confirm this.</p>
                      )}
                      <p className="small">
                        {company.checked ? 'From ' : 'The website refuses bots, so nobody checked it: '}
                        <Outside href={`https://${company.domain}`}>{company.domain}</Outside>
                        {company.known && (
                          <>
                            {'. '}
                            <a href={`/company/${company.known}`}>Already in the Sheet</a>
                          </>
                        )}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
              {!found.companies.length && <p className="wait">No website could be confirmed. Describe it differently.</p>}
              {rows.length > 0 && (
                <div className="take">
                  <Copy text={rows.map(({ name, domain }) => `${name}\t${domain}`).join('\n')}>
                    {`Copy ${rows.length} for the Sheet`}
                  </Copy>
                  <p className="small">
                    Paste them under the last row, in the Company column. The website lands in the next column, and the
                    agent starts by itself.
                  </p>
                </div>
              )}
              <p className="small">
                The names come from the memory of an AI, so they are ideas and not findings. Only a marked sentence was found on the company’s own page.
                {found.left_out > 0 &&
                  ` ${found.left_out} more ${found.left_out > 1 ? 'were' : 'was'} left out, because the website did not open or did not name the company.`}
              </p>
            </>
          )}
        </div>
      </main>
      <Footer />
    </>
  );
}
