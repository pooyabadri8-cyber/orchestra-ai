import { Easing, interpolate } from 'remotion';
import { EASE } from '../config';

const ease = Easing.bezier(...EASE);
const inOut = Easing.bezier(0.65, 0, 0.35, 1);

/** 0→1 between two frames with the house easing. */
export const prog = (frame: number, from: number, dur: number, easing: 'out' | 'inOut' = 'out') =>
  interpolate(frame, [from, from + dur], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: easing === 'out' ? ease : inOut,
  });

export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

/** Piecewise keyframes [frame, value] with smooth in-out between them. */
export const keys = (frame: number, kf: [number, number][]) =>
  interpolate(frame, kf.map((k) => k[0]), kf.map((k) => k[1]), {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: inOut,
  });

/** Standard reveal: fade + rise + un-blur. */
export const reveal = (frame: number, from: number, dur = 22, dist = 24) => {
  const p = prog(frame, from, dur);
  return { opacity: p, transform: `translateY(${(1 - p) * dist}px)`, filter: `blur(${(1 - p) * 8}px)` };
};
