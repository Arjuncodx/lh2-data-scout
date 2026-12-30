import { type ReactNode, useState } from 'react';
import type { Pen } from './types';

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

export function Header({ current }: { current: string }) {
  const links = [
    ['/', 'Companies'],
    ['/scores', 'Scorecard'],
    ['/ask', 'Ask'],
    ['/find', 'Find companies'],
  ];
  return (
    <header className="masthead">
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <a className="name" href="/">
        LH2 Data Scout
      </a>
      <nav aria-label="Main">
        {links.map(([href, word]) => (
          <a key={href} href={href} aria-current={href === current ? 'page' : undefined}>
            {word}
          </a>
        ))}
        <a href="https://github.com/Arjuncodx/lh2-data-scout">Source code</a>
      </nav>
    </header>
  );
}

export function Footer() {
  return (
    <footer className="foot">
      <p>Verdicts come from public pages and are not legal advice. Read the quote before you act on it.</p>
      <p>
        Data for programs: <a href="/api/companies">companies</a>, <a href="/api/runs">runs</a>
      </p>
    </footer>
  );
}

export function Pen({ mark, children }: { mark: Pen; children: ReactNode }) {
  return <mark className={mark}>{children}</mark>;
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

export async function post<T>(url: string, body: object): Promise<T> {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

/** Ten steps, like the marks on a ruler. */
export function Steps({ score, mark }: { score: number | null; mark: Pen }) {
  return (
    <span className="steps" aria-hidden="true">
      {Array.from({ length: 10 }, (_, step) => (
        <i key={step} className={score !== null && step < score ? mark : ''} />
      ))}
    </span>
  );
}
