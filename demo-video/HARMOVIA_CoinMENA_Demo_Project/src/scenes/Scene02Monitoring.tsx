import React from 'react';
import { AbsoluteFill, useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { verifyStats } from '../data';
import { Background } from '../components/Background';
import { FocusImage, FULL } from '../components/FocusImage';
import { Hud } from '../components/SceneShell';
import { Body, Headline, Kicker } from '../components/Typography';
import { Window } from '../components/Window';
import { keys, prog, reveal } from '../components/anim';

// 7.2–17.6 s. Three real data providers feed the Data agent; the Verification agent checks every input.
// Second half: the real dashboard card of the Verification agent from the captured run.

const SOURCES = [
  { name: 'Binance', what: '9 daily candle series', sub: 'BTC, ETH + 7 large caps · spot USDT' },
  { name: 'CoinGecko', what: 'Global market & coin markets', sub: 'market cap · dominance · prices' },
  { name: 'alternative.me', what: 'Crypto Fear & Greed Index', sub: 'market sentiment' },
];

const Node: React.FC<{ x: number; y: number; title: string; sub: string; at: number; accent?: string; active?: number }> = ({ x, y, title, sub, at, accent = COLORS.teal, active = 0 }) => {
  const f = useCurrentFrame();
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y,
        width: 260,
        padding: '20px 22px',
        borderRadius: 16,
        background: COLORS.panel,
        border: `1px solid ${active > 0 ? accent : COLORS.line}`,
        boxShadow: active > 0 ? `0 0 ${40 * active}px ${accent}40` : 'none',
        ...reveal(f, at),
      }}
    >
      <div style={{ fontFamily: FONTS.mono, fontSize: 13, letterSpacing: '0.16em', color: accent }}>AGENT</div>
      <div style={{ fontFamily: FONTS.sans, fontSize: 28, fontWeight: 650, color: COLORS.white, marginTop: 4 }}>{title}</div>
      <div style={{ fontFamily: FONTS.sans, fontSize: 17, color: COLORS.muted, marginTop: 4 }}>{sub}</div>
    </div>
  );
};

