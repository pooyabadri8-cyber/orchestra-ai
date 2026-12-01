// Captures the real demo dashboard (index.html, written by orchestra/demo/coinmena/site.py from state/run.json)
// as high-resolution screenshots. Read-only: opens the static page, expands <details>, screenshots.
// usage: node scripts/capture-dashboard.mjs <run dir> <prefix>   (see scripts/capture_run.sh)
import { createRequire } from 'node:module';
import { execSync } from 'node:child_process';
// Uses the machine's Playwright (global install) so no second browser is downloaded.
const require = createRequire(import.meta.url);
let pw;
try { pw = require('playwright'); } catch { pw = require(execSync('npm root -g').toString().trim() + '/playwright'); }
const { chromium } = pw;
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.resolve(here, '../../assets/screens');
const runDir = path.resolve(process.argv[2]);
const prefix = process.argv[3] || '';
const page_url = 'file://' + path.join(runDir, 'index.html');

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1240, height: 900 }, deviceScaleFactor: 2 });
await page.goto(page_url);
await page.waitForLoadState('networkidle');
await page.evaluate(() => document.querySelectorAll('details').forEach(d => (d.open = true)));
const shot = async (sel, name, idx = 0) => {
  const el = page.locator(sel).nth(idx);
  await el.scrollIntoViewIfNeeded();
  await el.screenshot({ path: path.join(out, prefix + name) });
  console.log('saved', prefix + name);
};
await page.screenshot({ path: path.join(out, prefix + 'dashboard-top.png') });
await shot('.hero', 'hero.png');
await shot('.cards', 'output-cards.png');
const steps = await page.locator('.step').count();
for (let i = 0; i < steps; i++) await shot('.step', `step-${String(i + 1).padStart(2, '0')}.png`, i);
await shot('.grid2', 'control-grid.png', 0);
await shot('.grid2', 'approval-mode.png', 1);
await shot('.grid2 .box', 'control-injected-draft.png', 0);
await shot('.grid2 .box', 'control-hash-approval.png', 1);
await shot('.grid2 .box', 'control-sourced-numbers.png', 2);
const qs = await page.locator('.q').count();
for (let i = 0; i < qs; i++) await shot('.q', `queue-${i + 1}.png`, i);
await shot('.tw', 'audit-log.png');
await page.screenshot({ path: path.join(out, prefix + 'dashboard-full.png'), fullPage: true });
await browser.close();
