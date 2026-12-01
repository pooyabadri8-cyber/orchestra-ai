import React from 'react';
import { AbsoluteFill, useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { DATA, runSeconds, step } from '../data';
import { Background } from '../components/Background';
import { Hud } from '../components/SceneShell';
import { Headline, Kicker } from '../components/Typography';
import { prog, reveal } from '../components/anim';

// 17.6–30.6 s. The actual agent pipeline of orchestra/demo/coinmena/pipeline.py, in its real order.
// Every line on a card comes from the captured run (state/run.json); nothing here is invented.

const num = (agent: string, re: RegExp) => (re.exec(step(agent).outputs.join(' ')) ?? ['', '?'])[1];

type Agent = { n: string; name: string; line: string; tag?: string; tagColor?: string };
const AGENTS: Agent[][] = [
  [{ n: '01', name: 'Data agent', line: '9 candle series · global market · coin markets · Fear & Greed' }],
  [{ n: '02', name: 'Verification agent', line: `${num('Verification agent', /(\d+) checks passed/)} checks passed · ${num('Verification agent', /(\d+) rejected/)} input rejected` }],
  [
    { n: '03', name: 'Market analyst', line: `${num('Market analyst', /(\d+) data points/)} sourced data points` },
    { n: '04', name: 'Technical analyst', line: `${num('Technical analyst', /(\d+) daily candles/)} candles · RSI · MACD · SMA` },
  ],
  [{ n: '05', name: 'Writer', line: `${num('Writer', /(\d+) text blocks/)} text blocks, EN + AR, numbers inserted from data` }],
  [{ n: '06', name: 'Editor', line: `Number scanner · ${num('Editor', /(\d+) with an untraced/)} untraced numbers` }],
  [{ n: '07', name: 'Compliance officer', line: `${num('Compliance officer', /against (\d+) blocked/)} blocked phrases, EN + AR · ${num('Compliance officer', /; (\d+) failed/)} failed` }],
  [{ n: '08', name: 'Designer · QC', line: `${num('Designer', /(\d+) files/)} files · automatic QC: font, overflow, exact size` }],
  [{ n: '09', name: 'Packager', line: `${num('Packager', /(\d+) packages/)} immutable packages, sealed with SHA-256` }],
  [{ n: '10', name: 'Approval gate', line: 'Autopilot policy or a person, bound to the content hash', tag: 'AUTO · HUMAN', tagColor: COLORS.amber }],
  [{ n: '11', name: 'Publisher', line: 'Delivers approved posts · retries · never sends twice', tag: 'DRY RUN', tagColor: COLORS.blueSoft }],
];

const CARD_W = 316;
const CARD_H = 176;
const GAP_X = 44;
const X0 = (1920 - (5 * CARD_W + 4 * GAP_X)) / 2;
const ROW_Y = [372, 652];
// serpentine: stages 0-4 left→right on row 1, 5-9 right→left on row 2
const pos = (i: number) => (i < 5 ? { col: i, row: 0 } : { col: 9 - i, row: 1 });
const center = (i: number) => {
  const p = pos(i);
  return { x: X0 + p.col * (CARD_W + GAP_X) + CARD_W / 2, y: ROW_Y[p.row] + CARD_H / 2 };
};
const ACT0 = 48;
const ACT_STEP = 28.5;
const actAt = (i: number) => ACT0 + i * ACT_STEP;

const Card: React.FC<{ a: Agent; x: number; y: number; h: number; stage: number; compact?: boolean }> = ({ a, x, y, h, stage, compact }) => {
  const f = useCurrentFrame();
  const on = prog(f, actAt(stage), 14);
  const accent = a.tagColor ?? COLORS.teal;
  return (
    <div
      style={{
        left: x,
        top: y,
        width: CARD_W,
        height: h,
        borderRadius: 16,
        position: 'absolute',
        padding: compact ? '12px 18px' : '18px 22px',
        background: `linear-gradient(180deg, ${COLORS.panel2} 0%, ${COLORS.panel} 100%)`,
        border: `1px solid ${on > 0.5 ? accent + 'AA' : COLORS.line}`,
        boxShadow: `0 0 ${on * 34}px ${accent}${on > 0 ? '33' : '00'}, 0 20px 40px rgba(0,0,0,0.35)`,
        display: 'flex',
        flexDirection: 'column',
        justifyContent: compact ? 'center' : 'flex-start',
        gap: compact ? 2 : 6,
        ...reveal(f, 10 + stage * 3),
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: compact ? 'nowrap' : 'wrap' }}>
        <span style={{ fontFamily: FONTS.mono, fontSize: 14, color: on > 0.5 ? accent : COLORS.faint }}>{a.n}</span>
        {!compact && <span style={{ flexBasis: '100%', height: 0 }} />}
        <span style={{ fontFamily: FONTS.sans, fontSize: compact ? 20 : 24, fontWeight: 650, color: COLORS.white, whiteSpace: 'nowrap' }}>{a.name}</span>
        <span
          style={{
            position: 'absolute',
            top: compact ? 10 : 16,
            right: 14,
            fontFamily: FONTS.mono,
            fontSize: 11,
            letterSpacing: '0.12em',
            padding: '3px 7px',
            borderRadius: 6,
            color: accent,
            background: accent + '1A',
            opacity: on,
          }}
        >
          {a.tag ?? 'DONE'}
        </span>
      </div>
      <div style={{ fontFamily: FONTS.sans, fontSize: compact ? 15 : 17.5, lineHeight: 1.35, color: on > 0.5 ? COLORS.text : COLORS.muted }}>{a.line}</div>
    </div>
  );
};

export const Scene03Agents: React.FC = () => {
  const f = useCurrentFrame();
  const pts = Array.from({ length: 10 }, (_, i) => center(i));
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${p.x},${p.y}`).join(' ');
  // where is the travelling packet?
  const tRaw = (f - ACT0) / ACT_STEP;
  const seg = Math.max(0, Math.min(8, Math.floor(tRaw)));
  const fr = Math.max(0, Math.min(1, tRaw - seg));
  const ease = fr < 0.6 ? 0 : (fr - 0.6) / 0.4; // rest at a node, then move
  const e = ease * ease * (3 - 2 * ease);
  const pk = { x: pts[seg].x + (pts[seg + 1].x - pts[seg].x) * e, y: pts[seg].y + (pts[seg + 1].y - pts[seg].y) * e };
  const showPk = f >= ACT0 && f <= actAt(9) + 6;
  // length drawn so far (straight segments)
  const segLen = (i: number) => Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
  const total = Array.from({ length: 9 }, (_, i) => segLen(i)).reduce((a, b) => a + b, 0);
  const done = f < ACT0 ? 0 : Array.from({ length: seg }, (_, i) => segLen(i)).reduce((a, b) => a + b, 0) + segLen(seg) * e;
  const dolly = 1 + prog(f, 0, 390, 'inOut') * 0.035;

  return (
    <AbsoluteFill>
      <Background glow={COLORS.blue} glowX={55} glowY={60} />
      <Hud index={3} label="Multi-agent intelligence" note={`Agent order and figures from the captured run (${DATA.run_id})`} />
      <div style={{ position: 'absolute', left: X0, top: 128 }}>
        <Kicker index="03" label="Multi-agent intelligence" at={2} />
        <div style={{ marginTop: 22 }}>
          <Headline text={'MULTIPLE SPECIALIZED AGENTS.\n*ONE* *COORDINATED* *SYSTEM.*'} at={8} stagger={3} size={56} />
        </div>
      </div>
      <AbsoluteFill style={{ transform: `scale(${dolly})` }}>
        <svg width={1920} height={1080} style={{ position: 'absolute', inset: 0 }}>
          <path d={path} fill="none" stroke={COLORS.line} strokeWidth={2} strokeDasharray="6 8" opacity={prog(f, 20, 30)} />
          <path d={path} fill="none" stroke={COLORS.teal} strokeWidth={2.5} strokeDasharray={`${done} ${total + 10}`} opacity={0.85} />
          {showPk && (
            <>
              <circle cx={pk.x} cy={pk.y} r={16} fill={COLORS.teal} opacity={0.18} />
              <circle cx={pk.x} cy={pk.y} r={7} fill={COLORS.teal} style={{ filter: `drop-shadow(0 0 10px ${COLORS.teal})` }} />
            </>
          )}
        </svg>
        {AGENTS.map((group, stage) => {
          const p = pos(stage);
          const x = X0 + p.col * (CARD_W + GAP_X);
          const y = ROW_Y[p.row];
          if (group.length === 1) return <Card key={stage} a={group[0]} x={x} y={y} h={CARD_H} stage={stage} />;
          const h = (CARD_H - 12) / 2;
          return (
            <React.Fragment key={stage}>
              <Card a={group[0]} x={x} y={y} h={h} stage={stage} compact />
              <Card a={group[1]} x={x} y={y + h + 12} h={h} stage={stage} compact />
            </React.Fragment>
          );
        })}
      </AbsoluteFill>
      <div style={{ position: 'absolute', left: X0, right: X0, top: 890, display: 'flex', gap: 56, fontFamily: FONTS.sans, fontSize: 22, color: COLORS.text, ...reveal(f, 318) }}>
        {[
          [num('Writer', /(\d+) numbers/), 'numbers in the text, every one traced to its data source'],
          [num('Compliance officer', /; (\d+) failed/), 'compliance failures in English and Arabic'],
          [`${runSeconds()} s`, 'from data to sealed packages'],
        ].map(([k, v], i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'baseline', gap: 12 }}>
            <span style={{ fontSize: 34, fontWeight: 700, color: COLORS.teal }}>{k}</span>
            <span style={{ color: COLORS.muted }}>{v}</span>
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};
