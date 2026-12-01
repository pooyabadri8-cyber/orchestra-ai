import React from 'react';
import { Img, staticFile, useCurrentFrame } from 'remotion';
import { keys } from './anim';

export type Rect = { x: number; y: number; w: number; h: number }; // normalised to the image (0..1)
export const FULL: Rect = { x: 0, y: 0, w: 1, h: 1 };

/**
 * A virtual camera over a real image: moves between focus rectangles at keyframes.
 * `fit: 'cover'` fills the box with the rect, 'contain' shows all of it.
 */
export const FocusImage: React.FC<{
  src: string;
  imgW: number;
  imgH: number;
  boxW: number;
  boxH: number;
  frames: [number, Rect][];
  fit?: 'cover' | 'contain';
  background?: string;
}> = ({ src, imgW, imgH, boxW, boxH, frames, fit = 'contain', background = 'transparent' }) => {
  const f = useCurrentFrame();
  const k = (sel: (r: Rect) => number) => keys(f, frames.map(([t, r]) => [t, sel(r)] as [number, number]));
  const r = { x: k((r) => r.x), y: k((r) => r.y), w: k((r) => r.w), h: k((r) => r.h) };
  const sx = boxW / (r.w * imgW);
  const sy = boxH / (r.h * imgH);
  const s = fit === 'contain' ? Math.min(sx, sy) : Math.max(sx, sy);
  const cx = (r.x + r.w / 2) * imgW;
  const cy = (r.y + r.h / 2) * imgH;
  const tx = boxW / 2 - cx * s;
  const ty = boxH / 2 - cy * s;
  return (
    <div style={{ position: 'absolute', inset: 0, overflow: 'hidden', background }}>
      <Img
        src={staticFile(src)}
        style={{ position: 'absolute', left: 0, top: 0, width: imgW, height: imgH, transformOrigin: '0 0', transform: `translate(${tx}px, ${ty}px) scale(${s})` }}
      />
    </div>
  );
};

/** Current focus rect (for drawing a matching highlight on a thumbnail). */
export const useFocusRect = (frames: [number, Rect][]): Rect => {
  const f = useCurrentFrame();
  const k = (sel: (r: Rect) => number) => keys(f, frames.map(([t, r]) => [t, sel(r)] as [number, number]));
  return { x: k((r) => r.x), y: k((r) => r.y), w: k((r) => r.w), h: k((r) => r.h) };
};
