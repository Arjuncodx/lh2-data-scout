import { useState } from 'react';
import { Copy, Outside, Tag, post } from './shared';
import type { Laws, Rule } from './types';

const EFFECTS = {
  stop: { look: 'pass', word: 'Forbidden' },
  contract: { look: 'explore', word: 'Needs a promise in the contract' },
  check: { look: 'pursue', word: 'Check before you sign' },
};

export function LawCheck({ company, name, saved }: { company: number; name: string; saved: Laws | null }) {
  const [laws, setLaws] = useState(saved);
  const [state, setState] = useState<'' | 'reading' | 'failed'>('');
  const [buyer, setBuyer] = useState('IN');

  async function check() {
    setState('reading');
    try {
      setLaws(await post<Laws>(`/api/companies/${company}/laws`, {}));
      setState('');
    } catch {
      setState('failed');
    }
  }

  return (
    <section id="laws" className="part">
      <header>
        <h2 className="title">Which data laws matter?</h2>
      </header>
      {laws ? (
        <div>
          <p className="mid summary">{laws.summary}</p>
          <fieldset className="buyers">
            <legend>Where will the data go?</legend>
            {Object.entries(laws.buyers).map(([code, country]) => (
              <label key={code}>
                <input
                  type="radio"
                  name="buyer"
                  value={code}
                  checked={buyer === code}
                  onChange={() => setBuyer(code)}
                />
                <span>{country}</span>
              </label>
            ))}
          </fieldset>
          <Rules rules={laws.rules[buyer]} laws={laws} name={name} country={laws.buyers[buyer]} />
          <p className="small">
            A list for your lawyer, not legal advice. An AI only finds the countries and kinds of data, each with a quote.
            The laws are written by hand from their official texts, read on {laws.read_on}. They never change the verdict.
          </p>
        </div>
      ) : (
        <div>
          <p className="mid summary">
            The rules depend on where {name} is, where the people in its data live, and where the data goes.
          </p>
          <button type="button" onClick={check} disabled={state === 'reading'}>
            {state === 'reading' ? 'Reading the saved pages' : 'Check the data laws'}
          </button>
          {state === 'failed' && <p>The free AI limit is reached. Try again in a minute.</p>}
        </div>
      )}
    </section>
  );
}

function Rules({ rules, laws, name, country }: { rules: Rule[]; laws: Laws; name: string; country: string }) {
  const { company, people } = laws.places;
  const unknown = !company && !people.length;
  const points = rules.map((rule) => `${rule.law}\n${rule.ask}`).join('\n\n');
  return (
    <>
      {unknown && (
        <p className="notice">
          First ask {name} where it is based and where the people in its data live. Without that, this list is not
          complete.
        </p>
      )}
      {!rules.length && !unknown && <p>No law on our list applies to a buyer in this place.</p>}
      <RuleList rules={rules} key={country} />
      {rules.length > 0 && <Copy text={`${name}, data goes to ${country}\n\n${points}`}>Copy the negotiation points</Copy>}
    </>
  );
}

export function RuleList({ rules }: { rules: Rule[] }) {
  return (
      <ul className="laws">
        {rules.map((rule) => (
          <li key={rule.key}>
            <Tag look={EFFECTS[rule.effect].look}>{EFFECTS[rule.effect].word}</Tag>
            <div>
              <h3>{rule.law}</h3>
              <p>{rule.meaning}</p>
              {rule.because.length > 0 && (
                <details>
                  <summary>Why we think it applies</summary>
                  {rule.because.map((quote) => (
                    <blockquote key={quote}>{quote}</blockquote>
                  ))}
                </details>
              )}
              {rule.link && <Outside href={rule.link}>Read the law</Outside>}
            </div>
            <div className="todo">
              <h4>In the negotiation</h4>
              <p>{rule.ask}</p>
            </div>
          </li>
        ))}
      </ul>
  );
}
