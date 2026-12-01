import React from 'react';
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from 'remotion';
import { COLORS, FONTS, TRANSITION } from '../config';

/** Cross-fade in/out with a slight push, so scenes dissolve into each other instead of cutting. */
export const SceneShell: React.FC<{ children: React.ReactNode; fadeIn?: boolean; fadeOut?: boolean }> = ({ children, fadeIn = true, fadeOut = true }) => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const inP = fadeIn ? interpolate(f, [0, TRANSITION], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }) : 1;
  const outP = fadeOut ? interpolate(f, [durationInFrames - TRANSITION, durationInFrames], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }) : 1;
  const scale = 1 + (1 - inP) * 0.015 - (1 - outP) * 0.015;
  return (
    <AbsoluteFill style={{ opacity: Math.min(inP, outP), transform: `scale(${scale})`, filter: `blur(${(1 - Math.min(inP, outP)) * 6}px)` }}>
      {children}
    </AbsoluteFill>
  );
};

/** Small persistent frame furniture: wordmark top-left, scene marker top-right. */
export const Hud: React.FC<{ index: number; label: string; note?: string }> = ({ index, label, note }) => (
  <>
    <div style={{ position: 'absolute', top: 44, left: 64, display: 'flex', alignItems: 'center', gap: 12, fontFamily: FONTS.sans, fontWeight: 600, fontSize: 19, letterSpacing: '0.3em', color: COLORS.text, opacity: 0.85 }}>
      <svg width={26} height={26} viewBox="0 0 106 106">
        <rect x={14} y={25} width={14} height={56} rx={7} fill={COLORS.white} />
        <rect x={46} y={11} width={14} height={84} rx={7} fill={COLORS.white} />
        <rect x={78} y={25} width={14} height={56} rx={7} fill={COLORS.white} />
        <line x1={21} y1={53} x2={85} y2={53} stroke={COLORS.teal} strokeWidth={7} strokeLinecap="round" />
      </svg>
      HARMOVIA
    </div>
    <div style={{ position: 'absolute', top: 48, right: 64, fontFamily: FONTS.mono, fontSize: 15, letterSpacing: '0.2em', color: COLORS.muted, textTransform: 'uppercase' }}>
      <span style={{ color: COLORS.teal }}>{String(index).padStart(2, '0')}</span> / 06 · {label}
    </div>
    {note && (
      <div style={{ position: 'absolute', bottom: 36, left: 64, right: 64, fontFamily: FONTS.mono, fontSize: 14, letterSpacing: '0.06em', color: COLORS.faint, textAlign: 'left' }}>
        {note}
      </div>
    )}
  </>
);
