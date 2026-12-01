import React from 'react';
import { COLORS, FONTS } from '../config';

/** Neutral app-window frame around real product screenshots (no invented UI inside). */
export const Window: React.FC<{ title: string; badge?: string; width: number; height: number; children: React.ReactNode; style?: React.CSSProperties }> = ({
  title,
  badge,
  width,
  height,
  children,
  style,
}) => (
  <div
    style={{
      width,
      height,
      borderRadius: 18,
      background: '#0A0F1E',
      border: `1px solid ${COLORS.line}`,
      boxShadow: '0 40px 120px rgba(0,0,0,0.55), 0 0 0 1px rgba(255,255,255,0.03) inset',
      overflow: 'hidden',
      display: 'flex',
      flexDirection: 'column',
      ...style,
    }}
  >
    <div style={{ height: 46, flex: 'none', display: 'flex', alignItems: 'center', gap: 10, padding: '0 18px', borderBottom: `1px solid ${COLORS.line}`, background: '#0D1426' }}>
      {[0, 1, 2].map((i) => (
        <span key={i} style={{ width: 11, height: 11, borderRadius: 6, background: '#26324F' }} />
      ))}
      <span style={{ marginLeft: 12, fontFamily: FONTS.mono, fontSize: 15, color: COLORS.muted, whiteSpace: 'nowrap' }}>{title}</span>
      <span style={{ flex: 1 }} />
      {badge && (
        <span style={{ fontFamily: FONTS.mono, fontSize: 13, letterSpacing: '0.12em', color: COLORS.amber, border: `1px solid ${COLORS.amber}55`, borderRadius: 6, padding: '3px 9px' }}>
          {badge}
        </span>
      )}
    </div>
    <div style={{ position: 'relative', flex: 1, overflow: 'hidden' }}>{children}</div>
  </div>
);
