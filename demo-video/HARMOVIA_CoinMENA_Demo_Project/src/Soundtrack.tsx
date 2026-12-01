import React from 'react';
import { Audio, Sequence, interpolate, staticFile } from 'remotion';
import { FPS, MUSIC, SFX, TOTAL_FRAMES, VO, sec } from './config';

/** Music ducked under each narration line (with 0.4 s ramps), the narration, and the sound effects. */
export const Soundtrack: React.FC<{ withMusic?: boolean; withVoice?: boolean; withSfx?: boolean }> = ({ withMusic = true, withVoice = true, withSfx = true }) => {
  const ramp = 0.4 * FPS;
  const musicVolume = (f: number) => {
    let v = MUSIC.full;
    for (const l of VO) {
      const a = sec(l.start);
      const b = sec(l.start + l.duration);
      const d = interpolate(f, [a - ramp, a, b, b + ramp], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
      v = Math.min(v, MUSIC.full - (MUSIC.full - MUSIC.ducked) * d);
    }
    return v;
  };
  return (
    <>
      {withMusic && <Audio src={staticFile('audio/music.flac')} volume={musicVolume} />}
      {withVoice &&
        VO.map((l) => (
          <Sequence key={l.id} from={sec(l.start)} durationInFrames={Math.ceil(l.duration * FPS) + 2} name={`VO ${l.id}`}>
            <Audio src={staticFile(`audio/vo/${l.id}.wav`)} volume={1} />
          </Sequence>
        ))}
      {withSfx &&
        SFX.map((s, i) => (
          <Sequence key={i} from={sec(s.at)} durationInFrames={Math.min(sec(4), TOTAL_FRAMES - sec(s.at))} name={`SFX ${s.file}`}>
            <Audio src={staticFile(`audio/sfx/${s.file}.wav`)} volume={s.volume} />
          </Sequence>
        ))}
    </>
  );
};
