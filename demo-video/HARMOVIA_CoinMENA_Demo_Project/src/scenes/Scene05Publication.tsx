import React from 'react';
import { AbsoluteFill, Img, staticFile, useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { DATA } from '../data';
import { Background } from '../components/Background';
import { Hud } from '../components/SceneShell';
import { Headline, Kicker } from '../components/Typography';
import { Window } from '../components/Window';
import { keys, prog, reveal } from '../components/anim';

// 45.2–62.4 s. The real hand-off from creation to publication, shown with dashboard captures of one run:
// before approval (“Awaiting approval”) and after `approve` ran (“Approved · In outbox”).
// Publishing in this demo is a dry run: each post is written to outbox/ exactly as it would be sent.

const SHOT_W = 2296;
const PANEL_W = 1100;
const PX = 700;

/** Real screenshot, shown at `scale`, anchored left (the right edge is cropped by the panel). */
const Shot: React.FC<{ src: string; h: number; scale: number; style?: React.CSSProperties }> = ({ src, h, scale, style }) => (
  <div style={{ width: PANEL_W, height: h * scale, overflow: 'hidden', position: 'relative', ...style }}>
    <Img src={staticFile(src)} style={{ position: 'absolute', left: 0, top: 0, width: SHOT_W * scale, height: h * scale }} />
  </div>
);

const STEPS = [
  { t: 'Reports generated', d: '7 files: 2 PDFs, report images, 3 visuals', at: 36 },
  { t: 'Quality checks passed', d: '0 untraced numbers · 0 compliance failures', at: 114 },
  { t: 'Sealed and queued', d: '5 packages · 11 channel deliveries', at: 192 },
  { t: 'Human approval', d: 'One decision, bound to the content hash', at: 272 },
  { t: 'Delivered', d: '11 of 11 written to outbox (dry run)', at: 396 },
];

const Panel: React.FC<{ from: number; to: number; children: React.ReactNode; top?: number }> = ({ from, to, children, top = 300 }) => {
  const f = useCurrentFrame();
  const o = keys(f, [[from, 0], [from + 12, 1], [to - 10, 1], [to, 0]]);
  const y = (1 - prog(f, from, 20)) * 40 - prog(f, to - 10, 10) * 20;
  if (f < from - 1 || f > to + 1) return null;
  return <div style={{ position: 'absolute', left: PX, top, width: PANEL_W, opacity: o, transform: `translateY(${y}px)` }}>{children}</div>;
};

const ModeCard: React.FC<{ title: string; color: string; lines: string[]; at: number; x: number }> = ({ title, color, lines, at, x }) => {
  const f = useCurrentFrame();
  return (
    <div style={{ position: 'absolute', left: x, top: 330, width: 530, padding: '30px 32px', borderRadius: 18, background: `linear-gradient(180deg, ${COLORS.panel2}, ${COLORS.panel})`, border: `1px solid ${color}66`, boxShadow: `0 0 50px ${color}22`, ...reveal(f, at, 24, 40) }}>
      <div style={{ fontFamily: FONTS.mono, fontSize: 16, letterSpacing: '0.2em', color }}>{title}</div>
      <div style={{ marginTop: 18, display: 'flex', flexDirection: 'column', gap: 14 }}>
        {lines.map((l, i) => (
          <div key={i} style={{ display: 'flex', gap: 12, fontFamily: FONTS.sans, fontSize: 22, lineHeight: 1.35, color: COLORS.text, ...reveal(f, at + 8 + i * 5) }}>
            <span style={{ color, flex: 'none' }}>—</span>
            {l}
          </div>
        ))}
      </div>
    </div>
  );
};

export const Scene05Publication: React.FC = () => {
  const f = useCurrentFrame();
  const approvedWipe = prog(f, 272, 18, 'inOut');
  return (
    <AbsoluteFill>
      <Background glow={COLORS.teal} glowX={65} glowY={40} />
      <Hud index={5} label="From creation to publication" note="Demo environment · publishing is a dry run: approved posts are written to outbox/ exactly as they would be sent; nothing was posted to a live channel" />
      <div style={{ position: 'absolute', left: 120, top: 128 }}>
        <Kicker index="05" label="From creation to publication" at={2} />
        <div style={{ marginTop: 22 }}>
          <Headline text={'FROM CREATION TO *PUBLICATION.*'} at={8} stagger={3} size={56} />
        </div>
      </div>

      {/* stepper */}
      <div style={{ position: 'absolute', left: 120, top: 312, width: 520 }}>
        {STEPS.map((s, i) => {
          const done = prog(f, s.at, 14);
          const active = f >= (i ? STEPS[i - 1].at : 0) && f < s.at;
          const c = i === 3 ? COLORS.amber : COLORS.teal;
          return (
            <div key={i} style={{ display: 'flex', gap: 22, height: 112, ...reveal(f, 6 + i * 4) }}>
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                <div
                  style={{
                    width: 40,
                    height: 40,
                    borderRadius: 20,
                    flex: 'none',
                    border: `2px solid ${done > 0.5 || active ? c : COLORS.line}`,
                    background: done > 0.5 ? c : 'transparent',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: COLORS.bg,
                    fontFamily: FONTS.sans,
                    fontWeight: 800,
                    fontSize: 20,
                    boxShadow: active ? `0 0 ${18 + Math.sin(f / 5) * 8}px ${c}88` : 'none',
                  }}
                >
                  {done > 0.5 ? '✓' : ''}
                </div>
                {i < STEPS.length - 1 && <div style={{ width: 2, flex: 1, background: `linear-gradient(${c} ${done * 100}%, ${COLORS.line} ${done * 100}%)` }} />}
              </div>
              <div style={{ paddingTop: 4 }}>
                <div style={{ fontFamily: FONTS.sans, fontSize: 27, fontWeight: 650, color: done > 0.5 || active ? COLORS.white : COLORS.muted }}>{s.t}</div>
                <div style={{ fontFamily: FONTS.sans, fontSize: 18, color: COLORS.muted, marginTop: 4 }}>{s.d}</div>
              </div>
            </div>
          );
        })}
      </div>

      {/* 1 · reports generated: the Designer step of the real run */}
      <Panel from={0} to={84} top={330}>
        <Window title="Agent workflow · 8. Designer" badge="REAL RUN" width={PANEL_W} height={46 + 650 * 0.665}>
          <Shot src="screens/before-step-08.png" h={650} scale={0.665} />
        </Window>
      </Panel>
      {/* 2 · quality checks */}
      <Panel from={80} to={162} top={330}>
        <Window title="Agent workflow · 5–7. Writer, Editor, Compliance" badge="REAL RUN" width={PANEL_W} height={46 + (198 + 158 + 200) * 0.665 + 16}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <Shot src="screens/before-step-05.png" h={198} scale={0.665} />
            <Shot src="screens/before-step-06.png" h={158} scale={0.665} />
            <Shot src="screens/before-step-07.png" h={200} scale={0.665} />
          </div>
        </Window>
      </Panel>
      {/* 3 · packages */}
      <Panel from={158} to={222} top={330}>
        <Window title="Agent workflow · 9. Packager" badge="REAL RUN" width={PANEL_W} height={46 + 530 * 0.665}>
          <Shot src="screens/before-step-09.png" h={530} scale={0.665} />
        </Window>
      </Panel>
      {/* 4 · approval: before → after */}
      <Panel from={216} to={326} top={290}>
        <Window title="Approval queue · Visual 1 · Weekly Market Pulse" badge={approvedWipe > 0.5 ? 'APPROVED' : 'AWAITING APPROVAL'} width={PANEL_W} height={46 + 1008 * 0.6}>
          <Shot src="screens/before-queue-3.png" h={1008} scale={0.6} />
          <div style={{ position: 'absolute', inset: 0, clipPath: `inset(0 ${(1 - approvedWipe) * 100}% 0 0)` }}>
            <Shot src="screens/after-queue-3.png" h={1006} scale={0.6} />
          </div>
        </Window>
        <div style={{ marginTop: 18, display: 'flex', alignItems: 'center', gap: 14, ...reveal(f, 250) }}>
          <span style={{ fontFamily: FONTS.mono, fontSize: 14, letterSpacing: '0.16em', color: COLORS.amber }}>APPROVED WITH</span>
          <span style={{ fontFamily: FONTS.mono, fontSize: 17, color: COLORS.text, background: '#05080F', border: `1px solid ${COLORS.line}`, borderRadius: 8, padding: '7px 12px' }}>
            python -m orchestra.demo.coinmena approve --by "Compliance officer (demo)"
          </span>
        </div>
      </Panel>
      {/* 5 · delivered (dry run) */}
      <Panel from={322} to={414} top={300}>
        <Window title="Agent workflow · 10–11. Approval gate, Publisher" badge="DRY RUN" width={PANEL_W} height={46 + (242 + 156) * 0.6 + 8}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <Shot src="screens/after-step-10.png" h={242} scale={0.6} />
            <Shot src="screens/after-step-11.png" h={156} scale={0.6} />
          </div>
        </Window>
        <div style={{ marginTop: 22, display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: 30, rowGap: 6 }}>
          {DATA.deliveries.map((d, i) => {
            const at = 336 + i * 4.8;
            const [dest, file] = d.split('/');
            return (
              <div key={d} style={{ display: 'flex', gap: 10, fontFamily: FONTS.mono, fontSize: 16, color: COLORS.text, opacity: prog(f, at, 6), transform: `translateX(${(1 - prog(f, at, 10)) * 16}px)` }}>
                <span style={{ color: COLORS.pos }}>✓</span>
                <span style={{ color: COLORS.muted }}>outbox/</span>
                {dest}/{file.replace('.json', '')}
              </div>
            );
          })}
        </div>
      </Panel>
      {/* two ways of working */}
      <AbsoluteFill style={{ opacity: keys(f, [[410, 0], [422, 1]]) }}>
        {f >= 408 && (
          <>
            <ModeCard
              x={PX}
              at={410}
              title="AUTOPILOT"
              color={COLORS.teal}
              lines={['A daily schedule and the approved content calendar start the team by themselves', 'Data, analysis, writing, checks, design and packaging run end to end', 'The publisher sends, retries and never posts twice']}
            />
            <ModeCard
              x={PX + 570}
              at={418}
              title="HUMAN IN CONTROL"
              color={COLORS.amber}
              lines={['One approval per post and channel releases it', 'Bound to the exact content: any later edit voids it', 'From a phone (Telegram or Bale control bot) or the command line']}
            />
          </>
        )}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
