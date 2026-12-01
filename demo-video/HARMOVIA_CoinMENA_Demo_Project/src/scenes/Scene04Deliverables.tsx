import React from 'react';
import { AbsoluteFill, Img, staticFile, useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { DATA } from '../data';
import { Background } from '../components/Background';
import { FocusImage, FULL, Rect, useFocusRect } from '../components/FocusImage';
import { Hud } from '../components/SceneShell';
import { Headline, Kicker } from '../components/Typography';
import { Window } from '../components/Window';
import { keys, prog, reveal } from '../components/anim';

// 30.6–45.2 s. The actual outputs of the captured run: the Weekly Market Pulse PDF (3 pages), the Bitcoin
// technical analysis PDF and the three 1080×1350 visuals. Pages are the PDFs rasterised, not re-creations.

const PAGE_W = 1653;
const PAGE_H = 2339;
// focus rects keep the zoom window's aspect ratio (1120 × 644): h = w × 0.4064
const R = {
  pulseTop: { x: 0.04, y: 0.07, w: 0.92, h: 0.374 },
  pulsePerf: { x: 0.53, y: 0.335, w: 0.45, h: 0.183 },
  capsTable: { x: 0.03, y: 0.1, w: 0.94, h: 0.382 },
  btcChart: { x: 0.05, y: 0.197, w: 0.9, h: 0.366 },
  btcLevels: { x: 0.42, y: 0.555, w: 0.6, h: 0.244 },
};

type Shot = { page: string; label: string; from: number; to: number; frames: [number, Rect][] };
const SHOTS: Shot[] = [
  { page: 'reports/weekly-market-pulse-1.png', label: 'Weekly Market Pulse · page 1 of 3', from: 0, to: 134, frames: [[40, FULL], [64, R.pulseTop], [94, R.pulseTop], [116, R.pulsePerf]] },
  { page: 'reports/weekly-market-pulse-2.png', label: 'Weekly Market Pulse · page 2 of 3', from: 128, to: 172, frames: [[128, R.capsTable], [172, { ...R.capsTable, y: 0.14 }]] },
  { page: 'reports/bitcoin-technical-analysis-1.png', label: 'Bitcoin Technical Analysis · daily BTC/USDT', from: 166, to: 312, frames: [[166, FULL], [190, R.btcChart], [246, R.btcChart], [270, R.btcLevels]] },
];

const WIN = { x: 690, y: 262, w: 1120, h: 690 };
const THUMB = { x: 120, y: 262, h: 690 };
const THUMB_W = (THUMB.h * PAGE_W) / PAGE_H;

const ShotView: React.FC<{ s: Shot }> = ({ s }) => {
  const f = useCurrentFrame();
  const vis = keys(f, [[s.from, s.from === 0 ? 1 : 0], [s.from + 8, 1], [s.to - 6, 1], [s.to, s.to >= 300 ? 1 : 0]]);
  const rect = useFocusRect(s.frames);
  return (
    <AbsoluteFill style={{ opacity: vis }}>
      {/* thumbnail with the camera rectangle */}
      <div style={{ position: 'absolute', left: THUMB.x, top: THUMB.y, width: THUMB_W, height: THUMB.h, borderRadius: 8, overflow: 'hidden', boxShadow: '0 30px 80px rgba(0,0,0,0.5)' }}>
        <Img src={staticFile(s.page)} style={{ width: '100%', height: '100%' }} />
        <div
          style={{
            position: 'absolute',
            left: `${rect.x * 100}%`,
            top: `${rect.y * 100}%`,
            width: `${rect.w * 100}%`,
            height: `${rect.h * 100}%`,
            border: `2.5px solid ${COLORS.teal}`,
            borderRadius: 6,
            boxShadow: `0 0 0 2000px rgba(4,10,23,0.35)`,
            opacity: rect.w > 0.99 ? 0 : 1,
          }}
        />
      </div>
      <div style={{ position: 'absolute', left: WIN.x, top: WIN.y }}>
        <Window title={s.label} badge="GENERATED OUTPUT" width={WIN.w} height={WIN.h}>
          <FocusImage src={s.page} imgW={PAGE_W} imgH={PAGE_H} boxW={WIN.w} boxH={WIN.h - 46} frames={s.frames} background={s.page.includes('bitcoin') ? '#0B1222' : '#F4F6FA'} />
        </Window>
      </div>
    </AbsoluteFill>
  );
};

const VISUALS = [
  { src: 'visuals/1-pulse.png', title: 'Weekly Market Pulse' },
  { src: 'visuals/2-movers.png', title: 'Winners & laggards' },
  { src: 'visuals/3-levels.png', title: 'Bitcoin: the levels' },
];

export const Scene04Deliverables: React.FC = () => {
  const f = useCurrentFrame();
  const enter = prog(f, 4, 36);
  const outA = prog(f, 304, 22, 'inOut');
  const vIn = (i: number) => prog(f, 318 + i * 8, 36);
  return (
    <AbsoluteFill>
      <Background glow={COLORS.teal} glowX={60} glowY={55} />
      <Hud index={4} label="From data to deliverables" note={`Actual outputs of the captured run · week ${DATA.week[0]} → ${DATA.week[1]} · demo prepared for CoinMENA, not an official CoinMENA publication`} />
      <div style={{ position: 'absolute', left: 120, top: 128 }}>
        <Kicker index="04" label="From data to deliverables" at={2} />
        <div style={{ marginTop: 22 }}>
          <Headline text={'REPORTS. ANALYSIS. *VISUAL* *CONTENT.*'} at={8} stagger={3} size={56} />
        </div>
      </div>
      <AbsoluteFill style={{ opacity: (1 - outA) * enter, transform: `translateX(${(1 - enter) * 60 - outA * 80}px)` }}>
        {SHOTS.map((s, i) => (
          <ShotView key={i} s={s} />
        ))}
      </AbsoluteFill>
      {/* the three social visuals */}
      <AbsoluteFill>
        {VISUALS.map((v, i) => {
          const p = vIn(i);
          const rot = (i - 1) * 4 * p;
          const x = 960 + (i - 1) * 500 - 220;
          return (
            <div key={v.src} style={{ position: 'absolute', left: x, top: 262 + Math.abs(i - 1) * 16, width: 440, opacity: p, transform: `translateY(${(1 - p) * 120}px) rotate(${rot}deg)` }}>
              <Img src={staticFile(v.src)} style={{ width: 440, height: 550, borderRadius: 14, boxShadow: '0 40px 90px rgba(0,0,0,0.55)', border: `1px solid ${COLORS.line}` }} />
            </div>
          );
        })}
        <div style={{ position: 'absolute', left: 0, right: 0, top: 860, display: 'flex', justifyContent: 'center', gap: 16, ...reveal(f, 352) }}>
          {['1080 × 1350', 'English + Arabic captions', 'Instagram · Telegram EN · Telegram AR', 'QC: font, overflow, exact size'].map((t) => (
            <span key={t} style={{ fontFamily: FONTS.mono, fontSize: 17, color: COLORS.text, padding: '9px 16px', borderRadius: 999, border: `1px solid ${COLORS.line}`, background: 'rgba(12,23,48,0.7)' }}>
              {t}
            </span>
          ))}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

