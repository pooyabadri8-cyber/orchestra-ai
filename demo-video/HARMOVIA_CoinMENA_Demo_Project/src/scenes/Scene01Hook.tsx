import React from 'react';
import { AbsoluteFill, useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { DATA, fmtBig, fmtPct, fmtPrice } from '../data';
import { Background } from '../components/Background';
import { LineChart } from '../components/LineChart';
import { Wordmark } from '../components/Logo';
import { Headline, Note } from '../components/Typography';
import { keys, prog } from '../components/anim';

// 0–7.2 s. Real market data fills the frame, the question lands, everything converges into the identity.

const TickerRow: React.FC<{ y: number; speed: number; offset: number; opacity: number; size: number; blur?: number }> = ({ y, speed, offset, opacity, size, blur = 0 }) => {
  const f = useCurrentFrame();
  const items = [...DATA.tickers, ...DATA.tickers, ...DATA.tickers];
  return (
    <div style={{ position: 'absolute', top: y, left: 0, display: 'flex', gap: size * 2.4, whiteSpace: 'nowrap', transform: `translateX(${-offset - f * speed}px)`, opacity, filter: `blur(${blur}px)` }}>
      {items.map((t, i) => (
        <div key={i} style={{ fontFamily: FONTS.mono, fontSize: size, color: COLORS.text, display: 'flex', gap: size * 0.7 }}>
          <span style={{ color: COLORS.white, fontWeight: 600 }}>{t.sym}</span>
          <span>{fmtPrice(t.price)}</span>
          <span style={{ color: t.chg24 >= 0 ? COLORS.pos : COLORS.neg }}>{fmtPct(t.chg24)}</span>
        </div>
      ))}
    </div>
  );
};

const DataCard: React.FC<{ x: number; y: number; label: string; value: string; sub?: string; depth: number; at: number; tone?: string }> = ({ x, y, label, value, sub, depth, at, tone }) => {
  const f = useCurrentFrame();
  const p = prog(f, at, 30);
  const drift = Math.sin((f + at * 7) / 40) * 6 * depth;
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y + drift,
        padding: '18px 24px',
        minWidth: 250,
        borderRadius: 14,
        background: 'rgba(12,23,48,0.72)',
        border: `1px solid ${COLORS.line}`,
        borderTop: `2px solid ${tone ?? COLORS.teal}`,
        opacity: p * (0.45 + depth * 0.55),
        transform: `scale(${0.82 + depth * 0.22}) translateY(${(1 - p) * 30}px)`,
        filter: `blur(${(1 - depth) * 2.4}px)`,
      }}
    >
      <div style={{ fontFamily: FONTS.mono, fontSize: 14, letterSpacing: '0.14em', color: COLORS.muted, textTransform: 'uppercase' }}>{label}</div>
      <div style={{ fontFamily: FONTS.sans, fontSize: 40, fontWeight: 650, color: COLORS.white, marginTop: 6 }}>{value}</div>
      {sub && <div style={{ fontFamily: FONTS.sans, fontSize: 17, color: tone ?? COLORS.teal, marginTop: 2 }}>{sub}</div>}
    </div>
  );
};

