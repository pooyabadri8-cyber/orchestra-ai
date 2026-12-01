// Renders stills of the full film at given seconds, bundling once.
// usage: node scripts/stills.mjs <outDir> <sec> [sec ...]
import { bundle } from '@remotion/bundler';
import { renderStill, selectComposition } from '@remotion/renderer';
import path from 'node:path';
import fs from 'node:fs';
const [outDir, ...secs] = process.argv.slice(2);
fs.mkdirSync(outDir, { recursive: true });
const serveUrl = await bundle({ entryPoint: path.resolve('src/index.ts'), publicDir: path.resolve('../assets') });
const browserExecutable = process.env.REMOTION_BROWSER || null;
const composition = await selectComposition({ serveUrl, id: 'HarmoviaDemo', browserExecutable });
for (const s of secs) {
  const frame = Math.round(parseFloat(s) * 30);
  const output = path.join(outDir, `t${parseFloat(s).toFixed(1).padStart(4, "0")}.png`);
  await renderStill({ composition, serveUrl, frame, output, browserExecutable, scale: Number(process.env.SCALE || 0.5) });
  console.log('still', output);
}
