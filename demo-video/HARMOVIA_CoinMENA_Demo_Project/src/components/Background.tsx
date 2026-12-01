import React from 'react';
import { AbsoluteFill, useCurrentFrame } from 'remotion';
import { COLORS } from '../config';

/** Deep-navy field with a slow drifting grid and soft light pools. Shared by every scene. */
export const Background: React.FC<{ glow?: string; glowX?: number; glowY?: number }> = ({ glow = COLORS.blue, glowX = 70, glowY = 30 }) => {
  const f = useCurrentFrame();
  const drift = (f * 0.25) % 80;
  return (
    <AbsoluteFill style={{ background: COLORS.bg, overflow: 'hidden' }}>
      <AbsoluteFill
        style={{
          background: `radial-gradient(ellipse 60% 55% at ${glowX}% ${glowY}%, ${glow}22 0%, transparent 70%),
                       radial-gradient(ellipse 50% 50% at 15% 90%, ${COLORS.teal}12 0%, transparent 70%),
                       linear-gradient(180deg, ${COLORS.bg2} 0%, ${COLORS.bg} 100%)`,
        }}
      />
      <AbsoluteFill
        style={{
          backgroundImage: `linear-gradient(${COLORS.lineSoft} 1px, transparent 1px), linear-gradient(90deg, ${COLORS.lineSoft} 1px, transparent 1px)`,
          backgroundSize: '80px 80px',
          backgroundPosition: `${drift}px ${drift * 0.5}px`,
          opacity: 0.35,
          maskImage: 'radial-gradient(ellipse 75% 70% at 50% 50%, black 30%, transparent 100%)',
          WebkitMaskImage: 'radial-gradient(ellipse 75% 70% at 50% 50%, black 30%, transparent 100%)',
        }}
      />
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse 85% 80% at 50% 50%, transparent 55%, rgba(0,0,0,0.55) 100%)' }} />
    </AbsoluteFill>
  );
};
