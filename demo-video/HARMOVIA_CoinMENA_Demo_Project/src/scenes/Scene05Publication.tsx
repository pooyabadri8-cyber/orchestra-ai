import React from 'react';
import { AbsoluteFill, Img, staticFile, useCurrentFrame } from 'remotion';
import { COLORS, FONTS } from '../config';
import { DATA } from '../data';
import { Background } from '../components/Background';
import { Hud } from '../components/SceneShell';
import { Headline, Kicker } from '../components/Typography';
import { Window } from '../components/Window';
import { FocusImage } from '../components/FocusImage';
import { keys, prog, reveal } from '../components/anim';

// 45.2–62.4 s. Creation to publication in the real Autopilot run (`build --approval autopilot`): checks, sealed
// packages, approval by policy, the publisher writing every post. Then both real operating modes; the optional
// Approval Gate is shown with the gate run's queue before and after the `approve` command.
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
  { t: 'Quality checks passed', d: '0 untraced numbers · 0 compliance failures', at: 110 },
  { t: 'Sealed and queued', d: '5 packages · 11 channel deliveries', at: 160 },
  { t: 'Approved by Autopilot', d: `${DATA.autopilot.policy_approvals} of 11 by policy: every check passed`, at: 200 },
  { t: 'Published (dry run)', d: `${DATA.autopilot.deliveries.length} of 11 written to outbox, no human step`, at: 262 },
];

const Panel: React.FC<{ from: number; to: number; children: React.ReactNode; top?: number }> = ({ from, to, children, top = 300 }) => {
  const f = useCurrentFrame();
  const o = keys(f, [[from, 0], [from + 12, 1], [to - 10, 1], [to, 0]]);
  const y = (1 - prog(f, from, 20)) * 40 - prog(f, to - 10, 10) * 20;
  if (f < from - 1 || f > to + 1) return null;
  return <div style={{ position: 'absolute', left: PX, top, width: PANEL_W, opacity: o, transform: `translateY(${y}px)` }}>{children}</div>;
};

// the cm_instagram / cm_telegram rows of the approval queue card
const QUEUE_ROWS = { x: 0.19, y: 0.15, w: 0.5, h: 0.207 }; // keeps the strip's 1100 × 200 aspect

const ModeCard: React.FC<{ title: string; chip: string; color: string; lines: string[]; at: number; x: number; children?: React.ReactNode }> = ({ title, chip, color, lines, at, x, children }) => {
  const f = useCurrentFrame();
  return (
    <div style={{ position: 'absolute', left: x, top: 300, width: 530, height: 318, padding: '24px 30px', borderRadius: 18, background: `linear-gradient(180deg, ${COLORS.panel2}, ${COLORS.panel})`, border: `1px solid ${color}66`, boxShadow: `0 0 50px ${color}22`, ...reveal(f, at, 24, 40) }}>
      <div style={{ fontFamily: FONTS.mono, fontSize: 18, letterSpacing: '0.16em', color, fontWeight: 500, whiteSpace: 'nowrap' }}>{title}</div>
      <span style={{ display: 'inline-block', marginTop: 10, fontFamily: FONTS.mono, fontSize: 12, letterSpacing: '0.12em', color, background: color + '1A', borderRadius: 6, padding: '4px 9px', whiteSpace: 'nowrap' }}>{chip}</span>
      <div style={{ marginTop: 18, display: 'flex', flexDirection: 'column', gap: 14 }}>
        {lines.map((l, i) => (
          <div key={i} style={{ display: 'flex', gap: 12, fontFamily: FONTS.sans, fontSize: 20, lineHeight: 1.33, color: COLORS.text, ...reveal(f, at + 8 + i * 5) }}>
            <span style={{ color, flex: 'none' }}>—</span>
            {l}
          </div>
        ))}
      </div>
      {children}
    </div>
  );
};

