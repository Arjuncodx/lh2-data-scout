import { type CSSProperties, type ReactNode, useId, useState } from 'react';
import { flushSync } from 'react-dom';
import type { Badge, Pen as Side } from './types';

export const VERDICTS: Record<string, { word: string; look: string; means: string }> = {
  PURSUE: { word: 'Pursue', look: 'pursue', means: 'Worth a first conversation now' },
  EXPLORE: { word: 'Explore', look: 'explore', means: 'Valuable data, but a key answer is open' },
  PASS: { word: 'Pass', look: 'pass', means: 'A verified fact blocks a deal' },
  'INSUFFICIENT EVIDENCE': {
    word: 'Not enough evidence',
    look: 'unsure',
    means: 'Public pages do not show what data it has',
  },
};
export const ORDER = Object.keys(VERDICTS);
export const lookOf = (verdict: string | null) => (verdict ? VERDICTS[verdict].look : 'unsure');

const LINKS = [
  ['/', 'Companies'],
  ['/scores', 'Scorecard'],
  ['/ask', 'Ask'],
  ['/find', 'Find companies'],
];

export function Header({ current, over = false }: { current: string; over?: boolean }) {
  return (
    <header className={over ? 'masthead over' : 'masthead'}>
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <a className="name" href="/">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M3 5h18M3 10h18M3 20h18" stroke="currentColor" strokeWidth="1.6" />
          <path d="M3 15h18" stroke={over ? '#ffcb7a' : '#f0a83a'} strokeWidth="3.4" />
        </svg>
        LH2 Data Scout
      </a>
      <nav aria-label="Main">
        {LINKS.map(([href, word]) => (
          <a key={href} href={href} aria-current={href === current ? 'page' : undefined}>
            {word}
          </a>
        ))}
      </nav>
    </header>
  );
}

export function Footer() {
  return (
    <footer className="foot">
      <div className="top">
        <p className="say">Read the sentence before you act on the verdict.</p>
        <nav aria-label="More">
          {LINKS.map(([href, word]) => (
            <a key={href} href={href}>
              {word}
            </a>
          ))}
          <a href="https://github.com/Arjuncodx/lh2-data-scout">Source code</a>
          <a href="/api/companies">Data for programs</a>
          <a href="/api/runs">Runs of the agent</a>
        </nav>
      </div>
      <p className="bottom">Verdicts come from public pages. They are not legal advice.</p>
    </footer>
  );
}

export function Pen({ mark, children }: { mark: Side; children: ReactNode }) {
  return <mark className={mark}>{children}</mark>;
}

/** A verdict or an answer: a coloured dot and the word. */
export function Tag({ look, children }: { look: string; children: ReactNode }) {
  return <span className={`tag ${look}`}>{children}</span>;
}

/** A company that already gave data to others. A click shows the sentence that proves it. */
export function Shared({ badge }: { badge: Badge }) {
  const id = useId();
  return (
    <>
      <button type="button" className="shared" popoverTarget={id}>
        {badge.name}
      </button>
      <div id={id} popover="auto" className="shared-proof" role="dialog" aria-label={badge.name}>
        <h3>{badge.name}</h3>
        <blockquote>
          <Pen mark="for">{badge.quote}</Pen>
        </blockquote>
        <p className="small">
          {badge.place}: <Outside href={badge.link}>open the page</Outside>
        </p>
        <p>{badge.means}</p>
        <button type="button" className="quiet" popoverTarget={id} popoverTargetAction="hide">
          Close
        </button>
      </div>
    </>
  );
}

export function Meter({ at, look }: { at: number; look: string }) {
  return <span className={`meter ${look}`} style={{ '--at': at } as CSSProperties} aria-hidden="true" />;
}

export function Outside({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow">
      {children}
    </a>
  );
}

export function Copy({ text, children }: { text: string; children: string }) {
  const [word, setWord] = useState('');
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setWord('Copied');
    } catch {
      setWord('Copying is blocked here');
    }
    setTimeout(() => setWord(''), 1600);
  }
  return (
    <button type="button" className="quiet" onClick={copy}>
      {word || children}
    </button>
  );
}

/** The rows that stay move to their new place, so it is clear what a filter took away. */
export function withMotion(change: () => void) {
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (calm || !document.startViewTransition) return change();
  const page = document.documentElement;
  page.classList.add('swapping');
  document.startViewTransition(() => flushSync(change)).finished.finally(() => page.classList.remove('swapping'));
}

export async function post<T>(url: string, body: object): Promise<T> {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
