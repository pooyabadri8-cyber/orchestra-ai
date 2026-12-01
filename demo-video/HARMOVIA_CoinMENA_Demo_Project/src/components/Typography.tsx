import React from 'react';
import { useCurrentFrame } from 'remotion';
import { COLORS, TYPE } from '../config';
import { prog, reveal } from './anim';

export const Kicker: React.FC<{ index: string; label: string; at?: number; color?: string }> = ({ index, label, at = 0, color = COLORS.teal }) => {
  const f = useCurrentFrame();
  const p = prog(f, at, 26);
  return (
    <div style={{ ...TYPE.kicker, color: COLORS.muted, display: 'flex', alignItems: 'center', gap: 16, opacity: p, textTransform: 'uppercase' }}>
      <span style={{ color }}>{index}</span>
      <span style={{ width: 48 * p, height: 1.5, background: color, display: 'inline-block' }} />
      <span>{label}</span>
    </div>
  );
};

/** Headline revealed word by word. Words wrapped in *stars* are highlighted in teal. */
export const Headline: React.FC<{ text: string; at?: number; stagger?: number; size?: number; align?: 'left' | 'center'; style?: React.CSSProperties }> = ({
  text,
  at = 0,
  stagger = 3,
  size,
  align = 'left',
  style,
}) => {
  const f = useCurrentFrame();
  const lines = text.split('\n');
  let w = 0;
  return (
    <div style={{ ...TYPE.headline, fontSize: size ?? TYPE.headline.fontSize, color: COLORS.white, textAlign: align, ...style }}>
      {lines.map((line, li) => (
        <div key={li} style={{ whiteSpace: 'nowrap' }}>
          {line.split(' ').map((word, wi) => {
            const hl = word.startsWith('*');
            const clean = word.replace(/\*/g, '');
            const r = reveal(f, at + w++ * stagger, 24, 30);
            return (
              <span key={wi} style={{ display: 'inline-block', marginRight: '0.26em', color: hl ? COLORS.teal : undefined, ...r }}>
                {clean}
              </span>
            );
          })}
        </div>
      ))}
    </div>
  );
};

export const Body: React.FC<{ children: React.ReactNode; at?: number; style?: React.CSSProperties }> = ({ children, at = 0, style }) => {
  const f = useCurrentFrame();
  return <div style={{ ...TYPE.body, color: COLORS.text, ...reveal(f, at), ...style }}>{children}</div>;
};

/** Small source / honesty label. */
export const Note: React.FC<{ children: React.ReactNode; at?: number; style?: React.CSSProperties }> = ({ children, at = 0, style }) => {
  const f = useCurrentFrame();
  return (
    <div style={{ ...TYPE.small, fontSize: 16, color: COLORS.muted, opacity: prog(f, at, 30) * 0.9, letterSpacing: '0.01em', ...style }}>{children}</div>
  );
};
