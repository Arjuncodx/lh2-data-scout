export type Pen = 'for' | 'open' | 'against' | 'none';

export interface Company {
  id: number;
  name: string;
  domain: string | null;
  status: string;
  verdict: string | null;
  evidence_score: number | null;
  what_they_have: string;
  recommendation: string;
  follow_up_question: string;
  lh2_priority: Match['priority'] | null;
  badge: Badge | null;
}

export interface Badge {
  name: string;
  means: string;
  quote: string;
  place: string;
  link: string;
}

export interface Fact {
  number: number;
  direction: 'for' | 'against';
  claim: string;
  quote: string;
  kind_name: string;
  strength_name: string;
  asset_name: string;
  site: string;
  date: string;
  link: string;
  before: string;
  after: string;
  was: string;
  counted?: boolean;
  struck: string;
}

export interface Question {
  key: string;
  name: string;
  mark: Pen;
  answer: string;
  points: number;
  weight: number;
  filled: number;
  sides: ['for' | 'against', Fact[]][];
  is_gap: boolean;
}

export interface Match {
  priority: 'HIGH' | 'MEDIUM' | 'LOW' | 'UNKNOWN';
  is_used: boolean;
  field: string;
  criteria: {
    key: string;
    name: string;
    basis: string;
    quote: string;
    url: string;
    answer: 'yes' | 'no' | 'unknown';
    facts: number[];
  }[];
  example: { name: string; what: string; quote: string; url: string } | null;
  why_similar: string;
}

export interface Dossier {
  verdict: { word: string; mark: Pen; means: string };
  is_pass: boolean;
  score: number;
  checked: string;
  note: string;
  asset: string | null;
  corrected: string;
  unconfirmed: string[];
  revised: boolean;
  judgment: {
    what_they_have?: string;
    who_can_license_it: string;
    recommendation: string;
    follow_up_question: string;
    reasons: { text: string; facts: number[] }[];
    ai_training: { answer: string; facts: number[] };
    would_change_my_mind: string[];
    data_assets: { name: string; owner: string; facts: number[] }[];
    environment?: { answer: string; reason: string; facts: number[] };
  };
  training: [Pen, string];
  owners: Record<string, string>;
  questions: Question[];
  lh2: Match | null;
  environment_facts: Fact[];
  struck: Fact[];
  dropped: { reason: string; quote: string }[];
  extracted: number;
  used: number;
  sources: { kind_name: string; url: string; status: string; status_name: string; detail: string; when: string }[];
  read: number;
  models: { judge: string; challenger?: string; reader?: string };
  has_picture: boolean;
  brief: string;
}

export interface Place {
  value: string;
  quote: string;
  url: string;
}

export interface Rule {
  key: string;
  law: string;
  place: string;
  effect: 'stop' | 'contract' | 'check';
  meaning: string;
  ask: string;
  link: string;
  because: string[];
}

export interface Laws {
  places: { company: Place | null; people: Place[]; kinds: Place[] };
  summary: string;
  buyers: Record<string, string>;
  rules: Record<string, Rule[]>;
  read_on: string;
}

export interface Reply {
  kind: 'insights' | 'answer' | 'busy' | 'not ready';
  company: Company | null;
  sentences?: { text: string; quote: string; ours: boolean; place: string; link: string }[];
  next_questions?: string[];
  laws?: { goes_to: string; rules: Rule[] };
}

export interface Proof {
  quote: string;
  says: string;
  link: string;
  place: string;
  direction: 'for' | 'against';
  strength: string;
}

export interface Score {
  score: number | null;
  mark: Pen;
  answer: string;
  proof: Proof[];
}

export interface Metric {
  name: string;
  means: string;
}

export interface Suggestion {
  name: string;
  domain: string;
  why: string;
  sentence: string;
  checked: boolean;
  known: number | null;
}

export interface Example {
  company: Company;
  fact: Pick<Fact, 'quote' | 'before' | 'after' | 'link' | 'site' | 'kind_name' | 'claim'>;
  read: number;
  extracted: number;
  dropped: number;
  struck: number;
  used: number;
  models: Dossier['models'];
  score: number;
}

export interface HomeData {
  page: 'home';
  companies: Company[];
  example: Example | null;
  message: string | null;
  last_run: string;
}
export interface CompanyData {
  page: 'company';
  company: Company;
  dossier: Dossier | null;
  laws: Laws | null;
  working: boolean;
}
export interface AskData {
  page: 'ask';
  companies: Company[];
  company: Company | null;
  first_questions: string[];
  longest: number;
  buyers: Record<string, string>;
}
export interface ScoresData {
  page: 'scores';
  companies: (Company & { scores: Record<string, Score> })[];
  waiting: { id: number; name: string }[];
  metrics: Record<string, Metric>;
  ready: Metric[];
}
export interface FindData {
  page: 'find';
  longest: number;
}
export type PageData = HomeData | CompanyData | AskData | ScoresData | FindData;