export const Scene01Hook: React.FC = () => {
  const f = useCurrentFrame();
  const btc = DATA.tickers.find((t) => t.sym === 'BTC')!;
  // camera: slow dolly-in, then everything converges to the centre
  const conv = prog(f, 132, 44, 'inOut');
  const dolly = 1 + prog(f, 0, 150, 'inOut') * 0.1;
  const layerScale = dolly * (1 - conv * 0.82);
  const layerOpacity = 1 - prog(f, 138, 36);
  const headlineOut = 1 - prog(f, 124, 20);
  const logoIn = f >= 150;

  return (
    <AbsoluteFill>
      <Background glow={COLORS.blue} glowX={50} glowY={45} />
      <AbsoluteFill style={{ transform: `scale(${layerScale})`, opacity: layerOpacity, filter: `blur(${conv * 6}px)` }}>
        {/* real BTC daily closes, 259 days */}
        <div style={{ position: 'absolute', left: 60, top: 330, opacity: 0.5 }}>
          <LineChart id="btc" values={DATA.btc_closes} width={1800} height={420} progress={prog(f, 0, 120, 'inOut')} color={COLORS.teal} strokeWidth={2.5} fill />
        </div>
        <div style={{ position: 'absolute', left: 60 + 1800 * (1 - DATA.eth_closes.length / DATA.btc_closes.length), top: 380, opacity: 0.28 }}>
          <LineChart id="eth" values={DATA.eth_closes} width={1800 * (DATA.eth_closes.length / DATA.btc_closes.length)} height={380} progress={prog(f, 10, 120, 'inOut')} color={COLORS.blueSoft} strokeWidth={2} />
        </div>
        <TickerRow y={150} speed={2.2} offset={0} opacity={0.55} size={22} />
        <TickerRow y={200} speed={1.2} offset={400} opacity={0.25} size={17} blur={1} />
        <TickerRow y={905} speed={1.6} offset={900} opacity={0.4} size={20} />
        <DataCard x={110} y={300} label="Total crypto market cap" value={fmtBig(DATA.global.mcap)} sub={`24h volume ${fmtBig(DATA.global.vol24)}`} depth={0.9} at={6} />
        <DataCard x={1450} y={270} label="Bitcoin" value={fmtPrice(btc.price)} sub={`${fmtPct(btc.chg24)} 24h`} depth={1} at={14} tone={COLORS.pos} />
        <DataCard x={1500} y={640} label="Fear & Greed" value={String(DATA.fear_greed.value)} sub={DATA.fear_greed.classification} depth={0.75} at={22} tone={COLORS.neg} />
        <DataCard x={170} y={650} label="BTC dominance" value={`${DATA.global.btc_dom}%`} sub="CoinGecko global" depth={0.6} at={30} tone={COLORS.blueSoft} />
        <div style={{ position: 'absolute', left: 560, top: 785, opacity: prog(f, 40, 30) * 0.7, fontFamily: FONTS.sans, fontSize: 22, color: COLORS.text, fontStyle: 'italic', filter: 'blur(0.6px)' }}>
          “{DATA.texts.headline}”
        </div>
      </AbsoluteFill>

      {/* the question */}
      <AbsoluteFill style={{ justifyContent: 'center', alignItems: 'center', opacity: headlineOut, transform: `scale(${1 + (1 - headlineOut) * 0.04})` }}>
        <div style={{ padding: '40px 70px', borderRadius: 24, background: 'radial-gradient(ellipse at center, rgba(4,10,23,0.85) 30%, rgba(4,10,23,0) 75%)' }}>
          <Headline text={'WHAT IF YOUR *MARKET* *INTELLIGENCE*\nCOULD RUN ITSELF?'} at={14} stagger={4} size={82} align="center" />
        </div>
      </AbsoluteFill>

      {/* convergence point → identity */}
      <AbsoluteFill style={{ justifyContent: 'center', alignItems: 'center' }}>
        <div
          style={{
            position: 'absolute',
            width: 6 + conv * 900,
            height: 6 + conv * 900,
            borderRadius: '50%',
            background: `radial-gradient(circle, ${COLORS.teal}30 0%, transparent 60%)`,
            opacity: keys(f, [[132, 0], [168, 1], [216, 0.3]]),
          }}
        />
        {logoIn && <Wordmark at={150} size={92} />}
      </AbsoluteFill>
      <Note at={20} style={{ position: 'absolute', bottom: 36, left: 64, fontFamily: FONTS.mono, fontSize: 14, letterSpacing: '0.06em', opacity: layerOpacity * 0.8 }}>
        Real public market data · Binance · CoinGecko · alternative.me · captured {DATA.captured_at.slice(0, 10)}, {DATA.captured_at.slice(11, 16)} UTC
      </Note>
    </AbsoluteFill>
  );
};
