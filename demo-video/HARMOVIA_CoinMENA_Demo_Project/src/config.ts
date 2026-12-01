// Central configuration: colours, typography, timing and audio cues. Change the film here.
import voTiming from './generated/voTiming.json';

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const sec = (s: number) => Math.round(s * FPS);

export const COLORS = {
  bg: '#040A17', // deep navy
  bg2: '#081326',
  panel: '#0C1730',
  panel2: '#10203F',
  line: '#1B2C4D',
  lineSoft: 'rgba(120,160,220,0.10)',
  blue: '#2F6BFF', // dark-blue accent
  blueSoft: '#7FA6FF',
  teal: '#36D1B0', // HARMOVIA teal (same primary as the CoinMENA demo profile)
  tealDim: 'rgba(54,209,176,0.16)',
  white: '#F3F6FC',
  text: '#DCE4F2',
  muted: '#8494B4',
  faint: '#4D5C7C',
  pos: '#2FCB7A',
  neg: '#F0596B',
  amber: '#F4B740',
};

export const FONTS = {
  sans: '"Inter", system-ui, sans-serif',
  mono: '"JetBrains Mono", ui-monospace, monospace',
};

export const TYPE = {
  kicker: { fontFamily: FONTS.mono, fontSize: 20, letterSpacing: '0.22em', fontWeight: 500 },
  headline: { fontFamily: FONTS.sans, fontSize: 72, fontWeight: 700, letterSpacing: '-0.015em', lineHeight: 1.04 },
  title: { fontFamily: FONTS.sans, fontSize: 40, fontWeight: 600, letterSpacing: '-0.01em', lineHeight: 1.15 },
  body: { fontFamily: FONTS.sans, fontSize: 26, fontWeight: 400, lineHeight: 1.45 },
  small: { fontFamily: FONTS.sans, fontSize: 18, fontWeight: 400, lineHeight: 1.4 },
};

// Premium easing: fast start, long soft landing.
export const EASE = [0.16, 1, 0.3, 1] as const;

// Scenes (seconds). Boundaries follow the narration (narration/script.json).
export const SCENES = [
  { id: 'Scene01Hook', label: 'The hook', start: 0, end: 7.2 },
  { id: 'Scene02Monitoring', label: 'Intelligent monitoring', start: 7.2, end: 17.6 },
  { id: 'Scene03Agents', label: 'Multi-agent intelligence', start: 17.6, end: 30.6 },
  { id: 'Scene04Deliverables', label: 'From data to deliverables', start: 30.6, end: 45.2 },
  { id: 'Scene05Publication', label: 'From creation to publication', start: 45.2, end: 62.4 },
  { id: 'Scene06Close', label: 'The business opportunity', start: 62.4, end: 75 },
] as const;

export const TOTAL_FRAMES = sec(75);
export const TRANSITION = 14; // frames of cross-fade between scenes

export const VO = voTiming as { id: string; scene: string; start: number; duration: number; text: string }[];

// Sound effects on the global timeline (seconds).
export const SFX: { file: string; at: number; volume: number }[] = [
  { file: 'whoosh', at: 6.75, volume: 0.45 },
  { file: 'whoosh', at: 17.2, volume: 0.35 },
  { file: 'whoosh', at: 30.2, volume: 0.35 },
  { file: 'whoosh', at: 44.8, volume: 0.4 },
  { file: 'whoosh', at: 62.0, volume: 0.35 },
  // scene 2: data packets arriving
  ...[8.6, 9.3, 10.1, 10.9, 11.6].map((at) => ({ file: 'tick', at, volume: 0.35 })),
  // scene 3: agents activating (one per stage)
  ...Array.from({ length: 10 }, (_, i) => ({ file: 'pop', at: 19.2 + i * 0.95, volume: 0.22 })),
  // scene 4: pages landing
  { file: 'click', at: 31.0, volume: 0.3 },
  { file: 'click', at: 36.4, volume: 0.3 },
  { file: 'click', at: 41.1, volume: 0.3 },
  // scene 5: stages complete, approval, deliveries
  { file: 'confirm', at: 46.4, volume: 0.45 },
  { file: 'confirm', at: 49.0, volume: 0.45 },
  { file: 'confirm', at: 51.6, volume: 0.45 },
  { file: 'click', at: 54.27, volume: 0.5 },
  { file: 'confirm', at: 54.35, volume: 0.55 },
  ...Array.from({ length: 11 }, (_, i) => ({ file: 'tick', at: 56.4 + i * 0.16, volume: 0.3 })),
  { file: 'confirm', at: 58.4, volume: 0.6 },
  // closing logo
  { file: 'impact', at: 69.2, volume: 0.7 },
];

// Music level: full between lines, ducked under the narration.
export const MUSIC = { full: 0.62, ducked: 0.26 };

// Proposal details for the closing card.
export const CLOSING = {
  brand: 'HARMOVIA',
  brandSuffix: 'AI',
  tagline: 'AUTONOMOUS FINANCIAL INTELLIGENCE',
  offer: 'Experience 30 Days of Autonomous Operations.',
  offerSub: 'A complimentary pilot proposal for CoinMENA.',
  preparedBy: 'Pooya Badri',
  role: 'Developer of HARMOVIA AI',
  email: 'pooyabadrii@gmail.com',
};