export const Scene02Monitoring: React.FC = () => {
  const f = useCurrentFrame();
  const v = verifyStats();
  const phaseB = prog(f, 150, 34, 'inOut');
  const ox = 760; // diagram origin
  const srcY = [230, 430, 630];
  const dataX = ox + 470;
  const verX = ox + 800;
  const counted = Math.round(keys(f, [[70, 0], [140, v.pass]]));

  // packets along source → data agent → verification
  const packets = Array.from({ length: 9 }, (_, i) => {
    const s = i % 3;
    const t = ((f - 30 - i * 9) % 70) / 70;
    if (f < 30 + i * 9) return null;
    const x0 = ox + 330, y0 = srcY[s] + 60, x1 = dataX, y1 = 470, x2 = verX, y2 = 470;
    const leg1 = Math.min(t * 1.6, 1);
    const leg2 = Math.max((t * 1.6 - 1) / 0.6, 0);
    const x = leg2 > 0 ? x1 + 260 + (x2 - x1 - 260) * leg2 : x0 + (x1 - x0) * leg1;
    const y = leg2 > 0 ? y1 + 0 : y0 + (y1 - y0) * (1 - Math.cos(leg1 * Math.PI)) / 2;
    return <circle key={i} cx={x} cy={y} r={5} fill={COLORS.teal} opacity={0.9 * (1 - leg2 * 0.3)} style={{ filter: `drop-shadow(0 0 6px ${COLORS.teal})` }} />;
  });

  return (
    <AbsoluteFill>
      <Background glow={COLORS.teal} glowX={70} glowY={45} />
      <Hud index={2} label="Intelligent monitoring" note="Captured run of the HARMOVIA demo pipeline · real public data · week Nov 23 – Nov 29, 2026" />

      {/* left column */}
      <div style={{ position: 'absolute', left: 110, top: 220, width: 600 }}>
        <Kicker index="02" label="Intelligent monitoring" at={4} />
        <div style={{ marginTop: 34 }}>
          <Headline text={'*MONITOR.*'} at={10} size={84} />
          <Headline text={'*COLLECT.*'} at={26} size={84} />
          <Headline text={'*VALIDATE.*'} at={42} size={84} />
        </div>
        <Body at={64} style={{ marginTop: 34, width: 560, color: COLORS.muted }}>
          Public market data from three providers. Every input is checked before any agent is allowed to use it.
        </Body>
        <div style={{ marginTop: 40, display: 'flex', flexDirection: 'column', gap: 14 }}>
          {[
            { c: COLORS.pos, t: `${v.pass} checks passed`, at: 168 },
            { c: COLORS.neg, t: `${v.fail} stale input rejected, kept out of the report`, at: 186 },
            { c: COLORS.teal, t: `${v.priceChecks} prices cross-checked · max ${v.maxApart}% apart (limit 1%)`, at: 204 },
          ].map((s, i) => (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 14, fontFamily: FONTS.sans, fontSize: 22, color: COLORS.text, ...reveal(f, s.at) }}>
              <span style={{ width: 10, height: 10, borderRadius: 5, background: s.c, boxShadow: `0 0 12px ${s.c}` }} />
              {s.t}
            </div>
          ))}
        </div>
      </div>

      {/* phase A: data flow diagram */}
      <AbsoluteFill style={{ opacity: 1 - phaseB, transform: `translateY(${-phaseB * 40}px) scale(${1 - phaseB * 0.04})` }}>
        <svg width={1920} height={1080} style={{ position: 'absolute', inset: 0 }}>
          {srcY.map((y, i) => {
            const p = prog(f, 20 + i * 6, 40);
            const x0 = ox + 330, y0 = y + 60;
            const d = `M${x0},${y0} C${x0 + 80},${y0} ${dataX - 80},470 ${dataX},470`;
            return <path key={i} d={d} fill="none" stroke={COLORS.line} strokeWidth={2} strokeDasharray="600" strokeDashoffset={600 * (1 - p)} />;
          })}
          <line x1={dataX + 260} y1={470} x2={verX} y2={470} stroke={COLORS.line} strokeWidth={2} strokeDasharray="300" strokeDashoffset={300 * (1 - prog(f, 40, 30))} />
          {packets}
        </svg>
        {SOURCES.map((s, i) => (
          <div key={s.name} style={{ position: 'absolute', left: ox, top: srcY[i], width: 330, padding: '16px 20px', borderRadius: 14, background: 'rgba(12,23,48,0.6)', border: `1px solid ${COLORS.line}`, ...reveal(f, 8 + i * 6) }}>
            <div style={{ fontFamily: FONTS.mono, fontSize: 13, letterSpacing: '0.16em', color: COLORS.muted }}>SOURCE</div>
            <div style={{ fontFamily: FONTS.sans, fontSize: 25, fontWeight: 650, color: COLORS.white, marginTop: 2 }}>{s.name}</div>
            <div style={{ fontFamily: FONTS.sans, fontSize: 17, color: COLORS.text, marginTop: 2 }}>{s.what}</div>
            <div style={{ fontFamily: FONTS.sans, fontSize: 15, color: COLORS.muted }}>{s.sub}</div>
          </div>
        ))}
        <Node x={dataX} y={400} title="Data agent" sub="Collects market data" at={30} active={prog(f, 50, 20)} />
        <Node x={verX} y={400} title="Verification" sub="Freshness · completeness · two sources" at={44} active={prog(f, 70, 20)} />
        <div style={{ position: 'absolute', left: verX, top: 556, width: 420, display: 'flex', gap: 22, whiteSpace: 'nowrap', fontFamily: FONTS.mono, fontSize: 20, ...reveal(f, 70) }}>
          <span style={{ color: COLORS.pos }}>✓ {counted} passed</span>
          <span style={{ color: COLORS.neg, opacity: prog(f, 120, 10) }}>✕ {v.fail} rejected</span>
        </div>
      </AbsoluteFill>

      {/* phase B: the real dashboard card */}
      <div style={{ position: 'absolute', left: 740, top: 190, opacity: phaseB, transform: `translateY(${(1 - phaseB) * 80}px)` }}>
        <Window title="HARMOVIA · Agent workflow · step 2 of 11" badge="REAL RUN" width={1080} height={720}>
          <FocusImage
            src="screens/before-step-02.png"
            imgW={2296}
            imgH={1420}
            boxW={1080}
            boxH={674}
            background="#0A0F1E"
            frames={[
              [150, FULL],
              [196, FULL],
              // zoom onto the rejected stale input (rect keeps the box's aspect ratio)
              [226, { x: 0.02, y: 0.24, w: 0.74, h: 0.748 }],
              [300, { x: 0.05, y: 0.25, w: 0.72, h: 0.728 }],
            ]}
          />
          {/* highlight on the rejected input row */}
          <div
            style={{
              position: 'absolute',
              left: 20,
              right: 20,
              top: 311,
              height: 52,
              borderRadius: 10,
              border: `2px solid ${COLORS.neg}`,
              boxShadow: `0 0 30px ${COLORS.neg}55`,
              opacity: keys(f, [[224, 0], [234, 1], [262, 1], [274, 0]]),
            }}
          />
        </Window>
      </div>
    </AbsoluteFill>
  );
};
