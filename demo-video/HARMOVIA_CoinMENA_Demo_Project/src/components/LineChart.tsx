import React from 'react';

/** A price series drawn progressively (real closes). */
export const LineChart: React.FC<{ values: number[]; width: number; height: number; progress: number; color: string; strokeWidth?: number; fill?: boolean; id: string }> = ({
  values,
  width,
  height,
  progress,
  color,
  strokeWidth = 2,
  fill = false,
  id,
}) => {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pts = values.map((v, i) => [(i / (values.length - 1)) * width, height - ((v - min) / (max - min)) * height] as const);
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  return (
    <svg width={width} height={height} style={{ overflow: 'visible' }}>
      <defs>
        <linearGradient id={`fill-${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity={0.22} />
          <stop offset="100%" stopColor={color} stopOpacity={0} />
        </linearGradient>
        <clipPath id={`clip-${id}`}>
          <rect x={0} y={-50} width={width * progress} height={height + 100} />
        </clipPath>
      </defs>
      <g clipPath={`url(#clip-${id})`}>
        {fill && <path d={`${d} L${width},${height} L0,${height} Z`} fill={`url(#fill-${id})`} />}
        <path d={d} fill="none" stroke={color} strokeWidth={strokeWidth} strokeLinejoin="round" />
      </g>
    </svg>
  );
};
