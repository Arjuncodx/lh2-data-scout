import { useState } from 'react';
import { Chat } from './Chat';
import { Footer, Header, ORDER } from './shared';
import type { AskData } from './types';

export function Ask({ data }: { data: AskData }) {
  const [first] = useState(() => {
    const question = sessionStorage.getItem('question') ?? '';
    sessionStorage.removeItem('question');
    return question;
  });
  const folders = data.companies
    .filter((company) => company.what_they_have)
    .toSorted((a, b) => ORDER.indexOf(a.verdict!) - ORDER.indexOf(b.verdict!))
    .slice(0, 12);
  const start = data.company
    ? data.first_questions
    : [
        'Which company should we contact first, and why?',
        'Compare Tempus and Komodo Health',
        'Which laws matter if a US company sends health data to India?',
      ];
  return (
    <>
      <Header current="/ask" />
      <main id="main" className="talk">
        <h1>{data.company ? `Ask about ${data.company.name}` : 'Ask the evidence'}</h1>
        <p className="lead">
          Ask anything about the companies, their data, the laws or the next step. Small numbers lead to the source of a
          fact. What our research does not cover is marked as general knowledge.
        </p>
        <Chat company={data.company} buyers={data.buyers} start={start} first={first} folders={data.company ? [] : folders} />
      </main>
      <Footer />
    </>
  );
}
