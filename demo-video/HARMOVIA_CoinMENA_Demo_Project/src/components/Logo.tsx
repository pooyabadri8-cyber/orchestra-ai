import React from 'react';
import { useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { prog } from './anim';

/**
 * HARMOVIA mark: three bars of different heights (specialised agents) joined by one line with a node
 * (one coordinated system). Drawn in code so it scales cleanly; replace with an official logo in assets/brand.
 */
export const Mark: React.FC<{ size?: number; at?: number; animate?: boolean }> = ({ size = 120, at = 0, animate = true }) => {
  const f = useCurrentFrame();
  const p = (d: number, dur = 22) => (animate ? prog(f, at + d, dur) : 1);
  const bars = [
    { x: 14, h: 56 },
    { x: 46, h: 84 },
    { x: 78, h: 56 },
  ];
  const line = p(14, 26);
  return (
    <svg width={size} height={size} viewBox="0 0 106 106" style={{ overflow: 'visible' }}>
      <defs>
        <linearGradient id="hmBar" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={COLORS.white} />
          <stop offset="100%" stopColor="#9FB3D9" />
        </linearGradient>
      </defs>
      {bars.map((b, i) => {
        const g = p(i * 4);
        const h = b.h * g;
        return <rect key={i} x={b.x} y={53 - h / 2} width={14} height={h} rx={7} fill="url(#hmBar)" opacity={g} />;
      })}
      <line x1={21} y1={53} x2={21 + 64 * line} y2={53} stroke={COLORS.teal} strokeWidth={5} strokeLinecap="round" />
      <circle cx={53} cy={53} r={9 * p(30, 18)} fill={COLORS.bg} stroke={COLORS.teal} strokeWidth={4} />
    </svg>
  );
};

export const Wordmark: React.FC<{ at?: number; size?: number; animate?: boolean; tagline?: string }> = ({ at = 0, size = 96, animate = true, tagline }) => {
  const f = useCurrentFrame();
  const p = animate ? prog(f, at + 10, 40) : 1;
  const t = animate ? prog(f, at + 34, 30) : 1;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: size * 0.28 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: size * 0.32 }}>
        <Mark size={size * 1.05} at={at} animate={animate} />
        <div
          style={{
            fontFamily: FONTS.sans,
            fontWeight: 600,
            fontSize: size * 0.78,
            color: COLORS.white,
            letterSpacing: `${0.34 - 0.12 * p}em`,
            opacity: p,
            filter: `blur(${(1 - p) * 10}px)`,
            whiteSpace: 'nowrap',
          }}
        >
          HARMOVIA<span style={{ color: COLORS.teal, marginLeft: '0.3em', fontWeight: 500 }}>AI</span>
        </div>
      </div>
      {tagline && (
        <div style={{ fontFamily: FONTS.mono, fontSize: size * 0.2, letterSpacing: '0.42em', color: COLORS.muted, opacity: t, transform: `translateY(${(1 - t) * 10}px)` }}>
          {tagline}
        </div>
      )}
    </div>
  );
};
