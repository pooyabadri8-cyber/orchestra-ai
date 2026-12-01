import React from 'react';
import { AbsoluteFill, Sequence } from 'remotion';
import { COLORS, SCENES, TRANSITION, sec } from './config';
import { SceneShell } from './components/SceneShell';
import { Soundtrack } from './Soundtrack';
import { SCENE_COMPONENTS } from './scenes';

/** The full film: six scenes cross-dissolving on the timeline in config.ts, plus the soundtrack. */
export const Main: React.FC = () => (
  <AbsoluteFill style={{ background: COLORS.bg }}>
    {SCENES.map((s, i) => {
      const Comp = SCENE_COMPONENTS[s.id];
      const last = i === SCENES.length - 1;
      const dur = sec(s.end - s.start) + (last ? 0 : TRANSITION);
      return (
        <Sequence key={s.id} from={sec(s.start)} durationInFrames={dur} name={`${i + 1}. ${s.label}`}>
          <SceneShell fadeIn={i > 0} fadeOut={!last}>
            <Comp />
          </SceneShell>
        </Sequence>
      );
    })}
    <Soundtrack />
  </AbsoluteFill>
);
