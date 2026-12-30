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
        'Who could license medical data?',
        'Which laws matter if a US company sends health data to India?',
      ];
  return (
    <>
      <Header current="/ask" />
      <main id="main" className="talk">
        <h1>{data.company ? `Ask about ${data.company.name}` : 'Ask the evidence'}</h1>
        <p className="lead">
          Type a company name to see what we found, then keep asking. Every sentence comes with the quote it rests on. If
          the saved pages do not say it, the chat says so.
        </p>
        <Chat company={data.company} buyers={data.buyers} start={start} first={first} folders={data.company ? [] : folders} />
      </main>
      <Footer />
    </>
  );
}
