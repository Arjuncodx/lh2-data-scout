import '@fontsource-variable/newsreader/opsz.css';
import '@fontsource-variable/schibsted-grotesk/index.css';
import './style.css';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { Ask } from './Ask';
import { CompanyPage } from './CompanyPage';
import { Find } from './Find';
import { Home } from './Home';
import { Scores } from './Scores';
import type { PageData } from './types';

function Page({ data }: { data: PageData }) {
  switch (data.page) {
    case 'home':
      return <Home data={data} />;
    case 'company':
      return <CompanyPage data={data} />;
    case 'scores':
      return <Scores data={data} />;
    case 'ask':
      return <Ask data={data} />;
    case 'find':
      return <Find longest={data.longest} />;
  }
}

const data: PageData = JSON.parse(document.getElementById('data')!.textContent!);
// At once, so that the page is complete when the browser animates from the page before.
flushSync(() => createRoot(document.getElementById('root')!).render(<Page data={data} />));
if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