export const Scene05Publication: React.FC = () => {
  const f = useCurrentFrame();
  const gateWipe = prog(f, 340, 18, 'inOut');
  return (
    <AbsoluteFill>
      <Background glow={COLORS.teal} glowX={65} glowY={40} />
      <Hud index={5} label="From creation to publication" note="Demo environment · publishing is a dry run: posts are written to outbox/ exactly as they would be sent; nothing was posted to a live channel" />
      <div style={{ position: 'absolute', left: 120, top: 128 }}>
        <Kicker index="05" label="From creation to publication" at={2} />
        <div style={{ marginTop: 22 }}>
          <Headline text={'FROM CREATION TO PUBLICATION. *FULLY* *AUTOMATED.*'} at={8} stagger={3} size={52} />
        </div>
      </div>

      {/* stepper: the Autopilot run */}
      <div style={{ position: 'absolute', left: 120, top: 312, width: 540 }}>
        {STEPS.map((s, i) => {
          const done = prog(f, s.at, 14);
          const active = f >= (i ? STEPS[i - 1].at : 0) && f < s.at;
          const c = COLORS.teal;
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
      <Panel from={0} to={70} top={330}>
        <Window title="Autopilot run · 8. Designer" badge="REAL RUN" width={PANEL_W} height={46 + 650 * 0.665}>
          <Shot src="screens/autopilot-step-08.png" h={650} scale={0.665} />
        </Window>
      </Panel>
      {/* 2 · quality checks */}
      <Panel from={66} to={130} top={330}>
        <Window title="Autopilot run · 5–7. Writer, Editor, Compliance" badge="REAL RUN" width={PANEL_W} height={46 + (198 + 158 + 200) * 0.665 + 16}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <Shot src="screens/autopilot-step-05.png" h={198} scale={0.665} />
            <Shot src="screens/autopilot-step-06.png" h={158} scale={0.665} />
            <Shot src="screens/autopilot-step-07.png" h={200} scale={0.665} />
          </div>
        </Window>
      </Panel>
      {/* 3 · packages */}
      <Panel from={126} to={176} top={330}>
        <Window title="Autopilot run · 9. Packager" badge="REAL RUN" width={PANEL_W} height={46 + 530 * 0.665}>
          <Shot src="screens/autopilot-step-09.png" h={530} scale={0.665} />
        </Window>
      </Panel>
      {/* 4–5 · approved by policy, published (dry run) */}
      <Panel from={172} to={276} top={300}>
        <Window title="Autopilot run · 10–11. Approval gate, Publisher" badge="AUTOPILOT" width={PANEL_W} height={46 + (242 + 158) * 0.6 + 8}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <Shot src="screens/autopilot-step-10.png" h={242} scale={0.6} />
            <div style={{ opacity: prog(f, 230, 14) }}>
              <Shot src="screens/autopilot-step-11.png" h={158} scale={0.6} />
            </div>
          </div>
        </Window>
        <div style={{ marginTop: 22, display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: 30, rowGap: 6 }}>
          {DATA.autopilot.deliveries.map((d, i) => {
            const at = 214 + i * 4.4;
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
      {/* two operating modes, both real */}
      {f >= 268 && (
        <AbsoluteFill style={{ opacity: keys(f, [[268, 0], [280, 1]]) }}>
          <ModeCard
            x={PX}
            at={270}
            title="FULL AUTOPILOT"
            chip="USED IN THIS RUN"
            color={COLORS.teal}
            lines={[
              'Runs end to end: data, analysis, writing, checks, design, packaging, publishing',
              'What passed every check is approved by policy, bound to its content hash',
              'Anything that fails a check stops and waits for a person',
            ]}
          />
          <ModeCard
            x={PX + 570}
            at={282}
            title="OPTIONAL HUMAN APPROVAL"
            chip="SWITCH ON ANY TIME"
            color={COLORS.amber}
            lines={['For all content or only some types, e.g. the weekly report', 'One decision per post and channel, from a phone or the command line']}
          />
          <div style={{ position: 'absolute', left: PX, top: 646, width: PANEL_W, ...reveal(f, 300) }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 10, fontFamily: FONTS.mono, fontSize: 15, letterSpacing: '0.08em', color: COLORS.muted }}>
              <span style={{ color: COLORS.amber }}>APPROVAL GATE RUN</span>
              <span>{gateWipe > 0.5 ? 'approved by a person · in outbox' : 'awaiting approval'}</span>
            </div>
            <div style={{ height: 200, position: 'relative', borderRadius: 12, overflow: 'hidden', border: `1px solid ${COLORS.amber}55` }}>
              <FocusImage src="screens/before-queue-3.png" imgW={2296} imgH={1008} boxW={PANEL_W} boxH={200} frames={[[0, QUEUE_ROWS]]} background="#0A0F1E" />
              <div style={{ position: 'absolute', inset: 0, clipPath: `inset(0 ${(1 - gateWipe) * 100}% 0 0)` }}>
                <FocusImage src="screens/after-queue-3.png" imgW={2296} imgH={1006} boxW={PANEL_W} boxH={200} frames={[[0, QUEUE_ROWS]]} background="#0A0F1E" />
              </div>
              <div style={{ position: 'absolute', top: 0, bottom: 0, width: 3, left: `${gateWipe * 100}%`, background: COLORS.amber, opacity: gateWipe > 0 && gateWipe < 1 ? 1 : 0, boxShadow: `0 0 16px ${COLORS.amber}` }} />
            </div>
          </div>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
