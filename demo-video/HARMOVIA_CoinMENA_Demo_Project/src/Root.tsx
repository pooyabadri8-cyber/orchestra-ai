import '@fontsource/inter/400.css';
import '@fontsource/inter/500.css';
import '@fontsource/inter/600.css';
import '@fontsource/inter/700.css';
import '@fontsource/inter/800.css';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/500.css';
import React, { useEffect, useState } from 'react';
import { AbsoluteFill, Composition, Sequence, continueRender, delayRender } from 'remotion';
import { FPS, HEIGHT, SCENES, TOTAL_FRAMES, WIDTH, sec } from './config';
import { Main } from './Main';
import { SCENE_COMPONENTS } from './scenes';
import { Soundtrack } from './Soundtrack';

/** Waits for the web fonts so no frame renders with a fallback font. */
const FontGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [handle] = useState(() => delayRender('fonts'));
  useEffect(() => {
    Promise.all(['400', '600', '700'].map((w) => document.fonts.load(`${w} 40px Inter`)))
      .then(() => document.fonts.load('500 20px "JetBrains Mono"'))
      .then(() => document.fonts.ready)
      .then(() => continueRender(handle));
  }, [handle]);
  return <>{children}</>;
};

const withFonts = (C: React.FC) => () => (
  <FontGate>
    <C />
  </FontGate>
);

/** One scene with its own slice of the soundtrack, for previews and per-scene renders. */
const sceneWithAudio = (id: string, start: number) => () => {
  const C = SCENE_COMPONENTS[id];
  return (
    <FontGate>
      <AbsoluteFill>
        <C />
        <Sequence from={-sec(start)}>
          <Soundtrack />
        </Sequence>
      </AbsoluteFill>
    </FontGate>
  );
};

export const RemotionRoot: React.FC = () => (
  <>
    <Composition id="HarmoviaDemo" component={withFonts(Main)} durationInFrames={TOTAL_FRAMES} fps={FPS} width={WIDTH} height={HEIGHT} />
    {SCENES.map((s) => (
      <Composition key={s.id} id={s.id} component={sceneWithAudio(s.id, s.start)} durationInFrames={sec(s.end - s.start)} fps={FPS} width={WIDTH} height={HEIGHT} />
    ))}
  </>
);
