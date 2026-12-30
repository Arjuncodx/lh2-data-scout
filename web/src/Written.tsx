import type { ReactNode } from 'react';
import type { Reply } from './types';

type Proof = NonNullable<Reply['proof']>;

/** Draws the simple Markdown of an answer: paragraphs, headings, lists, tables, bold words and source numbers. */
export function Written({ text, proof = [] }: { text: string; proof?: Proof }) {
  const blocks: ReactNode[] = [];
  const lines = text.split('\n').map((line) => line.trim());
  for (let at = 0; at < lines.length; ) {
    const line = lines[at];
    const take = (fits: RegExp) => {
      const from = at;
      while (at < lines.length && fits.test(lines[at])) at++;
      return lines.slice(from, at);
    };
    const key = at;
    if (!line || /^([-*_]\s*){3,}$/.test(line)) at++;
    else if (/^\|/.test(line)) blocks.push(<Table key={key} lines={take(/^\|/)} proof={proof} />);
    else if (/^[-*•]\s/.test(line))
      blocks.push(
        <ul key={key}>
          {take(/^[-*•]\s/).map((item, number) => (
            <li key={number}>{inline(item.replace(/^[-*•]\s+/, ''), proof)}</li>
          ))}
        </ul>,
      );
    else if (/^\d+[.)]\s/.test(line))
      blocks.push(
        <ol key={key} start={Number.parseInt(line)}>
          {take(/^\d+[.)]\s/).map((item, number) => (
            <li key={number}>{inline(item.replace(/^\d+[.)]\s+/, ''), proof)}</li>
          ))}
        </ol>,
      );
    else {
      at++;
      const heading = /^#{1,6}\s/.test(line);
      blocks.push(
        heading ? <h4 key={key}>{inline(line.replace(/^#+\s+/, ''), proof)}</h4> : <p key={key}>{inline(line, proof)}</p>,
      );
    }
  }
  return <div className="written">{blocks}</div>;
}

function Table({ lines, proof }: { lines: string[]; proof: Proof }) {
  const [head, ...rows] = lines
    .filter((line) => !/^\|[\s:|-]+$/.test(line))
    .map((line) => line.replace(/^\||\|$/g, '').split('|'));
  return (
    <div className="grid" tabIndex={0} role="region" aria-label="Table, scroll sideways if it is wide">
      <table>
        <thead>
          <tr>
            {head.map((cell, number) => (
              <th key={number}>{inline(cell.trim(), proof)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, line) => (
            <tr key={line}>
              {row.map((cell, number) => (
                <td key={number}>{inline(cell.trim(), proof)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Bold words and source numbers. Everything else stays plain text, so an answer can never add HTML. */
function inline(text: string, proof: Proof): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\[\d+\])/).map((part, key) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={key}>{part.slice(2, -2)}</strong>;
    const source = /^\[\d+\]$/.test(part) ? proof[Number(part.slice(1, -1)) - 1] : undefined;
    if (!source) return part.replace(/<br\s*\/?>/gi, ', ');
    return (
      <a key={key} className="cite" href={source.link} target="_blank" rel="noreferrer" title={source.quote || source.place}>
        <span className="hidden">Source </span>
        {part.slice(1, -1)}
      </a>
    );
  });
}
