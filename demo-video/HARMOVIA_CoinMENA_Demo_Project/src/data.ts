// The real run the video shows. Written by scripts/extract_data.py from the captured pipeline run.
import market from '../../assets/data/market.json';

export type Ticker = { sym: string; name: string; price: number; chg24: number };
export const DATA = market as unknown as {
  captured_at: string;
  week: [string, string];
  run_id: string;
  btc_closes: number[];
  eth_closes: number[];
  tickers: Ticker[];
  global: { mcap: number; vol24: number; btc_dom: number };
  fear_greed: { value: number; classification: string };
  sources: string[];
  texts: { headline: string; takeaways: string[] };
  steps: { agent: string; title: string; status: string; ms: number; outputs: string[] }[];
  verification: { name: string; status: string; detail: string }[];
  packages: Record<string, { package_id: string; hash: string }>;
  package_steps: { package: string; package_id: string; hash: string; destinations: string[]; claims: number }[];
  designer_files: { file: string; sha256: string; bytes: number; size: string }[];
  decisions: number;
  deliveries: string[];
  audit_intact: boolean;
  audit_events: number;
  total_ms: number;
  autopilot: { run_id: string; mode: string; gate_outputs: string[]; policy_approvals: number; decisions: number; deliveries: string[]; audit_intact: boolean };
};

export const fmtPrice = (p: number) =>
  p >= 1 ? '$' + p.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '$' + p.toFixed(4);
export const fmtPct = (v: number) => (v > 0 ? '+' : '') + v.toFixed(2) + '%';
export const fmtBig = (v: number) => (v >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : '$' + (v / 1e9).toFixed(2) + 'B');

export const step = (agent: string) => DATA.steps.find((s) => s.agent === agent)!;
export const verifyStats = () => {
  const pass = DATA.verification.filter((c) => c.status === 'pass').length;
  const fail = DATA.verification.filter((c) => c.status === 'fail').length;
  const apart = DATA.verification
    .map((c) => /([\d.]+)% apart/.exec(c.detail))
    .filter(Boolean)
    .map((m) => parseFloat(m![1]));
  return { pass, fail, maxApart: Math.max(...apart), priceChecks: apart.length };
};
export const runSeconds = () => (DATA.total_ms / 1000).toFixed(1);
