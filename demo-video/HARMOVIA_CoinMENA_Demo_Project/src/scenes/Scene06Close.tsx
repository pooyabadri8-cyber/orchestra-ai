import React from 'react';
import { AbsoluteFill, useCurrentFrame } from 'remotion';
import { CLOSING, COLORS, FONTS } from '../config';
import { Background } from '../components/Background';
import { Wordmark } from '../components/Logo';
import { Headline, Kicker } from '../components/Typography';
import { keys, prog, reveal } from '../components/anim';

// 62.4–75 s. The workforce view, the benefits, then the proposal card and logo.

const BENEFITS = [
  ['Less repetitive work', 'Data collection, checks, writing and layout run without manual steps'],
  ['More output, same team', 'Report, analysis and three visuals in English and Arabic from one run'],
  ['Faster reporting', 'From data to checked, sealed packages in seconds'],
  ['Consistent, branded, compliant', 'Every post on brand, every number traced, every claim checked'],
  ['Time for what matters', 'Your people focus on research, strategy and growth'],
];

/** Eleven agents as a slowly turning ring: the digital workforce. */
const Ring: React.FC<{ opacity: number }> = ({ opacity }) => {
  const f = useCurrentFrame();
  const n = 11;
  const r = 300;
  const rot = f * 0.18;
  return (
    <svg width={760} height={760} viewBox="-380 -380 760 760" style={{ position: 'absolute', right: 90, top: 200, opacity }}>
      <circle r={r} fill="none" stroke={COLORS.line} strokeWidth={1.5} />
      <circle r={r * 0.55} fill="none" stroke={COLORS.line} strokeWidth={1} strokeDasharray="4 8" />
      {Array.from({ length: n }, (_, i) => {
        const a = ((i / n) * 360 + rot) * (Math.PI / 180);
        const pulse = (Math.sin(f / 9 - i * 0.9) + 1) / 2;
        const x = Math.cos(a) * r;
        const y = Math.sin(a) * r;
        return (
          <g key={i}>
            <line x1={0} y1={0} x2={x} y2={y} stroke={COLORS.teal} strokeOpacity={0.08 + pulse * 0.18} />
            <circle cx={x} cy={y} r={10 + pulse * 3} fill={COLORS.bg} stroke={i === 9 ? COLORS.amber : COLORS.teal} strokeWidth={2.5} />
          </g>
        );
      })}
      <circle r={34} fill={COLORS.teal} fillOpacity={0.12} stroke={COLORS.teal} strokeWidth={2} />
      <circle r={8} fill={COLORS.teal} />
    </svg>
  );
};

export const Scene06Close: React.FC = () => {
  const f = useCurrentFrame();
  const outA = prog(f, 178, 22, 'inOut');
  const logo = f >= 196;
  return (
    <AbsoluteFill>
      <Background glow={COLORS.blue} glowX={50} glowY={50} />
      {/* A · benefits */}
      <AbsoluteFill style={{ opacity: 1 - outA, transform: `scale(${1 - outA * 0.03})` }}>
        <Ring opacity={prog(f, 0, 40) * 0.9} />
        <div style={{ position: 'absolute', left: 120, top: 150, width: 980 }}>
          <Kicker index="06" label="The business opportunity" at={2} />
          <div style={{ marginTop: 26 }}>
            <Headline text={'LET YOUR TEAM\nFOCUS ON *GROWTH.*'} at={8} stagger={4} size={76} />
          </div>
          <div style={{ marginTop: 48, display: 'flex', flexDirection: 'column', gap: 22 }}>
            {BENEFITS.map(([t, d], i) => (
              <div key={t} style={{ display: 'flex', gap: 22, alignItems: 'baseline', ...reveal(f, 40 + i * 14) }}>
                <span style={{ fontFamily: FONTS.mono, fontSize: 16, color: COLORS.teal, width: 28 }}>0{i + 1}</span>
                <div>
                  <div style={{ fontFamily: FONTS.sans, fontSize: 28, fontWeight: 650, color: COLORS.white }}>{t}</div>
                  <div style={{ fontFamily: FONTS.sans, fontSize: 19, color: COLORS.muted, marginTop: 2 }}>{d}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </AbsoluteFill>
      {/* B · logo and proposal */}
      {logo && (
        <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center' }}>
          <div
            style={{
              position: 'absolute',
              width: 1200,
              height: 1200,
              borderRadius: '50%',
              background: `radial-gradient(circle, ${COLORS.teal}1C 0%, transparent 55%)`,
              opacity: keys(f, [[196, 0], [230, 1]]),
            }}
          />
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', transform: `translateY(${-90 - prog(f, 250, 40, 'inOut') * 70}px)` }}>
            <Wordmark at={198} size={104} tagline={CLOSING.tagline} />
          </div>
          <div style={{ position: 'absolute', top: 600, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
            <div style={{ fontFamily: FONTS.sans, fontSize: 40, fontWeight: 600, color: COLORS.white, letterSpacing: '-0.01em', ...reveal(f, 262) }}>{CLOSING.offer}</div>
            <div style={{ fontFamily: FONTS.sans, fontSize: 24, color: COLORS.teal, ...reveal(f, 272) }}>{CLOSING.offerSub}</div>
            <div style={{ width: 80, height: 1, background: COLORS.line, margin: '22px 0 12px', opacity: prog(f, 284, 20) }} />
            <div style={{ fontFamily: FONTS.mono, fontSize: 14, letterSpacing: '0.24em', color: COLORS.muted, ...reveal(f, 290) }}>PREPARED BY</div>
            <div style={{ fontFamily: FONTS.sans, fontSize: 26, color: COLORS.white, fontWeight: 600, ...reveal(f, 296) }}>{CLOSING.preparedBy}</div>
            <div style={{ fontFamily: FONTS.sans, fontSize: 19, color: COLORS.muted, ...reveal(f, 302) }}>
              {CLOSING.role} · {CLOSING.email}
            </div>
          </div>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
